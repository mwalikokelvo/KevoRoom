import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from kevoroom.core import Room
from kevoroom.server import dispatch
from kevoroom.prompting import GATE_TEMPLATE as GATE


def git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True,
                   capture_output=True, text=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "Test",
                        "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "Test",
                        "GIT_COMMITTER_EMAIL": "t@example.com"})


class GitReadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "demo"
        self.repo.mkdir()
        git(self.repo, "init", "-b", "main")
        (self.repo / "a.txt").write_text("one\ntwo\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "first")
        git(self.repo, "checkout", "-b", "kevo/feature")
        (self.repo / "a.txt").write_text("one\ntwo\nthree\n")
        (self.repo / "b.txt").write_text("bee\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "feature work")
        git(self.repo, "checkout", "main")
        (self.repo / "c.txt").write_text("see\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "main work")
        git(self.repo, "branch", "kevo-never-merge")
        # WIP + stash + worktree
        (self.repo / "a.txt").write_text("one\ntwo\nwip\n")
        (self.repo / "untracked.txt").write_text("new\n")
        git(self.repo, "stash", "push", "--", "a.txt")
        (self.repo / "a.txt").write_text("one\ntwo\ndirty\n")
        self.wt = Path(self.tmp.name) / "wt"
        git(self.repo, "worktree", "add", str(self.wt), "kevo/feature")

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

    def test_overview_graph_lanes_wip_worktrees_stash(self):
        ov = dispatch(self.room, self.owner["token"], "git_overview",
                      {"name": "Demo"})
        self.assertTrue(ov["read_only"])
        self.assertEqual(ov["branch"], "main")
        subjects = [c["subject"] for c in ov["commits"]]
        self.assertIn("feature work", subjects)
        self.assertIn("main work", subjects)
        self.assertTrue(all("lane" in c for c in ov["commits"]))
        branches = {b["name"]: b for b in ov["branches"]}
        self.assertTrue(branches["main"]["locked"])
        self.assertTrue(branches["kevo-never-merge"]["never_merge"])
        self.assertIn("a.txt", ov["wip"]["unstaged"])
        self.assertIn("untracked.txt", ov["wip"]["untracked"])
        self.assertTrue(any(w.get("branch") == "kevo/feature"
                            for w in ov["worktrees"]))
        self.assertEqual(len(ov["stashes"]), 1)
        # Read-only proof: HEAD and status unchanged after reads.
        head_before = ov["head"]
        self.room.git_overview(self.kelvin, "Demo")
        self.assertEqual(self.room.git_overview(self.kelvin, "Demo")["head"],
                         head_before)

    def test_commit_diff_history_blame_and_validation(self):
        ov = self.room.git_overview(self.kelvin, "Demo")
        feature = [c for c in ov["commits"]
                   if c["subject"] == "feature work"][0]
        detail = self.room.git_commit(self.kelvin, "Demo", feature["sha"])
        self.assertEqual(detail["subject"], "feature work")
        self.assertIn("three", detail["diff"])
        diff = self.room.git_diff_between(
            self.kelvin, "Demo", "main", "kevo/feature")
        self.assertIn("b.txt", diff["stat"] + diff["diff"])
        hist = self.room.git_file_history(self.kelvin, "Demo", "a.txt")
        self.assertGreaterEqual(len(hist["history"]), 2)
        blame = self.room.git_blame(self.kelvin, "Demo", "a.txt")
        self.assertEqual(blame["lines"][0]["text"], "one")
        for bad in ("../etc/passwd", "/etc/passwd", "-rf", "a/../../b"):
            with self.assertRaises(ValueError):
                self.room.git_blame(self.kelvin, "Demo", bad)
        for bad_ref in ("--upload-pack=touch", "main..evil", "a@{1}", "-x"):
            with self.assertRaises(ValueError):
                self.room.git_commit(self.kelvin, "Demo", bad_ref)
        with self.assertRaises(PermissionError):
            self.room.git_register_repo(self.codex, "X", str(self.repo))
        with self.assertRaises(PermissionError):
            self.room.git_overview(self.codex, "Demo")

    def test_board_pin_snooze_seats_integrations_issue_lane(self):
        task = self.room.create_task(self.codex, "ops", "Board task",
                                     "Demo", gate=GATE)["task_id"]
        conv = self.room.create_conversation(
            self.codex, "ops", "Board thread", task_id=task)
        # Issue ingestion -> lane + queued task, UNVERIFIED labelled.
        self.room.github_event(self.codex, "ops", "issues", {
            "action": "opened",
            "repository": {"full_name": "mwalikokelvo/Demo"},
            "issue": {"number": 7, "title": "Fix the lane",
                      "html_url": "https://github.com/mwalikokelvo/demo/issues/7",
                      "state": "open"}}, "delivery-issue-7")
        lanes = self.room.git_pr_issue_lanes(self.kelvin)
        self.assertEqual(lanes["issues"][0]["title"], "Fix the lane")
        self.assertTrue(lanes["issues"][0]["unverified"])
        board = self.room.board(self.kelvin)
        self.assertIn("needs_kelvin", board["groups"])
        all_items = [i for items in board["groups"].values() for i in items]
        self.assertTrue(any(i.get("conversation_id") == conv["id"]
                            for i in all_items))
        key = "conv:" + conv["id"]
        self.room.board_mark(self.kelvin, key, pinned=True)
        board = self.room.board(self.kelvin)
        item = [i for items in board["groups"].values() for i in items
                if i["key"] == key][0]
        self.assertTrue(item["pinned"])
        self.room.board_mark(self.kelvin, key, snooze_minutes=240)
        board = self.room.board(self.kelvin)
        self.assertFalse(any(i["key"] == key
                             for items in board["groups"].values()
                             for i in items))
        board = self.room.board(self.kelvin, include_snoozed=True)
        self.assertTrue(any(i["key"] == key
                            for items in board["groups"].values()
                            for i in items))
        seats = self.room.seats(self.kelvin)
        self.assertTrue(any(s["name"] == "codex" for s in seats["seats"]))
        self.assertTrue(seats["worktrees"])
        integ = self.room.integrations_status(self.kelvin)
        self.assertEqual(integ["integrations"][0]["name"], "GitHub sync")
        d = self.room.dashboard(self.kelvin)
        self.assertEqual(d["git_repos"][0]["name"], "Demo")
        self.assertIn("board", d)
        exported = self.room.export(self.kelvin)
        self.assertIn("git_repos", exported)
        self.assertIn("board_marks", exported)


if __name__ == "__main__":
    unittest.main()
