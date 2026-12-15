import tempfile, unittest
from pathlib import Path
from kevoroom.clean_link import clean_link
from kevoroom.encrypted_backup import decrypt_backup, encrypt_backup

class CleanLink(unittest.TestCase):
    def test_strips_trackers_keeps_functional(self):
        self.assertEqual(
            clean_link("https://www.youtube.com/watch?v=abc12345678&si=xyz&utm_source=x"),
            "https://www.youtube.com/watch?v=abc12345678")
        self.assertEqual(clean_link("https://example.com/a?page=2&fbclid=z#s"),
                         "https://example.com/a?page=2#s")
    def test_rejects_non_http(self):
        for u in ("", "javascript:alert(1)", "file:///etc/passwd", None):
            with self.assertRaises(ValueError): clean_link(u)

class EncryptedBackup(unittest.TestCase):
    def test_round_trip_and_wrong_passphrase(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "room.db"; src.write_bytes(b"secret-rows")
            enc = Path(d) / "room.db.enc"; out = Path(d) / "out.db"
            encrypt_backup(src, enc, "correct horse")
            self.assertNotIn(b"secret-rows", enc.read_bytes())
            with self.assertRaises(ValueError):
                decrypt_backup(enc, Path(d) / "bad.db", "wrong passphrase")
            decrypt_backup(enc, out, "correct horse")
            self.assertEqual(out.read_bytes(), b"secret-rows")
            with self.assertRaises(ValueError):
                encrypt_backup(src, enc, "correct horse")  # no overwrite
if __name__ == "__main__": unittest.main()
