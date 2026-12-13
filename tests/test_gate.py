import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from kevoroom.core import Room
from kevoroom.gate import execute_local
from kevoroom.server import dispatch


def git(path, *args):
    return subprocess.run(
        ["git", "-C", str(path), *args], check=True, capture_output=True,
        text=True, env={**os.environ, "GIT_AUTHOR_NAME": "Test",
                        "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "Test",
                        "GIT_COMMITTER_EMAIL": "t@example.com"}).stdout.strip()


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "demo"
        self.repo.mkdir()
        git(self.repo, "init", "-b", "main")
        (self.repo / "a.txt").write_text("one\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "first")
        git(self.repo, "checkout", "-b", "kevo/feature")
        (self.repo / "b.txt").write_text("bee\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "feature")
        self.feature_sha = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "main")
        (self.repo / "c.txt").write_text("see\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "main work")
        git(self.repo, "branch", "kevo-never-merge")

        self.room = Room(":memory:")
        self.owner = self.room.register_agent("kelvin", "owner")
        self.kelvin = self.room.auth(self.owner["token"])
        self.bot = self.room.register_agent("codex", "builder",
                                            ["read", "post", "claim"])
        self.codex = self.room.auth(self.bot["token"])
        self.room.create_room(self.kelvin, "ops")
        self.room.add_member(self.kelvin, "ops", self.bot["agent_id"])
        self.room.git_register_repo(
            self.kelvin, "Demo", str(self.repo), "mwalikokelvo/Demo",
            never_merge=["kevo-never-merge"])

    def tearDown(self):
        self.tmp.cleanup()

    def _merge_proposal(self, branch="kevo/feature", author="codex"):
        return self.room.gate_create_proposal(
            self.codex, "merge", "Demo", branch, "main",
            "mwalikokelvo/Demo#3", author=author)

    def test_merge_gate_requires_green_independent_review_evidence(self):
        p = self._merge_proposal()
        with self.assertRaises(PermissionError):  # checks unknown
            self.room.gate_approve(self.kelvin, p["id"])
        with self.assertRaises(ValueError):  # green without evidence link
            self.room.gate_record_evidence(
                self.codex, p["id"], checks_state="green")
        with self.assertRaises(PermissionError):  # self-review
            self.room.gate_record_evidence(
                self.codex, p["id"], checks_state="green",
                review_state="approved", reviewer="codex",
                evidence_url="https://github.com/mwalikokelvo/Demo/pull/3")
        self.room.gate_record_evidence(
            self.codex, p["id"], checks_state="green",
            review_state="approved", reviewer="kevo",
            evidence_url="https://github.com/mwalikokelvo/Demo/pull/3")
        approved = dispatch(self.room, self.owner["token"], "gate_approve",
                            {"proposal_id": p["id"]})
        self.assertEqual(approved["status"], "queued")
        # Never-merge branch blocked at creation; main direct blocked.
        with self.assertRaises(PermissionError):
            self._merge_proposal(branch="kevo-never-merge")
        with self.assertRaises(ValueError):
            self.room.gate_create_proposal(
                self.codex, "rebase", "Demo", "main", "main")
        with self.assertRaises(PermissionError):
            self.room.gate_approve(self.codex, p["id"])

    def test_merge_queue_serialises_one_at_a_time(self):
        ids = []
        for n in (3, 4):
            p = self.room.gate_create_proposal(
                self.codex, "merge", "Demo", "kevo/feature", "main",
                f"mwalikokelvo/Demo#{n}", author="codex")
            self.room.gate_record_evidence(
                self.codex, p["id"], checks_state="green",
                review_state="approved", reviewer="kevo",
                evidence_url=f"https://github.com/mwalikokelvo/Demo/pull/{n}")
            self.room.gate_approve(self.kelvin, p["id"])
            ids.append(p["id"])
        first = self.room.gate_claim_next(self.codex)
        self.assertEqual(first["claimed"], ids[0])
        self.assertFalse(first["force_push"])
        self.assertFalse(first["direct_main_write"])
        second = self.room.gate_claim_next(self.codex)
        self.assertIsNone(second["claimed"])  # serialised
        self.room.gate_finish(self.codex, ids[0], True, "merged PR #3")
        third = self.room.gate_claim_next(self.codex)
        self.assertEqual(third["claimed"], ids[1])
        queue = self.room.gate_queue(self.kelvin)
        self.assertTrue(queue["one_merge_at_a_time"])
        self.assertFalse(queue["force_push"])

    def test_local_executor_cherry_pick_rebase_stash_conflict(self):
        # Cherry-pick onto a NEW branch; original branches untouched.
        manifest = {"claimed": "abc12345", "kind": "cherry_pick",
                    "branch": "main", "target_branch": "main",
                    "payload": {"commits": [self.feature_sha]}}
        # branch=main is refused by executor; use feature as source branch
        manifest["branch"] = "kevo/feature"
        out = execute_local(manifest, self.repo, push=False)
        self.assertTrue(out["ok"])
        self.assertTrue((self.repo / "b.txt").exists())
        self.assertIn("kevo/gate-cherry-pick-abc12345",
                      git(self.repo, "branch", "--list"))
        git(self.repo, "checkout", "main")
        # Rebase feature onto main as a new branch.
        manifest = {"claimed": "def67890", "kind": "rebase",
                    "branch": "kevo/feature", "target_branch": "main",
                    "payload": {}}
        out = execute_local(manifest, self.repo, push=False)
        self.assertTrue(out["ok"])
        subjects = git(self.repo, "log", "--oneline",
                       out["new_branch"]).splitlines()
        self.assertTrue(any("feature" in s for s in subjects))
        self.assertTrue(any("main work" in s for s in subjects))
        git(self.repo, "checkout", "kevo/feature")
        # Partial stash only the named file.
        (self.repo / "a.txt").write_text("changed\n")
        (self.repo / "b.txt").write_text("changed bee\n")
        manifest = {"claimed": "stash123", "kind": "partial_stash",
                    "branch": "kevo/feature", "target_branch": "main",
                    "payload": {"files": ["a.txt"], "message": "partial"}}
        out = execute_local(manifest, self.repo, push=False)
        self.assertTrue(out["ok"])
        self.assertEqual((self.repo / "a.txt").read_text(), "one\n")
        self.assertEqual((self.repo / "b.txt").read_text(), "changed bee\n")
        git(self.repo, "checkout", "--", "b.txt")
        # Conflict patch applies uncommitted only.
        patch = ("diff --git a/a.txt b/a.txt\n"
                 "--- a/a.txt\n+++ b/a.txt\n"
                 "@@ -1 +1 @@\n-one\n+resolved\n")
        manifest = {"claimed": "conf1234", "kind": "conflict_resolve",
                    "branch": "kevo/feature", "target_branch": "main",
                    "payload": {"patch": patch}}
        out = execute_local(manifest, self.repo, push=False)
        self.assertIn("UNCOMMITTED", out["result"])
        self.assertEqual((self.repo / "a.txt").read_text(), "resolved\n")
        self.assertIn("a.txt", git(self.repo, "status", "--porcelain"))

    def test_assists_are_proposals_never_applied(self):
        assist = self.room.assist_create(
            self.kelvin, "commit_message", "diff: adds b.txt", "Demo")
        with self.assertRaises(ValueError):
            self.room.assist_decide(self.kelvin, assist["id"])
        answered = self.room.assist_answer(
            self.codex, assist["id"], "feat: add bee file")
        self.assertIn("Nothing was applied", answered["note"])
        decided = self.room.assist_decide(self.kelvin, assist["id"], True)
        self.assertFalse(decided["applied"])
        self.assertIn("never blind-applies", decided["next_step"])
        d = self.room.dashboard(self.kelvin)
        self.assertIn("gate", d)
        self.assertIn("assists", d)
        exported = self.room.export(self.kelvin)
        self.assertIn("git_proposals", exported)
        self.assertIn("assist_requests", exported)


if __name__ == "__main__":
    unittest.main()
