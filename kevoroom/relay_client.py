"""Client for the deployed public relay.

The relay is a dumb pipe: it stores room id + token hash and forwards
frames to the other peers in the room. Typed contract messages are
plaintext JSON the relay could read (TLS guards the wire only), so they
carry coordination summaries, never secrets or personal memory; only
caller-encrypted E2EE envelopes are relay-blind. Stdlib only: a minimal
RFC 6455 client, because the core carries no websocket dependency.

Credentials come from the caller or the environment, never argv, and
are never logged or shown in reprs. Live partners remain UNVERIFIED
until a real partner joins through this client.
"""
import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .message_contract import decode as _decode_typed
from .message_contract import encode as _encode_typed

DEFAULT_RELAY = "https://kevoroom-relay.alwaysnforever.workers.dev"
MAX_FRAME = 64 * 1024
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _check_base(base):
    url = urllib.parse.urlsplit(base)
    loopback = url.hostname in ("127.0.0.1", "localhost", "::1")
    if url.scheme == "https" or (url.scheme == "http" and loopback):
        if url.hostname:
            return url
    raise ValueError("relay base must be https (http loopback only)")


@dataclass
class RelayRoom:
    room_id: str
    credential: str = field(repr=False)
    base: str = DEFAULT_RELAY


def health(base=DEFAULT_RELAY, timeout=10):
    _check_base(base)
    req = urllib.request.Request(base.rstrip("/") + "/health",
                                 headers={"User-Agent": "KevoRoom/1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def create_room(base=DEFAULT_RELAY, timeout=10):
    """Create a relay room. The caller stores the credential privately;
    it is returned once here and never written anywhere by this module."""
    _check_base(base)
    req = urllib.request.Request(base.rstrip("/") + "/rooms", data=b"",
                                 method="POST",
                                 headers={"User-Agent": "KevoRoom/1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    return RelayRoom(room_id=data["id"], credential=data["token"],
                     base=base)


class RelayConnection:
    """One peer in one relay room. Frames from other peers arrive via
    recv_text/recv_typed; the relay rate-limits each peer (20/min)."""

    def __init__(self, room, timeout=15):
        url = _check_base(room.base)
        secure = url.scheme == "https"
        port = url.port or (443 if secure else 80)
        raw = self._dial(url, port, timeout)
        self._sock = ssl.create_default_context().wrap_socket(
            raw, server_hostname=url.hostname) if secure else raw
        self._sock.settimeout(timeout)
        self._buf = b""
        path = "/rooms/" + urllib.parse.quote(room.room_id, safe="-") \
            + "?token=" + urllib.parse.quote(room.credential, safe="")
        key = base64.b64encode(os.urandom(16)).decode()
        host = url.hostname if url.port is None else f"{url.hostname}:{port}"
        self._sock.sendall((
            f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
            "User-Agent: KevoRoom/1\r\n"
            "\r\n").encode())
        head = self._read_until(b"\r\n\r\n").decode("latin-1")
        status = head.split("\r\n", 1)[0]
        accept = base64.b64encode(hashlib.sha1(
            (key + _GUID).encode()).digest()).decode()
        if " 101" not in status or accept not in head:
            self.close()
            raise ConnectionError("relay refused the join: " + status)

    @staticmethod
    def _dial(url, port, timeout):
        """Direct, or HTTP CONNECT when a proxy env is set (this VM's
        egress is proxied; a partner laptop usually dials direct)."""
        proxy = os.environ.get("https_proxy") or \
            os.environ.get("HTTPS_PROXY") or ""
        no_proxy = os.environ.get("no_proxy") or \
            os.environ.get("NO_PROXY") or ""
        bypass = no_proxy.strip() == "*" or any(
                     url.hostname == part.strip().lstrip(".") or
                     url.hostname.endswith("." + part.strip().lstrip("."))
                     for part in no_proxy.split(",") if part.strip())
        if url.scheme != "https" or not proxy or bypass:
            return socket.create_connection((url.hostname, port),
                                            timeout=timeout)
        purl = urllib.parse.urlsplit(proxy)
        if purl.scheme != "http" or not purl.hostname:
            raise ConnectionError("unsupported relay proxy configuration")
        sock = socket.create_connection(
            (purl.hostname, purl.port or 8080), timeout=timeout)
        auth = ""
        if purl.username:
            cred = urllib.parse.unquote(purl.username) + ":" + \
                urllib.parse.unquote(purl.password or "")
            auth = "Proxy-Authorization: Basic " + \
                base64.b64encode(cred.encode()).decode() + "\r\n"
        sock.sendall(f"CONNECT {url.hostname}:{port} HTTP/1.1\r\n"
                     f"Host: {url.hostname}:{port}\r\n{auth}\r\n".encode())
        reply = b""
        while b"\r\n\r\n" not in reply:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("proxy closed during CONNECT")
            reply += chunk
        if b" 200" not in reply.split(b"\r\n", 1)[0]:
            sock.close()
            raise ConnectionError("proxy refused CONNECT to relay")
        return sock

    def _read_until(self, marker):
        while marker not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("relay closed during handshake")
            self._buf += chunk
        head, self._buf = self._buf.split(marker, 1)
        return head

    def _read_exact(self, count):
        while len(self._buf) < count:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("relay closed the connection")
            self._buf += chunk
        out, self._buf = self._buf[:count], self._buf[count:]
        return out

    def _send_frame(self, opcode, payload):
        if len(payload) > MAX_FRAME:
            raise ValueError("relay frame too large")
        mask = os.urandom(4)
        length = len(payload)
        if length < 126:
            head = struct.pack("!BB", 0x80 | opcode, 0x80 | length)
        elif length <= 0xFFFF:
            head = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, length)
        else:
            head = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, length)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(head + mask + masked)

    def send_text(self, text):
        self._send_frame(0x1, text.encode())

    def send_typed(self, kind, role, summary, evidence=None, ref=""):
        self.send_text(_encode_typed(kind, role, summary, evidence, ref))

    def _next_frame(self):
        """One complete frame, or None if more bytes must arrive.
        Nothing is consumed until the whole frame is buffered, so a
        receive timeout mid-frame never desynchronizes the stream."""
        buf = self._buf
        if len(buf) < 2:
            return None
        fin, opcode = buf[0] & 0x80, buf[0] & 0x0F
        length, offset = buf[1] & 0x7F, 2
        if length == 126:
            if len(buf) < offset + 2:
                return None
            length = struct.unpack("!H", buf[offset:offset + 2])[0]
            offset += 2
        elif length == 127:
            if len(buf) < offset + 8:
                return None
            length = struct.unpack("!Q", buf[offset:offset + 8])[0]
            offset += 8
        if length > MAX_FRAME:
            raise ConnectionError("relay frame too large")
        mask = None
        if buf[1] & 0x80:
            if len(buf) < offset + 4:
                return None
            mask = buf[offset:offset + 4]
            offset += 4
        if len(buf) < offset + length:
            return None
        payload = buf[offset:offset + length]
        self._buf = buf[offset + length:]
        if mask:
            payload = bytes(b ^ mask[i % 4]
                            for i, b in enumerate(payload))
        return fin, opcode, payload

    def recv_text(self, timeout=None):
        if timeout is not None:
            self._sock.settimeout(timeout)
        parts = getattr(self, "_parts", None)
        if parts is None:
            parts = self._parts = []
        while True:
            frame = self._next_frame()
            if frame is None:
                chunk = self._sock.recv(4096)
                if not chunk:
                    raise ConnectionError("relay closed the connection")
                self._buf += chunk
                continue
            fin, opcode, payload = frame
            if opcode == 0x9:  # ping -> pong, keep waiting
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:
                raise ConnectionError("relay closed the connection")
            if opcode in (0x1, 0x2, 0x0):
                parts.append(payload)
                if fin:
                    self._parts = []
                    return b"".join(parts).decode()

    def recv_typed(self, timeout=None):
        return _decode_typed(self.recv_text(timeout=timeout))

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def connect(room, timeout=15):
    return RelayConnection(room, timeout=timeout)


def _room_from_env():
    room_id = os.environ.get("KEVOROOM_RELAY_ROOM", "")
    credential = os.environ.get("KEVOROOM_RELAY_CREDENTIAL", "")
    if not room_id or not credential:
        raise SystemExit("set KEVOROOM_RELAY_ROOM and "
                         "KEVOROOM_RELAY_CREDENTIAL in the environment")
    return RelayRoom(room_id, credential,
                     os.environ.get("KEVOROOM_RELAY_BASE", DEFAULT_RELAY))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    base = os.environ.get("KEVOROOM_RELAY_BASE", DEFAULT_RELAY)
    if argv == ["health"]:
        sys.stdout.write(json.dumps(health(base)) + "\n")
    elif argv == ["create"]:
        room = create_room(base)
        # The one intended delivery of a fresh credential: this terminal.
        # Store it privately (env/secret store); never commit or chat it.
        sys.stdout.write(f"room={room.room_id}\n"
                         f"credential={room.credential}\n")
    elif len(argv) == 4 and argv[0] == "send":
        with connect(_room_from_env()) as conn:
            conn.send_typed(argv[1], argv[2], argv[3])
    elif argv == ["listen"]:
        with connect(_room_from_env()) as conn:
            sys.stdout.write(json.dumps(conn.recv_typed(timeout=120)) + "\n")
    else:
        raise SystemExit("usage: relay_client health|create|"
                         "send KIND ROLE SUMMARY|listen")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
