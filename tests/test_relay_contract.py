import base64
import hashlib
import re
import socket
import struct
import threading
import unittest
from pathlib import Path

from kevoroom.core import Room
from kevoroom.message_contract import decode, encode, validate
from kevoroom.relay_client import (RelayRoom, connect, generate_identity,
                                   open_typed, seal_typed)

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
STATIC = Path(__file__).resolve().parents[1] / "kevoroom" / "static"


class ContractTest(unittest.TestCase):
    def test_roundtrip_trio(self):
        for kind, role in (("finding", "review"), ("objection", "stress-test"),
                           ("correction", "build"), ("revised", "build"),
                           ("blocked", "build"), ("done", "build")):
            body = encode(kind, role, "summary", evidence=["proof"], ref="PR 1")
            self.assertEqual(decode(body)["kind"], kind)

    def test_refuses_prose_unknown_and_oversize(self):
        for bad in ("plain prose", '{"v":1,"kind":"objection"}',
                    encode("done", "build", "x")[:-1] + ',"admin":true}'):
            with self.assertRaises(ValueError):
                decode(bad)
        with self.assertRaises(ValueError):
            validate({"v": 1, "kind": "done", "role": "build",
                      "summary": "x" * 2001})


class CoreTypedTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        owner = self.room.register_agent("owner", role="owner")
        self.owner = self.room.auth(owner["token"])
        self.room.create_room(self.owner, "ops")
        partner = self.room.register_agent("partner", "builder",
                                           ["read", "post"])
        self.partner = self.room.auth(partner["token"])
        self.room.add_member(self.owner, "ops", partner["agent_id"])

    def test_typed_post_requires_contract_and_matching_kind(self):
        body = encode("objection", "review", "edge case unproven",
                      evidence=["local test log"])
        out = self.room.post_message(self.partner, "ops", body,
                                     kind="objection")
        self.assertTrue(out["message_id"])
        with self.assertRaises(ValueError):
            self.room.post_message(self.partner, "ops", "trust me",
                                   kind="objection")
        with self.assertRaises(ValueError):
            self.room.post_message(self.partner, "ops", body, kind="done")

    def test_unicode_summary_roundtrips(self):
        body = encode("done", "build", "é" * 2000)
        self.assertEqual(decode(body)["summary"], "é" * 2000)

    def test_attention_respects_room_pause_and_ranks_before_limit(self):
        self.room.post_message(
            self.partner, "ops",
            encode("blocked", "build", "old stop"), kind="blocked")
        for n in range(20):
            self.room.post_message(
                self.partner, "ops",
                encode("objection", "review", f"objection {n}"),
                kind="objection")
        attention = self.room.inbox(self.owner)["attention"]
        self.assertEqual(attention[0]["kind"], "blocked")
        self.room.post_message(
            self.owner, "ops",
            encode("blocked", "review", "owner stop"), kind="blocked")
        self.assertTrue(self.room.inbox(self.partner)["attention"])
        self.room.set_pause(self.owner, "room", "ops", True)
        self.assertEqual(self.room.inbox(self.partner)["attention"], [])
        self.assertTrue(self.room.inbox(self.owner)["attention"])

    def test_inbox_attention_blocked_first(self):
        self.room.post_message(
            self.partner, "ops",
            encode("objection", "review", "needs proof"), kind="objection")
        self.room.post_message(
            self.partner, "ops",
            encode("blocked", "build", "waiting on a credential"),
            kind="blocked")
        attention = self.room.inbox(self.owner)["attention"]
        self.assertEqual([m["kind"] for m in attention],
                         ["blocked", "objection"])


class FakeRelay:
    """Loopback relay double: forwards text frames to the other peer."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        self.peers = []
        self.lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._peer, args=(conn,),
                             daemon=True).start()

    def _peer(self, conn):
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(4096)
            if not chunk:
                return
            data += chunk
        head = data.decode("latin-1")
        self.last_head = head
        if "Authorization: Bearer fixture-credential" not in head:
            conn.sendall(b"HTTP/1.1 401 Unauthorized\r\n\r\n")
            conn.close()
            return
        key = re.search(r"Sec-WebSocket-Key: (\S+)", head).group(1)
        accept = base64.b64encode(hashlib.sha1(
            (key + GUID).encode()).digest()).decode()
        with self.lock:
            self.peers.append(conn)
        conn.sendall(("HTTP/1.1 101 Switching Protocols\r\n"
                      "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        buf = data.split(b"\r\n\r\n", 1)[1]
        try:
            while True:
                while len(buf) < 2:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                length = buf[1] & 0x7F
                offset = 2
                if length == 126:
                    length = struct.unpack("!H", buf[2:4])[0]
                    offset = 4
                mask = buf[offset:offset + 4]
                offset += 4
                while len(buf) < offset + length:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                payload = bytes(b ^ mask[i % 4] for i, b in
                                enumerate(buf[offset:offset + length]))
                buf = buf[offset + length:]
                if payload == b"":
                    continue
                frame = struct.pack("!BB", 0x81, len(payload)) + payload \
                    if len(payload) < 126 else \
                    struct.pack("!BBH", 0x81, 126, len(payload)) + payload
                with self.lock:
                    others = [p for p in self.peers if p is not conn]
                for other in others:
                    other.sendall(frame)
        except OSError:
            pass

    def close(self):
        self.sock.close()
        with self.lock:
            peers, self.peers = self.peers, []
        for peer in peers:
            try:
                peer.close()
            except OSError:
                pass


class RelayClientTest(unittest.TestCase):
    def test_two_peers_exchange_typed_and_bad_credential_refused(self):
        relay = FakeRelay()
        base = f"http://127.0.0.1:{relay.port}"
        try:
            room = RelayRoom("room-1", "fixture-credential", base)
            self.assertNotIn("fixture-credential", repr(room))
            alice = generate_identity("alice")
            bob = generate_identity("bob")
            with connect(room, identity=alice,
                         trusted={"bob": bob.public_key}) as first, \
                    connect(room, identity=bob,
                            trusted={"alice": alice.public_key}) as second:
                self.assertNotIn("token=", relay.last_head.split("\r\n")[0])
                first.send_typed("objection", "review", "unproven edge",
                                 evidence=["log"])
                got = second.recv_typed(timeout=5)
                self.assertEqual(got["kind"], "objection")
                self.assertEqual(got["sender"], "alice")
                second.send_typed("correction", "build", "fixed")
                self.assertEqual(first.recv_typed(timeout=5)["kind"],
                                 "correction")
            with self.assertRaises(ConnectionError):
                connect(RelayRoom("room-1", "wrong-fixture", base))
        finally:
            relay.close()

    def test_recv_timeout_mid_frame_keeps_stream_in_sync(self):
        import socket as _socket
        from kevoroom.relay_client import RelayConnection
        left, right = _socket.socketpair()
        conn = RelayConnection.__new__(RelayConnection)
        conn._sock, conn._buf = left, b""
        try:
            right.sendall(b"\x81\x05h")
            with self.assertRaises(TimeoutError):
                conn.recv_text(timeout=0.2)
            right.sendall(b"ello")
            self.assertEqual(conn.recv_text(timeout=2), "hello")
        finally:
            left.close(); right.close()

    def test_no_proxy_wildcard_bypasses_proxy(self):
        import os
        from unittest import mock
        from kevoroom.relay_client import RelayConnection
        import urllib.parse
        url = urllib.parse.urlsplit("https://relay.example.test")
        with mock.patch.dict(os.environ,
                             {"https_proxy": "http://127.0.0.1:9",
                              "no_proxy": "*"}, clear=False), \
                mock.patch("kevoroom.relay_client.socket."
                           "create_connection") as dial:
            RelayConnection._dial(url, 443, 5)
            dial.assert_called_once_with(("relay.example.test", 443),
                                         timeout=5)

    def test_plain_http_remote_refused(self):
        with self.assertRaises(ValueError):
            connect(RelayRoom("r", "x", "http://relay.example.test"))


class SealedTypedTest(unittest.TestCase):
    def setUp(self):
        self.room = RelayRoom("room-1", "fixture-credential")
        self.alice = generate_identity("alice")
        self.mallory = generate_identity("alice")  # same name, wrong key

    def test_ciphertext_hides_summary_and_forgery_refused(self):
        frame = seal_typed(self.room, self.alice, "objection", "review",
                           "secret summary text")
        self.assertNotIn("secret summary", frame)
        self.assertNotIn("objection", frame)
        got = open_typed(self.room, {"alice": self.alice.public_key},
                         frame, {})
        self.assertEqual(got["summary"], "secret summary text")
        forged = seal_typed(self.room, self.mallory, "done", "build",
                            "trust me")
        with self.assertRaises(ValueError):
            open_typed(self.room, {"alice": self.alice.public_key},
                       forged, {})
        with self.assertRaises(ValueError):  # plaintext refused
            open_typed(self.room, {"alice": self.alice.public_key},
                       encode("done", "build", "plain"), {})

    def test_replay_refused(self):
        frame = seal_typed(self.room, self.alice, "done", "build", "x")
        cache = {}
        open_typed(self.room, {"alice": self.alice.public_key}, frame, cache)
        with self.assertRaises(ValueError):
            open_typed(self.room, {"alice": self.alice.public_key},
                       frame, cache)

    def test_role_pin_and_alg_tamper_refused(self):
        frame = seal_typed(self.room, self.alice, "done", "build", "x")
        with self.assertRaises(ValueError):
            open_typed(self.room,
                       {"alice": {"key": self.alice.public_key,
                                  "roles": ["review"]}}, frame, {})
        import json as _json
        env = _json.loads(frame); env["alg"] = "none"
        with self.assertRaises(ValueError):
            open_typed(self.room, {"alice": self.alice.public_key},
                       _json.dumps(env), {})

    def test_fragment_flood_capped(self):
        import socket as _socket
        from kevoroom.relay_client import RelayConnection
        left, right = _socket.socketpair()
        conn = RelayConnection.__new__(RelayConnection)
        conn._sock, conn._buf, conn._parts = left, b"", []
        try:
            payload = b"x" * 60000
            frame = b"\x01\xfe" + struct.pack("!H", len(payload)) + payload
            right.sendall(frame + frame)  # two fragments, never FIN
            with self.assertRaises(ConnectionError):
                conn.recv_text(timeout=2)
        finally:
            left.close(); right.close()


class ThumbTest(unittest.TestCase):
    def test_dom_audit_script_measures_real_rects(self):
        script = (Path(__file__).resolve().parents[1] / "tools"
                  / "dom_audit.mjs").read_text(encoding="utf-8")
        self.assertIn("getBoundingClientRect", script)
        self.assertIn("backdropFilter", script)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        glass = css.split("@supports", 1)[1]
        self.assertNotIn(":is(main section,.topbar", glass,
                         "panel sections must not carry backdrop blur")

    def test_targets_at_least_48px(self):
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        self.assertIn("Thumb test", css)
        layer = css.split("Thumb test", 1)[1]
        for selector in ("button.ghost", ".rail button", ".view-delete",
                         ".seat", ".ask input"):
            self.assertIn(selector, layer)
        self.assertIn("min-height:3rem", layer)
        self.assertIn("min-width:3rem", layer)
        self.assertIn("gap:.5rem", layer)
        before = css[:css.index("Thumb test")]
        self.assertEqual(before.count("{") - before.count("}"), 0,
                         "thumb layer must sit outside any media query")


if __name__ == "__main__":
    unittest.main()
