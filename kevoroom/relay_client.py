"""Client for the public relay.

The relay is a dumb pipe: it stores room id + token hash and forwards
frames to the other peers in the room. Typed contract messages travel
as ciphertext envelopes: ChaCha20Poly1305 under a key HKDF-derived
from the room credential (the relay stores only its hash), carrying an
Ed25519 signature from the sender identity inside the encryption.
Receivers verify against pinned peer public keys, a timestamp window
and a bounded replay cache, so a room member cannot forge another
partner's identity; replay is refused within a connection, and the
CLI listener persists its seen-store across runs. The credential travels in the
Authorization header, never the URL, unless the caller explicitly
opts into the legacy query form for a not-yet-updated relay.

Crypto uses the vetted `cryptography` library (requirements-e2ee.txt),
same as kevoroom.e2ee; the websocket framing is stdlib RFC 6455.
Credentials and identity keys come from the caller or environment,
never argv, and are never logged or shown in reprs. Live partners
remain UNVERIFIED until a real partner joins through this client.
"""
import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .message_contract import decode as _decode_typed
from .message_contract import encode as _encode_typed

DEFAULT_RELAY = "https://kevoroom-relay.alwaysnforever.workers.dev"
MAX_FRAME = 64 * 1024
MAX_MESSAGE = 64 * 1024
MAX_HANDSHAKE = 16 * 1024
MAX_REPLAY = 1024
CLOCK_SKEW = 120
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


@dataclass
class Identity:
    """One partner's signing identity. Private key stays local."""
    name: str
    private_key: str = field(repr=False)
    public_key: str = ""


def _crypto():
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey, Ed25519PublicKey)
        from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    except ImportError as e:
        raise RuntimeError(
            "relay typed messages need the vetted 'cryptography' library: "
            "pip install -r requirements-e2ee.txt") from e
    return Ed25519PrivateKey, Ed25519PublicKey, ChaCha20Poly1305, hashes, serialization, HKDF


def generate_identity(name):
    Ed25519PrivateKey, _, _, _, serialization, _ = _crypto()
    priv = Ed25519PrivateKey.generate()
    return Identity(
        name,
        base64.b64encode(priv.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
            serialization.NoEncryption())).decode(),
        base64.b64encode(priv.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw)).decode())


def identity_from_private(name, private_key_b64):
    Ed25519PrivateKey, _, _, _, serialization, _ = _crypto()
    priv = Ed25519PrivateKey.from_private_bytes(
        base64.b64decode(private_key_b64, validate=True))
    return Identity(name, private_key_b64, base64.b64encode(
        priv.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw)).decode())


def _room_key(room):
    _, _, _, hashes, _, HKDF = _crypto()
    return HKDF(algorithm=hashes.SHA256(), length=32,
                salt=room.room_id.encode(),
                info=b"kevoroom relay typed v2").derive(
                    room.credential.encode())


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")).encode()


def seal_typed(room, identity, kind, role, summary, evidence=None, ref=""):
    """Signed typed payload, encrypted for the room. Relay sees bytes."""
    Ed25519PrivateKey, _, ChaCha20Poly1305, _, _, _ = _crypto()
    typed = json.loads(_encode_typed(kind, role, summary, evidence, ref))
    inner = {"typed": typed, "sender": identity.name,
             "ts": int(time.time()),
             "nonce_id": base64.b64encode(os.urandom(16)).decode()}
    priv = Ed25519PrivateKey.from_private_bytes(
        base64.b64decode(identity.private_key, validate=True))
    inner["sig"] = base64.b64encode(priv.sign(_canonical(
        {"room": room.room_id, **{k: inner[k] for k in
                                  ("typed", "sender", "ts", "nonce_id")}}))).decode()
    nonce = os.urandom(12)
    ct = ChaCha20Poly1305(_room_key(room)).encrypt(
        nonce, _canonical(inner), room.room_id.encode())
    return json.dumps({"v": 2, "alg": "chacha20poly1305+ed25519",
                       "nonce": base64.b64encode(nonce).decode(),
                       "ciphertext": base64.b64encode(ct).decode()},
                      sort_keys=True, separators=(",", ":"))


def open_typed(room, trusted, frame, replay_cache):
    """Decrypt + verify one sealed frame. trusted: {name: public b64}."""
    _, Ed25519PublicKey, ChaCha20Poly1305, _, _, _ = _crypto()
    try:
        env = json.loads(frame)
        if env.get("v") != 2 or env.get("alg") != "chacha20poly1305+ed25519" \
                or set(env) != {"v", "alg", "nonce", "ciphertext"}:
            raise ValueError("not a sealed typed envelope")
        plain = ChaCha20Poly1305(_room_key(room)).decrypt(
            base64.b64decode(env["nonce"], validate=True),
            base64.b64decode(env["ciphertext"], validate=True),
            room.room_id.encode())
        inner = json.loads(plain)
    except Exception:
        raise ValueError("sealed typed frame refused") from None
    if not isinstance(inner, dict) or not isinstance(inner.get("sender"), str) \
            or not isinstance(inner.get("nonce_id"), str) \
            or not isinstance(inner.get("ts"), int) \
            or not isinstance(inner.get("typed"), dict) \
            or not isinstance(inner.get("sig"), str):
        raise ValueError("sealed typed frame refused")
    sender = inner.get("sender")
    pin = trusted.get(sender)
    if isinstance(pin, dict):
        pubkey, roles = pin.get("key", ""), pin.get("roles")
    else:
        pubkey, roles = pin, None
    if not pubkey:
        raise ValueError("untrusted relay sender")
    if abs(int(time.time()) - int(inner.get("ts", 0))) > CLOCK_SKEW:
        raise ValueError("stale relay frame")
    nonce_id = sender + "|" + inner["nonce_id"]
    if nonce_id in replay_cache:
        raise ValueError("replayed relay frame")
    pub = Ed25519PublicKey.from_public_bytes(
        base64.b64decode(pubkey, validate=True))
    try:
        pub.verify(base64.b64decode(inner["sig"], validate=True),
                   _canonical({"room": room.room_id,
                               **{k: inner[k] for k in
                                  ("typed", "sender", "ts", "nonce_id")}}))
    except Exception:
        raise ValueError("forged relay frame refused") from None
    replay_cache[nonce_id] = True
    while len(replay_cache) > MAX_REPLAY:
        replay_cache.pop(next(iter(replay_cache)))
    typed = _decode_typed(json.dumps(inner["typed"]))
    if roles is not None and typed["role"] not in roles:
        raise ValueError("relay sender not pinned for that role")
    typed["sender"] = sender
    return typed


def health(base=DEFAULT_RELAY, timeout=10):
    _check_base(base)
    req = urllib.request.Request(base.rstrip("/") + "/health",
                                 headers={"User-Agent": "KevoRoom/1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read(MAX_HANDSHAKE + 1)[:MAX_HANDSHAKE])


def create_room(base=DEFAULT_RELAY, timeout=10):
    """Create a relay room. The caller stores the credential privately;
    it is returned once here and never written anywhere by this module."""
    _check_base(base)
    req = urllib.request.Request(base.rstrip("/") + "/rooms", data=b"",
                                 method="POST",
                                 headers={"User-Agent": "KevoRoom/1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read(MAX_HANDSHAKE + 1)[:MAX_HANDSHAKE])
    return RelayRoom(room_id=data["id"], credential=data["token"],
                     base=base)


class RelayConnection:
    """One peer in one relay room. Frames from other peers arrive via
    recv_text/recv_typed; the relay rate-limits each peer (20/min)."""

    def __init__(self, room, timeout=15, identity=None, trusted=None,
                 allow_query_token=False, replay_cache=None):
        if not room.credential or any(
                c in room.credential for c in " \t\r\n"):
            raise ValueError("relay credential has illegal characters")
        self.room = room
        self.identity = identity
        self.trusted = dict(trusted or {})
        self._replay = replay_cache if replay_cache is not None else {}
        url = _check_base(room.base)
        secure = url.scheme == "https"
        port = url.port or (443 if secure else 80)
        raw = self._dial(url, port, timeout)
        self._sock = ssl.create_default_context().wrap_socket(
            raw, server_hostname=url.hostname) if secure else raw
        self._sock.settimeout(timeout)
        self._buf = b""
        path = "/rooms/" + urllib.parse.quote(room.room_id, safe="-")
        if allow_query_token:  # legacy relay only; URLs land in logs
            path += "?token=" + urllib.parse.quote(room.credential, safe="")
        key = base64.b64encode(os.urandom(16)).decode()
        host = url.hostname if url.port is None else f"{url.hostname}:{port}"
        self._sock.sendall((
            f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
            "User-Agent: KevoRoom/1\r\n"
            f"Authorization: Bearer {room.credential}\r\n"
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
            if len(reply) > MAX_HANDSHAKE:
                sock.close()
                raise ConnectionError("proxy reply too large")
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
            if len(self._buf) > MAX_HANDSHAKE:
                raise ConnectionError("relay handshake too large")
        head, self._buf = self._buf.split(marker, 1)
        return head

    def _read_exact(self, count):
        if count > MAX_MESSAGE:
            raise ConnectionError("relay frame too large")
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
        if self.identity is None:
            raise ValueError("send_typed needs a signing identity")
        self.send_text(seal_typed(self.room, self.identity, kind, role,
                                  summary, evidence, ref))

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
        if buf[1] & 0x80:
            raise ConnectionError("masked server frame refused")
        mask = None
        if False:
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
        deadline = None
        if timeout is not None:
            self._sock.settimeout(timeout)
            deadline = time.monotonic() + timeout
        parts = getattr(self, "_parts", None)
        if parts is None:
            parts = self._parts = []
        while True:
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("relay receive deadline")
                self._sock.settimeout(left)
            frame = self._next_frame()
            if frame is None:
                chunk = self._sock.recv(4096)
                if not chunk:
                    raise ConnectionError("relay closed the connection")
                self._buf += chunk
                if len(self._buf) > MAX_MESSAGE + MAX_HANDSHAKE:
                    raise ConnectionError("relay buffer too large")
                continue
            fin, opcode, payload = frame
            if opcode not in (0x0, 0x1, 0x2, 0x8, 0x9, 0xA):
                raise ConnectionError("relay reserved opcode")
            if opcode == 0x9:  # ping -> pong, keep waiting
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:
                raise ConnectionError("relay closed the connection")
            if opcode in (0x1, 0x2, 0x0):
                if getattr(self, "_parts_len", 0) + len(payload) > MAX_MESSAGE:
                    self._parts = []
                    self._parts_len = 0
                    raise ConnectionError("relay message too large")
                parts.append(payload)
                self._parts_len = getattr(self, "_parts_len", 0) + len(payload)
                if fin:
                    self._parts = []
                    self._parts_len = 0
                    return b"".join(parts).decode()

    def recv_typed(self, timeout=None):
        if not self.trusted:
            raise ValueError("recv_typed needs pinned trusted peer keys")
        return open_typed(self.room, self.trusted,
                          self.recv_text(timeout=timeout), self._replay)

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


def connect(room, timeout=15, identity=None, trusted=None,
            allow_query_token=False, replay_cache=None):
    return RelayConnection(room, timeout=timeout, identity=identity,
                           trusted=trusted,
                           allow_query_token=allow_query_token,
                           replay_cache=replay_cache)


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
    elif len(argv) == 2 and argv[0] == "identity":
        ident = generate_identity(argv[1])
        sys.stdout.write(f"name={ident.name}\npublic_key={ident.public_key}\n"
                         f"private_key={ident.private_key}\n"
                         "Store private_key in env/secret store only; "
                         "share public_key with partners to pin.\n")
    elif len(argv) == 4 and argv[0] == "send":
        name = os.environ.get("KEVOROOM_RELAY_IDENTITY_NAME", "")
        key = os.environ.get("KEVOROOM_RELAY_IDENTITY_KEY", "")
        if not name or not key:
            raise SystemExit("set KEVOROOM_RELAY_IDENTITY_NAME and "
                             "KEVOROOM_RELAY_IDENTITY_KEY in the environment")
        with connect(_room_from_env(),
                     identity=identity_from_private(name, key),
                     allow_query_token=os.environ.get(
                         "KEVOROOM_RELAY_ALLOW_QUERY_TOKEN") == "1") as conn:
            conn.send_typed(argv[1], argv[2], argv[3])
    elif argv == ["listen"]:
        trusted = json.loads(os.environ.get(
            "KEVOROOM_RELAY_TRUSTED_KEYS", "{}"))
        if not trusted:
            raise SystemExit("set KEVOROOM_RELAY_TRUSTED_KEYS "
                             "(JSON name -> public key) in the environment")
        seen_path = os.environ.get("KEVOROOM_RELAY_SEEN_FILE",
                                   ".kevoroom-relay-seen.json")
        try:
            with open(seen_path, encoding="utf-8") as fh:
                seen = {k: True for k in json.load(fh)}
        except (OSError, ValueError):
            seen = {}
        with connect(_room_from_env(), trusted=trusted,
                     allow_query_token=os.environ.get(
                         "KEVOROOM_RELAY_ALLOW_QUERY_TOKEN") == "1",
                     replay_cache=seen) as conn:
            sys.stdout.write(json.dumps(conn.recv_typed(timeout=120)) + "\n")
        with open(seen_path, "w", encoding="utf-8") as fh:
            json.dump(list(seen)[-MAX_REPLAY:], fh)
    else:
        raise SystemExit("usage: relay_client health|create|identity NAME|"
                         "send KIND ROLE SUMMARY|listen")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
