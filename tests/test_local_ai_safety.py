"""Local-AI safety guards (Dec 13 video lessons).

KevoRoom has no model download/loading and no RAM-tier messaging today;
these tests keep it that way unless a future change does it safely:
loopback-only bind, and no pickle-style model loading ever.
"""
import inspect, tempfile, unittest
from pathlib import Path
from kevoroom.server import check_bind_host, serve

PKG = Path(__file__).resolve().parent.parent / "kevoroom"

# Pickle-family / code-executing model formats and loaders. A future
# local model must be .gguf/.safetensors with SHA-256 verification.
BANNED = ["pickle", "joblib", "trust_remote_code", "from_pretrained",
          "torch.load", ".pkl", ".ckpt", ".pth", "urlretrieve"]

class BindGuardTest(unittest.TestCase):
    def test_serve_defaults_to_loopback(self):
        self.assertEqual(
            inspect.signature(serve).parameters["host"].default, "127.0.0.1")

    def test_loopback_hosts_allowed(self):
        for host in ("127.0.0.1", "localhost"):
            self.assertEqual(check_bind_host(host), host)

    def test_non_loopback_hosts_refused(self):
        for host in ("0.0.0.0", "::", "", "192.168.1.10", "example.com"):
            with self.assertRaises(ValueError, msg=host):
                check_bind_host(host)

    def test_serve_refuses_before_creating_db(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "room.db"
            with self.assertRaises(ValueError):
                serve(db_path=str(db), host="0.0.0.0", port=0)
            self.assertFalse(db.exists())

class ModelLoadingGuardTest(unittest.TestCase):
    def test_no_unsafe_model_loading_in_package(self):
        for path in sorted(PKG.glob("*.py")):
            text = path.read_text(encoding="utf-8").lower()
            for token in BANNED:
                self.assertNotIn(token, text, f"{token!r} in {path.name}")
            self.assertNotIn("0.0.0.0", text, f"wildcard bind in {path.name}")

    def test_any_future_model_format_needs_sha256(self):
        for path in sorted(PKG.glob("*.py")):
            text = path.read_text(encoding="utf-8").lower()
            if ".gguf" in text or ".safetensors" in text:
                self.assertIn("sha256", text,
                              f"model format without SHA-256 in {path.name}")

if __name__ == "__main__":
    unittest.main()
