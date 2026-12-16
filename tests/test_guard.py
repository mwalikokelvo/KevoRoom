import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "guard" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


guard = load("guard")
install = load("install")


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for ctx in guard.CONTEXT_FILES:
            p = self.root / ctx
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("ctx\n")
        _, self.rules = guard.load_manifest()

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self, rel, content, **kw):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content)
        g = guard.Guard(self.rules, root=self.root)
        return g.scan([rel], **kw)

    def ids(self, findings):
        return {f["rule"] for f in findings}

    def test_manifest_30_catastrophic_only_blocking(self):
        self.assertEqual(guard.check_manifest(self.rules), [])
        self.assertEqual(len(self.rules), 30)
        blocking = {r for r, v in self.rules.items()
                    if v["mode"] == "block"}
        self.assertEqual(blocking, guard.CATASTROPHIC)
        self.assertEqual({r for r, v in self.rules.items()
                          if v["autofix"]}, {"G22", "G23", "G24"})

    def test_secret_blocks_placeholder_and_allow_do_not(self):
        fake = "sk-" + "a1" * 12
        self.assertIn("G01", self.ids(
            self.scan("a.py", f'key = "{fake}"\n')))
        self.assertNotIn("G01", self.ids(
            self.scan("a.py", 'api_key = "example-placeholder-123"\n')))
        self.assertNotIn("G01", self.ids(self.scan(
            "a.py", f'key = "{fake}"  # guard:allow G01 fixture\n')))
        self.assertIn("G01", self.ids(self.scan(".env", "X=1\n")))

    def test_personal_name_from_env_only(self):
        with mock.patch.dict(os.environ,
                             {"GUARD_NAME_TOKENS": "Zzname,Qqname"}):
            self.assertIn("G02", self.ids(
                self.scan("a.md", "hello Zzname\n")))
            self.assertNotIn("G02", self.ids(
                self.scan("a.md", "hello user\n")))

    def test_unsafe_model_and_wildcard_and_release_and_main(self):
        self.assertIn("G03", self.ids(self.scan("m.gguf", b"weights")))
        self.assertIn("G03", self.ids(self.scan(
            "a.py", 'url = "https://x.test/model.gguf"\n')))
        self.assertNotIn("G03", self.ids(self.scan(
            "a.py", 'url = "https://x.test/model.gguf"\n'
                    'sha256 = "abc"\n')))
        wild = "0.0.0" + ".0"
        self.assertIn("G04", self.ids(self.scan(
            "kevoroom/a.py", f'host = "{wild}"\n')))
        self.assertNotIn("G04", self.ids(self.scan(
            "tests/test_a.py", f'host = "{wild}"\n')))
        release = "gh " + "release create v1"
        self.assertIn("G05", self.ids(self.scan("a.sh", release + "\n")))
        g = guard.Guard(self.rules, root=self.root)
        self.assertIn("G06", self.ids(g.scan([], branch="main")))
        g = guard.Guard(self.rules, root=self.root)
        self.assertNotIn("G06", self.ids(g.scan([], branch="kevo/x")))

    def test_warn_and_shadow_never_block(self):
        findings = self.scan(
            "kevoroom/a.py",
            "import subprocess\nsubprocess.run('x', shell=True)\n"
            "# " + "TO" + "DO later\n" + "x = " + "1" * 130 + "\n")
        modes = {f["rule"]: f["mode"] for f in findings}
        self.assertEqual(modes.get("G08"), "warn")
        self.assertEqual(modes.get("G20"), "shadow")
        self.assertEqual(modes.get("G21"), "shadow")
        self.assertNotIn("block", modes.values())

    def test_ship22_patterns_fire_and_stay_quiet(self):
        cors = "Access-Control-Allow-" + "Origin"
        self.assertIn("G26", self.ids(self.scan(
            "a.py", f'h = {{"{cors}": "*"}}\n')))
        self.assertNotIn("G26", self.ids(self.scan(
            "a.py", f'h = {{"{cors}": "https://own.test"}}\n')))
        self.assertIn("G27", self.ids(self.scan(
            "a.py", "cfg = {'deb" + "ug': True}\n")))
        self.assertNotIn("G27", self.ids(self.scan(
            "a.py", "cfg = {'deb" + "ug': False}\n")))
        handler = "SimpleHTTP" + "RequestHandler"
        self.assertIn("G28", self.ids(self.scan(
            "a.py", f"from http.server import {handler}\n")))
        self.assertNotIn("G28", self.ids(self.scan(
            "a.py", "from http.server import BaseHTTPRequestHandler\n")))
        self.assertIn("G29", self.ids(self.scan(
            "a.py", "logger.info('tok" + "en %s', tok" + "en)\n")))
        self.assertNotIn("G29", self.ids(self.scan(
            "a.py", "logger.info('scan clean')\n")))
        self.assertIn("G30", self.ids(self.scan(
            "a.py", "x = traceback.format_" + "exc()\n")))
        self.assertNotIn("G30", self.ids(self.scan(
            "a.py", "x = 'internal error'\n")))
        modes = {r: self.rules[r]["mode"]
                 for r in ("G26", "G27", "G28", "G29", "G30")}
        self.assertEqual(modes, {"G26": "warn", "G27": "warn",
                                 "G28": "warn", "G29": "shadow",
                                 "G30": "shadow"})

    def test_autofix_whitespace_only(self):
        p = self.root / "a.py"
        p.write_bytes(b"x = 1   \r\ny = 2")
        fixed = guard.autofix(self.root, ["a.py"])
        self.assertEqual(fixed, ["a.py"])
        self.assertEqual(p.read_bytes(), b"x = 1\ny = 2\n")
        secret = "sk-" + "b2" * 12
        p.write_text(f'key = "{secret}"   \n')
        guard.autofix(self.root, ["a.py"])
        self.assertIn(secret, p.read_text())  # never rewrites secrets

    def test_missing_test_and_context_and_metrics(self):
        g = guard.Guard(self.rules, root=self.root)
        findings = g.scan([], changed=["kevoroom/newmod.py"])
        self.assertIn("G19", self.ids(findings))
        (self.root / "guard/CONTEXT.md").unlink()
        g = guard.Guard(self.rules, root=self.root)
        self.assertIn("G25", self.ids(g.scan([])))
        m = guard.metrics(findings, 3, b"manifest", 0.1)
        self.assertEqual(m["files_scanned"], 3)
        self.assertIn("Guard metrics", guard.summary_md(m))

    def test_context_hierarchy_exists_in_repo(self):
        for ctx in guard.CONTEXT_FILES:
            self.assertTrue((ROOT / ctx).exists(), ctx)

    def test_installer_logic_with_fake_git(self):
        store = {"core.hooksPath": "old/hooks"}
        calls = []

        class Out:
            def __init__(self, stdout="", rc=0):
                self.stdout, self.returncode = stdout, rc

        def fake_git(root, *args):
            calls.append(args)
            if args[:3] == ("config", "--local", "--get"):
                v = store.get("core.hooksPath")
                return Out(v + "\n" if v else "", 0 if v else 1)
            if args[:2] == ("config", "--local") and len(args) == 4:
                store["core.hooksPath"] = args[3]
                return Out()
            if args[:3] == ("config", "--local", "--unset"):
                store.pop("core.hooksPath", None)
                return Out()
            if args[:2] == ("rev-parse", "--git-dir"):
                return Out(str(self.root / ".git") + "\n")
            return Out()

        (self.root / ".git").mkdir(exist_ok=True)
        with mock.patch.object(install, "git", fake_git):
            self.assertIn("dry-run", install.install(self.root,
                                                     dry_run=True))
            self.assertEqual(store["core.hooksPath"], "old/hooks")
            install.install(self.root)
            self.assertEqual(store["core.hooksPath"], "guard/hooks")
            install.uninstall(self.root)
            self.assertEqual(store["core.hooksPath"], "old/hooks")

    def test_installer_dry_run_install_uninstall_restores(self):
        repo = self.root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)],
                       check=True)
        subprocess.run(["git", "-C", str(repo), "config", "--local",
                        "core.hooksPath", "old/hooks"], check=True)
        if install.current(repo) != "old/hooks":
            self.skipTest("environment strips core.hooksPath writes; "
                          "installer proof is CI-side (UNVERIFIED here)")
        out = install.install(repo, dry_run=True)
        self.assertIn("dry-run", out)
        self.assertEqual(install.current(repo), "old/hooks")
        install.install(repo)
        self.assertEqual(install.current(repo), "guard/hooks")
        install.install(repo)  # idempotent
        self.assertEqual(install.current(repo), "guard/hooks")
        out = install.uninstall(repo, dry_run=True)
        self.assertIn("dry-run", out)
        self.assertEqual(install.current(repo), "guard/hooks")
        install.uninstall(repo)
        self.assertEqual(install.current(repo), "old/hooks")
        install.uninstall(repo)  # already gone: no crash


if __name__ == "__main__":
    unittest.main()
