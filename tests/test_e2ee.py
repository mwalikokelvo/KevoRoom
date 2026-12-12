import base64, json, unittest

try:
    import cryptography  # noqa: F401
    HAVE_CRYPTO = True
except ImportError:
    HAVE_CRYPTO = False

from kevoroom import Room
from kevoroom import e2ee


@unittest.skipUnless(HAVE_CRYPTO, "cryptography not installed (requirements-e2ee.txt)")
class VectorTest(unittest.TestCase):
    def test_rfc7748_x25519(self):
        from cryptography.hazmat.primitives.asymmetric.x25519 import (
            X25519PrivateKey, X25519PublicKey)
        from cryptography.hazmat.primitives import serialization
        alice_priv = X25519PrivateKey.from_private_bytes(bytes.fromhex(
            "77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"))
        alice_pub = alice_priv.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.assertEqual(alice_pub.hex(),
                         "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")
        bob_pub = X25519PublicKey.from_public_bytes(bytes.fromhex(
            "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"))
        self.assertEqual(alice_priv.exchange(bob_pub).hex(),
                         "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")

    def test_rfc5869_hkdf_sha256_case1(self):
        okm = e2ee.hkdf_sha256(bytes.fromhex("0b" * 22),
                               bytes.fromhex("000102030405060708090a0b0c"),
                               bytes.fromhex("f0f1f2f3f4f5f6f7f8f9"), 42)
        self.assertEqual(okm.hex(),
                         "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d"
                         "56ecc4c5bf34007208d5b887185865")

    def test_rfc8439_chacha20poly1305_aead(self):
        key = bytes.fromhex("808182838485868788898a8b8c8d8e8f"
                            "909192939495969798999a9b9c9d9e9f")
        nonce = bytes.fromhex("070000004041424344454647")
        aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
        plaintext = ("Ladies and Gentlemen of the class of '99: If I could "
                     "offer you only one tip for the future, sunscreen would be it.")
        env = e2ee.encrypt_message(key, plaintext, aad, 1, "dev", nonce=nonce)
        self.assertEqual(base64.b64decode(env["ciphertext"]).hex(),
                         "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d63dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b3692ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc3ff4def08e4b7a9de576d26586cec64b61161ae10b594f09e26a7e902ecbd0600691")
        self.assertEqual(e2ee.decrypt_message(key, env, aad), plaintext)


@unittest.skipUnless(HAVE_CRYPTO, "cryptography not installed (requirements-e2ee.txt)")
class E2EEFlowTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"])
        c = self.r.register_agent("codex", "builder")
        self.codex = self.r.auth(c["token"]); self.codex_id = c["agent_id"]
        self.kdev_key = e2ee.generate_device_key()
        self.cdev_key = e2ee.generate_device_key()
        self.kdev = self.r.register_device(self.kelvin, "phone", self.kdev_key["public_key"])
        self.cdev = self.r.register_device(self.codex, "laptop", self.cdev_key["public_key"])
        self.assertEqual(self.kdev["fingerprint"], self.kdev_key["fingerprint"])
        self.room = self.r.create_room(self.kelvin, "private-ops", e2ee=True)
        self.r.add_member(self.kelvin, "private-ops", self.codex_id)
        self.recovery = e2ee.generate_recovery_key()
        self.room_key = e2ee.generate_room_key()
        self._setup(1, self.room_key, [self.kdev, self.cdev],
                    [self.kdev_key, self.cdev_key])

    def _setup(self, version, room_key, devices, keys):
        wraps = [{"kind": "device", "device_id": d["id"],
                  "envelope": e2ee.wrap_room_key(
                      room_key, key["public_key"],
                      e2ee.room_key_context(self.room["room_id"], version, d["id"]))}
                 for d, key in zip(devices, keys)]
        wraps.append({"kind": "recovery",
                      "envelope": e2ee.wrap_with_recovery(
                          room_key, self.recovery,
                          e2ee.room_key_context(self.room["room_id"], version, "recovery"))})
        return self.r.setup_room_keys(self.kelvin, "private-ops", version, wraps)

    def _post(self, actor, device, room_key, version, text):
        aad = e2ee.message_aad(self.room["room_id"], version, actor["id"], device["id"])
        env = e2ee.encrypt_message(room_key, text, aad, version, device["id"])
        return self.r.post_message(actor, "private-ops", envelope=env), env

    def test_server_blind_round_trip(self):
        secret = "meet at the mission gate at dawn"
        self._post(self.kelvin, self.kdev, self.room_key, 1, secret)
        # Server storage holds no plaintext and no private/room keys.
        dump = json.dumps(self.r.export(self.kelvin))
        self.assertNotIn(secret, dump)
        self.assertNotIn(self.kdev_key["private_key"], dump)
        self.assertNotIn(base64.b64encode(self.room_key).decode(), dump)
        self.assertNotIn(self.recovery, dump)
        # Codex fetches only its own wrap and decrypts locally.
        wraps = self.r.room_key_wraps(self.codex, "private-ops")["wraps"]
        self.assertEqual([w["kind"] for w in wraps], ["device"])
        key = e2ee.unwrap_room_key(
            wraps[0]["envelope"], self.cdev_key["private_key"],
            e2ee.room_key_context(self.room["room_id"], 1, self.cdev["id"]))
        self.assertEqual(key, self.room_key)
        msg = self.r.list_messages(self.codex, "private-ops")[0]
        self.assertEqual(msg["body"], "")
        env = json.loads(msg["envelope"])
        aad = e2ee.message_aad(self.room["room_id"], 1, self.kelvin["id"], self.kdev["id"])
        self.assertEqual(e2ee.decrypt_message(key, env, aad), secret)
        # Tamper and wrong AAD both fail authentication.
        bad = dict(env, ciphertext=base64.b64encode(
            bytes([base64.b64decode(env["ciphertext"])[0] ^ 1]) +
            base64.b64decode(env["ciphertext"])[1:]).decode())
        with self.assertRaises(Exception):
            e2ee.decrypt_message(key, bad, aad)
        with self.assertRaises(Exception):
            e2ee.decrypt_message(key, env, aad + b"x")

    def test_recovery_wrap_owner_only_and_restores(self):
        wraps = self.r.room_key_wraps(self.kelvin, "private-ops")["wraps"]
        rec = [w for w in wraps if w["kind"] == "recovery"][0]
        key = e2ee.unwrap_with_recovery(
            rec["envelope"], self.recovery,
            e2ee.room_key_context(self.room["room_id"], 1, "recovery"))
        self.assertEqual(key, self.room_key)
        with self.assertRaises(Exception):  # wrong recovery key fails
            e2ee.unwrap_with_recovery(
                rec["envelope"], e2ee.generate_recovery_key(),
                e2ee.room_key_context(self.room["room_id"], 1, "recovery"))

    def test_rotation_after_device_revocation(self):
        self._post(self.kelvin, self.kdev, self.room_key, 1, "old secret")
        out = self.r.revoke_device(self.kelvin, self.cdev["id"])
        self.assertEqual(out["rotation_pending_rooms"], ["private-ops"])
        self.assertTrue(self.r.e2ee_status(self.kelvin, "private-ops")["key_pending"])
        new_key = e2ee.generate_room_key()
        # Revoked device cannot be a wrap target.
        with self.assertRaises(PermissionError):
            self._setup(2, new_key, [self.kdev, self.cdev],
                        [self.kdev_key, self.cdev_key])
        self._setup(2, new_key, [self.kdev], [self.kdev_key])
        self.assertFalse(self.r.e2ee_status(self.kelvin, "private-ops")["key_pending"])
        self._post(self.kelvin, self.kdev, new_key, 2, "new secret")
        msgs = self.r.list_messages(self.kelvin, "private-ops")
        env2 = [json.loads(m["envelope"]) for m in msgs
                if json.loads(m["envelope"])["key_version"] == 2][0]
        aad2 = e2ee.message_aad(self.room["room_id"], 2, self.kelvin["id"], self.kdev["id"])
        with self.assertRaises(Exception):  # old room key cannot read v2
            e2ee.decrypt_message(self.room_key, env2, aad2)
        self.assertEqual(e2ee.decrypt_message(new_key, env2, aad2), "new secret")
        # Revoked device fetches no wraps at all; old-version posting rejected.
        versions = {w["key_version"] for w in
                    self.r.room_key_wraps(self.codex, "private-ops")["wraps"]}
        self.assertEqual(versions, set())
        with self.assertRaises(ValueError):
            self._post(self.kelvin, self.kdev, self.room_key, 1, "stale")

    def test_guards(self):
        outsider = self.r.auth(self.r.register_agent("guest")["token"])
        with self.assertRaises(PermissionError):
            self.r.room_key_wraps(outsider, "private-ops")
        with self.assertRaises(ValueError):  # E2EE never public
            self.r.create_room(self.kelvin, "show", visibility="public-read", e2ee=True)
        with self.assertRaises(ValueError):  # exactly one recovery wrap
            self.r.setup_room_keys(self.kelvin, "private-ops", 2,
                [{"kind": "device", "device_id": self.kdev["id"],
                  "envelope": e2ee.wrap_room_key(
                      e2ee.generate_room_key(), self.kdev_key["public_key"],
                      e2ee.room_key_context(self.room["room_id"], 2, self.kdev["id"]))}])
        with self.assertRaises(ValueError):  # versions advance by one only
            self._setup(3, e2ee.generate_room_key(), [self.kdev], [self.kdev_key])
        # Non-member device cannot send; digest never sees E2EE bodies.
        self._post(self.kelvin, self.kdev, self.room_key, 1, "hidden words")
        self.assertNotIn("hidden words", json.dumps(self.r.digest(self.kelvin)))
        self.assertIn("summarise locally",
                      self.r.e2ee_status(self.kelvin, "private-ops")["limits"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_CRYPTO, "cryptography not installed (requirements-e2ee.txt)")
class ReviewRegressionTest(E2EEFlowTest):
    def test_no_plaintext_smuggling(self):
        aad = e2ee.message_aad(self.room["room_id"], 1, self.kelvin["id"], self.kdev["id"])
        env = e2ee.encrypt_message(self.room_key, "x", aad, 1, self.kdev["id"])
        env["plaintext"] = "SMUGGLED"
        with self.assertRaises(ValueError):
            self.r.post_message(self.kelvin, "private-ops", envelope=env)
        env.pop("plaintext")
        with self.assertRaises(ValueError):  # kind is a fixed label, not free text
            self.r.post_message(self.kelvin, "private-ops", kind="SMUGGLED-KIND", envelope=env)
        self.r.post_message(self.kelvin, "private-ops", envelope=env)
        with self.assertRaises(ValueError):  # replay / nonce reuse rejected
            self.r.post_message(self.kelvin, "private-ops", envelope=env)
        self.assertNotIn("SMUGGLED", json.dumps(self.r.export(self.kelvin)))

    def test_posting_blocked_while_rotation_pending(self):
        self.r.revoke_device(self.kelvin, self.cdev["id"])
        with self.assertRaises(PermissionError):
            self._post(self.kelvin, self.kdev, self.room_key, 1, "too late")

    def test_setup_completeness_and_strict_version(self):
        with self.assertRaises(ValueError):  # excluding a member device
            self._setup(2, e2ee.generate_room_key(), [self.kdev], [self.kdev_key])
        with self.assertRaises(ValueError):  # float version not truncated
            self.r.setup_room_keys(self.kelvin, "private-ops", 2.0, [])
        # Failed setups left state untouched.
        self.assertEqual(self.r.e2ee_status(self.kelvin, "private-ops")["key_version"], 1)


@unittest.skipUnless(HAVE_CRYPTO, "cryptography not installed (requirements-e2ee.txt)")
class ReReviewRegressionTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner"); self.kelvin = self.r.auth(k["token"])
        self.kkey = e2ee.generate_device_key()
        self.kdev = self.r.register_device(self.kelvin, "phone", self.kkey["public_key"])
        self.room = self.r.create_room(self.kelvin, "priv", e2ee=True)
        self.recovery = e2ee.generate_recovery_key(); self.rk = e2ee.generate_room_key()

    def _wraps(self, version, devices_keys):
        wraps = [{"kind": "device", "device_id": d["id"],
                  "envelope": e2ee.wrap_room_key(
                      self.rk, key["public_key"],
                      e2ee.room_key_context(self.room["room_id"], version, d["id"]))}
                 for d, key in devices_keys]
        wraps.append({"kind": "recovery",
                      "envelope": e2ee.wrap_with_recovery(
                          self.rk, self.recovery,
                          e2ee.room_key_context(self.room["room_id"], version, "recovery"))})
        return wraps

    def test_recovery_wrap_device_id_smuggling_rejected(self):
        wraps = self._wraps(1, [(self.kdev, self.kkey)])
        wraps[-1]["device_id"] = "SMUGGLED-PLAINTEXT" * 20
        with self.assertRaises(ValueError):
            self.r.setup_room_keys(self.kelvin, "priv", 1, wraps)
        self.assertNotIn("SMUGGLED", json.dumps(self.r.export(self.kelvin)))

    def test_deviceless_member_then_register_flags_pending(self):
        c = self.r.register_agent("codex", "builder"); codex = self.r.auth(c["token"])
        self.r.add_member(self.kelvin, "priv", c["agent_id"])  # no device yet
        self.r.setup_room_keys(self.kelvin, "priv", 1, self._wraps(1, [(self.kdev, self.kkey)]))
        self.assertFalse(self.r.e2ee_status(self.kelvin, "priv")["key_pending"])
        ckey = e2ee.generate_device_key()
        self.r.register_device(codex, "laptop", ckey["public_key"])
        self.assertTrue(self.r.e2ee_status(self.kelvin, "priv")["key_pending"])

    def test_concurrent_replay_one_winner(self):
        import threading
        self.r.setup_room_keys(self.kelvin, "priv", 1, self._wraps(1, [(self.kdev, self.kkey)]))
        aad = e2ee.message_aad(self.room["room_id"], 1, self.kelvin["id"], self.kdev["id"])
        env = e2ee.encrypt_message(self.rk, "once", aad, 1, self.kdev["id"])
        results = []
        def post():
            try:
                self.r.post_message(self.kelvin, "priv", envelope=dict(env)); results.append("ok")
            except Exception as e:
                results.append(type(e).__name__)
        threads = [threading.Thread(target=post) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(len(self.r.list_messages(self.kelvin, "priv")), 1)


@unittest.skipUnless(HAVE_CRYPTO, "cryptography not installed (requirements-e2ee.txt)")
class SetupLockRegressionTest(ReReviewRegressionTest):
    def test_concurrent_setup_vs_revoke_never_clears_pending(self):
        import threading
        for _ in range(10):
            r = Room(":memory:")
            k = r.register_agent("kelvin", "owner"); kelvin = r.auth(k["token"])
            c = r.register_agent("codex", "builder"); codex = r.auth(c["token"])
            kkey, ckey = e2ee.generate_device_key(), e2ee.generate_device_key()
            kdev = r.register_device(kelvin, "phone", kkey["public_key"])
            cdev = r.register_device(codex, "laptop", ckey["public_key"])
            room = r.create_room(codex, "priv", e2ee=True)  # codex is creator
            r.add_member(codex, "priv", kelvin["id"])
            rec, rk = e2ee.generate_recovery_key(), e2ee.generate_room_key()
            wraps = [{"kind": "device", "device_id": d["id"],
                      "envelope": e2ee.wrap_room_key(
                          rk, key["public_key"],
                          e2ee.room_key_context(room["room_id"], 1, d["id"]))}
                     for d, key in [(kdev, kkey), (cdev, ckey)]]
            wraps.append({"kind": "recovery",
                          "envelope": e2ee.wrap_with_recovery(
                              rk, rec, e2ee.room_key_context(room["room_id"], 1, "recovery"))})
            errors = []
            def setup():
                try: r.setup_room_keys(codex, "priv", 1, wraps)
                except Exception as e: errors.append(e)
            def revoke():
                try: r.revoke_agent(kelvin, c["agent_id"])
                except Exception as e: errors.append(e)
            ts = [threading.Thread(target=setup), threading.Thread(target=revoke)]
            [t.start() for t in ts]; [t.join() for t in ts]
            # Whichever wins, revocation must leave rotation pending and no
            # sqlite interface errors may leak.
            self.assertTrue(r.e2ee_status(kelvin, "priv")["key_pending"])
            self.assertFalse(any("InterfaceError" in type(e).__name__ for e in errors))
