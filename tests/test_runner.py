import json, os, subprocess, tempfile, unittest
from pathlib import Path
from kevoroom import Room
from kevoroom.runner import (LocalFileLock, PinggyFallbackTransport, RoomClient,
                             RunnerState, SandboxExecutor, StableRelayTransport,
                             WorktreeManager)
from kevoroom.server import TOOLS, dispatch
from kevoroom.prompting import GATE_TEMPLATE as GATE

FP = "SHA256:" + "A" * 43

class RunnerServer(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner")
        self.kelvin = self.r.auth(k["token"]); self.owner_token = k["token"]
        a = self.r.register_agent("laptop-runner", "runner", ["claim"])
        self.runner = self.r.auth(a["token"]); self.runner_id = a["agent_id"]
        self.runner_token = a["token"]
        b = self.r.register_agent("laptop-runner-2", "runner", ["claim"])
        self.runner2 = self.r.auth(b["token"]); self.runner2_id = b["agent_id"]
        self.r.create_room(self.kelvin, "ops")
        self.r.add_member(self.kelvin, "ops", self.runner_id)
        self.r.add_member(self.kelvin, "ops", self.runner2_id)
        for aid, name in ((self.runner_id, "laptop"), (self.runner2_id, "laptop2")):
            self.r.runner_register(self.kelvin, aid, name, "pinggy-fallback",
                                   ["mwalikokelvo/KevoRoom"],
                                   ["git_status", "python_unittest"], FP)

    def test_register_validation_and_owner_only(self):
        with self.assertRaises(PermissionError):
            self.r.runner_register(self.runner, self.runner2_id, "x", "local",
                                   ["KevoRoom"], ["git_status"])
        with self.assertRaises(ValueError):  # remote needs pinned fingerprint
            self.r.runner_register(self.kelvin, self.runner_id, "x",
                                   "pinggy-fallback", ["KevoRoom"], ["git_status"], "")
        with self.assertRaises(ValueError):  # no arbitrary commands, ever
            self.r.runner_register(self.kelvin, self.runner_id, "x", "local",
                                   ["KevoRoom"], ["rm_rf"])
        with self.assertRaises(ValueError):
            self.r.runner_register(self.kelvin, self.runner_id, "x", "local",
                                   [], ["git_status"])
        listed = self.r.runner_list(self.runner)
        self.assertEqual([x["agent_id"] for x in listed], [self.runner_id])  # self only
        self.assertEqual(len(self.r.runner_list(self.kelvin)), 2)

    def test_heartbeat_health_pause_revoke(self):
        h = self.r.runner_heartbeat(self.runner, "online", "fingerprint not yet verified")
        self.assertEqual(h["health"], "degraded")  # self-reported online is not trust
        with self.assertRaises(PermissionError):  # runner cannot attest itself
            self.r.runner_attest_transport(self.runner, self.runner_id, FP)
        with self.assertRaises(PermissionError):  # wrong fingerprint
            self.r.runner_attest_transport(self.kelvin, self.runner_id, "SHA256:" + "B" * 43)
        self.r.runner_attest_transport(self.kelvin, self.runner_id, FP)
        h = self.r.runner_heartbeat(self.runner, "online", "watcher verified")
        self.assertEqual(h["health"], "online")
        with self.assertRaises(ValueError):  # addresses are never stored
            self.r.runner_heartbeat(self.runner, "online", "tcp://host.example:1234")
        self.assertEqual(self.r.runner_heartbeat(self.runner, "degraded")["health"], "degraded")
        self.r.runner_set_paused(self.kelvin, self.runner_id, True)
        h = self.r.runner_heartbeat(self.runner, "online")  # heartbeat still allowed
        self.assertEqual(h["health"], "paused"); self.assertTrue(h["paused"])
        t = self.r.create_task(self.kelvin, "ops", "Paused work", repo="KevoRoom", gate=GATE)
        with self.assertRaises(PermissionError):
            self.r.runner_claim(self.runner, t["task_id"])
        self.r.runner_set_paused(self.kelvin, self.runner_id, False)
        self.r.runner_claim(self.runner, t["task_id"])
        self.r.runner_revoke(self.kelvin, self.runner_id)
        with self.assertRaises(PermissionError):
            self.r.auth(self.runner_token)
        task = [x for x in self.r.list_tasks(self.kelvin, "ops")][0]
        self.assertEqual(task["status"], "Queued"); self.assertIsNone(task["owner_id"])
        self.assertEqual(self.r.runner_list(self.kelvin)[0]["health"], "revoked")

    def test_claim_manifest_repo_allowlist_and_run_lifecycle(self):
        bad = self.r.create_task(self.kelvin, "ops", "Other repo", repo="AnF", gate=GATE)
        with self.assertRaises(PermissionError):
            self.r.runner_claim(self.runner, bad["task_id"])
        t = self.r.create_task(self.kelvin, "ops", "Fix the thing!", repo="KevoRoom", gate=GATE)
        claim = self.r.runner_claim(self.runner, t["task_id"])
        m = claim["manifest"]
        self.assertTrue(m["branch"].startswith("kevo/")); self.assertFalse(m["shell"])
        self.assertFalse(m["network_enforced"])
        self.assertIn("git_status", m["command_profiles"])
        with self.assertRaises(PermissionError):  # profile not allowlisted for runner
            self.r.runner_start_run(self.runner, t["task_id"], "node_test")
        run = self.r.runner_start_run(self.runner, t["task_id"], "git_status")
        with self.assertRaises(PermissionError):  # one active run per runner
            self.r.runner_start_run(self.runner, t["task_id"], "git_status")
        hb = self.r.runner_run_heartbeat(self.runner, run["run_id"])
        self.assertFalse(hb["abort_requested"])
        self.r.runner_set_paused(self.kelvin, self.runner_id, True)
        hb = self.r.runner_run_heartbeat(self.runner, run["run_id"])
        self.assertTrue(hb["abort_requested"])  # pause reaches the active run
        with self.assertRaises(ValueError):  # no completed after abort requested
            self.r.runner_finish_run(self.runner, run["run_id"], "completed", 0)
        done = self.r.runner_finish_run(self.runner, run["run_id"], "aborted", -1, "paused")
        self.assertEqual(done["status"], "aborted")
        with self.assertRaises(ValueError):  # finished runs are immutable
            self.r.runner_finish_run(self.runner, run["run_id"], "completed", 0)
        actions = [a["action"] for a in self.r.audit_log(self.kelvin)]
        for expected in ("runner_register", "runner_claim", "runner_run_start",
                         "runner_pause", "runner_run_finish"):
            self.assertIn(expected, actions)

    def test_file_locks_conflict_overlap_and_release(self):
        t1 = self.r.create_task(self.kelvin, "ops", "One", repo="KevoRoom", gate=GATE)
        t2 = self.r.create_task(self.kelvin, "ops", "Two", repo="KevoRoom", gate=GATE)
        self.r.runner_claim(self.runner, t1["task_id"])
        self.r.runner_claim(self.runner2, t2["task_id"])
        self.r.runner_acquire_locks(self.runner, t1["task_id"], ["kevoroom/core.py"])
        with self.assertRaises(PermissionError):  # same file, other claim
            self.r.runner_acquire_locks(self.runner2, t2["task_id"], ["kevoroom/core.py"])
        with self.assertRaises(PermissionError):  # parent dir overlaps child lock
            self.r.runner_acquire_locks(self.runner2, t2["task_id"], ["kevoroom"])
        self.r.runner_acquire_locks(self.runner2, t2["task_id"], ["tests/test_runner.py"])
        for bad_path in ("../escape.py", "/abs.py", ".git/config", "C:/win.py"):
            with self.assertRaises(ValueError):
                self.r.runner_acquire_locks(self.runner, t1["task_id"], [bad_path])
        self.r.runner_release_locks(self.runner, t1["task_id"])
        self.assertTrue(self.r.runner_acquire_locks(
            self.runner2, t2["task_id"], ["kevoroom/core.py"])["ok"])

    def test_dispatch_dashboard_export(self):
        self.assertIn("runner_claim", TOOLS)
        self.r.runner_attest_transport(self.kelvin, self.runner_id, FP)
        out = dispatch(self.r, self.runner_token, "runner_heartbeat",
                       {"transport_status": "online", "detail": "watcher verified"})
        self.assertEqual(out["health"], "online")
        dash = self.r.dashboard(self.kelvin)
        self.assertEqual(dash["runners"]["counts"].get("online"), 1)
        exp = self.r.export(self.kelvin)
        self.assertEqual(len(exp["runners"]), 2); self.assertIn("runner_runs", exp)
        self.assertNotIn("token", json.dumps(exp["runners"]).lower().replace("token_hash", ""))

class RunnerLocal(unittest.TestCase):
    def _git_repo(self, root):
        repo = Path(root) / "repo"; repo.mkdir()
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, env=env, check=True)
        (repo / "tests").mkdir(); (repo / "tests" / "test_ok.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n def test_ok(self): self.assertTrue(True)\n")
        (repo / "README.md").write_text("x\n")
        subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, env=env, check=True)
        return repo

    def test_worktree_executor_state_and_audit(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._git_repo(td)
            wm = WorktreeManager(repo, Path(td) / "worktrees")
            made = wm.create("abcdef123456", "Fix Thing")
            self.assertTrue(Path(made["path"]).is_dir())
            self.assertTrue(made["branch"].startswith("kevo/abcdef12-"))
            with self.assertRaises(PermissionError):  # no reuse of a live worktree
                wm.create("abcdef123456", "Fix Thing")
            state = RunnerState(Path(td) / "state.json")
            manifest = {"worktree": made["worktree"], "branch": made["branch"],
                        "command_profiles": ["python_unittest", "git_status"],
                        "max_runtime_seconds": 600, "max_output_bytes": 100000}
            ex = SandboxExecutor(made["path"], Path(td) / "audit.jsonl", state,
                                 manifest=manifest)
            out = ex.run("python_unittest")
            with self.assertRaises(PermissionError):  # outside manifest subset
                ex.run("node_test")
            self.assertEqual(out["exit_code"], 0); self.assertFalse(out["shell"])
            with self.assertRaises(PermissionError):  # arbitrary command refused
                ex.run("rm_rf")
            state.set_paused(True)
            with self.assertRaises(PermissionError):
                ex.run("git_status")
            state.set_paused(False); state.revoke()
            with self.assertRaises(PermissionError):
                ex.run("git_status")
            audit = Path(td, "audit.jsonl").read_text()
            self.assertIn("python_unittest", audit); self.assertNotIn("test_ok", audit)
            self.assertTrue(wm.remove(made["worktree"], force=True)["ok"])
            with self.assertRaises(PermissionError):
                wm.remove("../repo", force=True)

    def test_local_file_lock_expiry_and_token(self):
        with tempfile.TemporaryDirectory() as td:
            a = LocalFileLock(td, "KevoRoom", "kevoroom/core.py", "a", "t1")
            a.acquire()
            b = LocalFileLock(td, "KevoRoom", "kevoroom/core.py", "b", "t2")
            with self.assertRaises(PermissionError):
                b.acquire()
            self.assertFalse(b.release())  # cannot release another owner's lock
            a.release(); b.acquire(); b.release()
            stale = LocalFileLock(td, "KevoRoom", "x.py", "a", "t1", ttl_seconds=-1)
            stale.acquire()
            fresh = LocalFileLock(td, "KevoRoom", "x.py", "b", "t2")
            fresh.acquire(); fresh.release()  # expired lock stealable

    def test_transports_and_client_rules(self):
        with self.assertRaises(ValueError):
            PinggyFallbackTransport("example.invalid", 443, "")
        p = PinggyFallbackTransport("127.0.0.1", 1, FP)
        self.assertEqual(p.health(timeout=1)["status"], "offline")
        self.assertNotIn("127.0.0.1", json.dumps(p.describe()))  # address never persisted
        s = StableRelayTransport()
        self.assertEqual(s.health()["status"], "offline")
        self.assertIn("UNVERIFIED", s.health()["detail"])
        with self.assertRaises(ValueError):  # no cleartext token to a network host
            RoomClient("http://example.com:8765", "tok")
        self.assertTrue(RoomClient("http://127.0.0.1:8765", "tok"))
        with self.assertRaises(ValueError):
            RoomClient("https://room.example.com", "")

if __name__ == "__main__":
    unittest.main()


class RunnerReviewFixes(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner"); self.kelvin = self.r.auth(k["token"])
        a = self.r.register_agent("runner", "runner", ["claim"])
        self.runner = self.r.auth(a["token"]); self.runner_id = a["agent_id"]
        b = self.r.register_agent("runner2", "runner", ["claim"])
        self.runner2 = self.r.auth(b["token"]); self.runner2_id = b["agent_id"]
        self.r.create_room(self.kelvin, "ops")
        self.r.add_member(self.kelvin, "ops", self.runner_id)
        self.r.add_member(self.kelvin, "ops", self.runner2_id)
        for aid in (self.runner_id, self.runner2_id):
            self.r.runner_register(self.kelvin, aid, "laptop", "local",
                                   ["mwalikokelvo/KevoRoom"], ["git_status"])

    def test_generic_claim_cannot_bypass_allowlist_or_pause(self):
        t = self.r.create_task(self.kelvin, "ops", "Other", repo="AnF", gate=GATE)
        self.r.claim_task(self.runner, t["task_id"])  # generic claim succeeds...
        with self.assertRaises(PermissionError):  # ...but run start re-checks repo
            self.r.runner_start_run(self.runner, t["task_id"], "git_status")
        self.r.runner_set_paused(self.kelvin, self.runner_id, True)
        t2 = self.r.create_task(self.kelvin, "ops", "Paused", repo="KevoRoom", gate=GATE)
        with self.assertRaises(PermissionError):  # runner pause blocks generic claim
            self.r.claim_task(self.runner, t2["task_id"])
        with self.assertRaises(PermissionError):  # and generic completion
            self.r.complete_task(self.runner, t["task_id"], evidence="x")
        # re-register while paused must not silently unpause
        self.r.runner_register(self.kelvin, self.runner_id, "laptop", "local",
                               ["mwalikokelvo/KevoRoom"], ["git_status", "node_test"])
        self.assertTrue(self.r.runner_list(self.kelvin)[0]["paused"])

    def test_lock_namespace_canonical(self):
        t1 = self.r.create_task(self.kelvin, "ops", "One", repo="KevoRoom", gate=GATE)
        t2 = self.r.create_task(self.kelvin, "ops", "Two", repo="mwalikokelvo/KevoRoom", gate=GATE)
        self.r.runner_claim(self.runner, t1["task_id"])
        self.r.runner_claim(self.runner2, t2["task_id"])
        self.r.runner_acquire_locks(self.runner, t1["task_id"], ["KevoRoom/Core.py"])
        with self.assertRaises(PermissionError):  # repo spelling + case variant
            self.r.runner_acquire_locks(self.runner2, t2["task_id"], ["kevoroom/core.py"])
        with self.assertRaises(ValueError):  # nested .git rejected
            self.r.runner_acquire_locks(self.runner, t1["task_id"], ["sub/.git/config"])

    def test_generic_revoke_cleans_runner_state(self):
        t = self.r.create_task(self.kelvin, "ops", "Work", repo="KevoRoom", gate=GATE)
        self.r.runner_claim(self.runner, t["task_id"])
        self.r.runner_acquire_locks(self.runner, t["task_id"], ["a.py"])
        self.r.runner_start_run(self.runner, t["task_id"], "git_status")
        self.r.revoke_agent(self.kelvin, self.runner_id)  # generic path
        listed = self.r.runner_list(self.kelvin)[0]
        self.assertEqual(listed["health"], "revoked"); self.assertEqual(listed["file_locks"], 0)
        self.assertIsNone(listed["active_run"])
        task = self.r.list_tasks(self.kelvin, "ops")[0]
        self.assertEqual(task["status"], "Queued")

    def test_corrupt_local_state_fails_closed_and_local_overlap(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "state.json"; path.write_text("{truncated")
            state = RunnerState(path)
            self.assertTrue(state.status()["revoked"])
            with self.assertRaises(PermissionError):
                state.assert_can_execute()
            a = LocalFileLock(td, "KevoRoom", "kevoroom", "a", "t1"); a.acquire()
            b = LocalFileLock(td, "mwalikokelvo/KevoRoom", "kevoroom/core.py", "b", "t2")
            with self.assertRaises(PermissionError):  # parent/child overlap locally
                b.acquire()
            a.release()

class RunnerBlockerFixes(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("kelvin", "owner"); self.kelvin = self.r.auth(k["token"])
        a = self.r.register_agent("runner", "runner", ["claim"])
        self.runner = self.r.auth(a["token"]); self.runner_id = a["agent_id"]
        self.r.create_room(self.kelvin, "ops")
        self.r.add_member(self.kelvin, "ops", self.runner_id)
        self.r.runner_register(self.kelvin, self.runner_id, "laptop", "local",
                               ["KevoRoom"], ["git_status"])

    def test_unpause_and_global_pause_never_allow_completed(self):
        t = self.r.create_task(self.kelvin, "ops", "Work", repo="KevoRoom", gate=GATE)
        self.r.runner_claim(self.runner, t["task_id"])
        run = self.r.runner_start_run(self.runner, t["task_id"], "git_status")
        self.r.runner_set_paused(self.kelvin, self.runner_id, True)
        self.r.runner_set_paused(self.kelvin, self.runner_id, False)  # unpause
        with self.assertRaises(ValueError):  # abort is terminal-for-completion
            self.r.runner_finish_run(self.runner, run["run_id"], "completed", 0)
        self.assertEqual(self.r.runner_finish_run(
            self.runner, run["run_id"], "aborted", -1)["status"], "aborted")
        t2 = self.r.create_task(self.kelvin, "ops", "Work2", repo="KevoRoom", gate=GATE)
        self.r.runner_claim(self.runner, t2["task_id"])
        run2 = self.r.runner_start_run(self.runner, t2["task_id"], "git_status")
        self.r.set_pause(self.kelvin, "global", None, True)
        with self.assertRaises(ValueError):
            self.r.runner_finish_run(self.runner, run2["run_id"], "completed", 0)

    def test_local_lock_canonical_and_corrupt_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            a = LocalFileLock(td, "KevoRoom", "a.py", "a", "t1"); a.acquire()
            b = LocalFileLock(td, "mwalikokelvo/KevoRoom", "a.py", "b", "t2")
            self.assertEqual(a.file, b.file)  # same canonical lock file
            with self.assertRaises(PermissionError):
                b.acquire()
            a.release()
            Path(td, "deadbeef.lock").write_text("{corrupt")
            c = LocalFileLock(td, "KevoRoom", "b.py", "c", "t3")
            with self.assertRaises(PermissionError):  # corrupt lock fails closed
                c.acquire()

    def test_executor_abort_and_manifest_cap_clamp(self):
        with tempfile.TemporaryDirectory() as td:
            ex = SandboxExecutor(td, Path(td) / "audit.jsonl",
                                 manifest={"worktree": Path(td).name, "branch": "",
                                           "command_profiles": ["git_status"],
                                           "max_runtime_seconds": -5,
                                           "max_output_bytes": -5},
                                 abort_check=lambda: True)
            self.assertGreaterEqual(ex.max_output, 1024)
            self.assertGreaterEqual(ex.max_runtime, 1)

class RunnerFinalFixes(unittest.TestCase):
    def test_empty_run_id_rejected_before_execution(self):
        from kevoroom.runner import main
        with tempfile.TemporaryDirectory() as td:
            manifest = Path(td) / "m.json"; manifest.write_text("{}")
            with self.assertRaises(ValueError):
                main(["--state", str(Path(td) / "s.json"), "run", "git_status",
                      "--worktree", td, "--manifest", str(manifest), "--run-id", "  "])

    def test_mutex_release_only_own_token(self):
        with tempfile.TemporaryDirectory() as td:
            a = LocalFileLock(td, "KevoRoom", "a.py", "a", "t1")
            mutex = a._mutex()
            b = LocalFileLock(td, "KevoRoom", "b.py", "b", "t2")
            b._mutex_token = "not-the-owner"
            b._release_mutex(mutex)
            self.assertTrue(mutex.exists())  # cannot delete another holder's mutex
            a._release_mutex(mutex)
            self.assertFalse(mutex.exists())
