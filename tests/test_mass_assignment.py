"""Mass-assignment probes against the real dispatch surface.

Queue card queue/anfroom-mass-assignment-probe.md: every create/update
endpoint allowlists fields, sets role/owner server-side, and passes
privileged-field probes (isAdmin/role/plan/user_id dropped) in CI.
CI runs unittest discover, so this file is the CI wiring.

Hostile shape: each probe adds one privileged field to a legitimate
payload and asserts the saved record never carries the client's value.
"""
import unittest
from pathlib import Path

from anfroom.core import Room
from anfroom.mass_assignment import (PRIVILEGED_FIELDS, audit,
                                     filter_fields, probe_cases,
                                     strip_privileged)
from anfroom.server import dispatch, ensure_bootstrap_code


class GuardUnit(unittest.TestCase):
    def test_filter_fields_allowlist(self):
        kept, dropped = filter_fields(
            {"name": "n", "isAdmin": True, "role": "admin"}, ("name",))
        self.assertEqual(kept, {"name": "n"})
        self.assertEqual(dropped, ["isAdmin", "role"])

    def test_audit_passes_safe_and_fails_vulnerable(self):
        base = {"name": "n"}
        safe = audit(lambda b: filter_fields(b, ("name",))[0], base,
                     ("name",))
        self.assertEqual(safe["verdict"], "PASS")
        self.assertEqual(safe["leaked"], [])
        vuln = audit(lambda b: dict(b), base, ("name",))
        self.assertEqual(vuln["verdict"], "FAIL")
        self.assertIn("isAdmin", vuln["leaked"])

    def test_strip_privileged_and_exceptions(self):
        clean, dropped = strip_privileged(
            "create_room", {"name": "r", "owner_id": "x", "id": "y"})
        self.assertEqual(clean, {"name": "r"})
        self.assertEqual(dropped, ["id", "owner_id"])
        # role is a validated parameter on these methods, kept by name.
        for method in ("register_agent", "mission_event",
                       "session_append"):
            clean, dropped = strip_privileged(
                method, {"role": "agent", "isAdmin": True})
            self.assertEqual(clean, {"role": "agent"}, method)
            self.assertEqual(dropped, ["isAdmin"], method)
        # Nested content is not a record field and passes through.
        clean, dropped = strip_privileged(
            "listing_draft", {"spec": {"role": "in the story"}})
        self.assertEqual(clean["spec"]["role"], "in the story")
        self.assertEqual(dropped, [])

    def test_no_handler_splats_the_whole_body(self):
        # Correction-to-check: a future **args handler would reopen
        # mass assignment even with the boundary guard's exceptions.
        src = (Path(__file__).parent.parent
               / "anfroom" / "server.py").read_text(encoding="utf-8")
        self.assertNotIn("**args", src)


class DispatchProbes(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        code = ensure_bootstrap_code(self.room)
        self.owner = dispatch(self.room, None, "register_agent",
                              {"name": "owner", "bootstrap_code": code,
                               "role": "agent", "isAdmin": False})
        self.token = self.owner["token"]

    def test_bootstrap_role_is_server_set(self):
        # Client asked for role=agent + isAdmin; server made the owner.
        self.assertEqual(self.owner["role"], "owner")
        row = self.room.db.execute(
            "SELECT role FROM agents WHERE id=?",
            (self.owner["agent_id"],)).fetchone()
        self.assertEqual(row[0], "owner")

    def test_invite_cannot_mint_owner_or_admin(self):
        with self.assertRaises(PermissionError):
            dispatch(self.room, self.token, "register_agent",
                     {"name": "mallory", "role": "owner"})
        for payload in probe_cases({"name": "probe"}, ("role",)):
            payload = dict(payload)
            field = [k for k in payload if k != "name"][0]
            payload["name"] = f"probe-{field}"
            got = dispatch(self.room, self.token, "register_agent",
                           payload)
            self.assertEqual(got["role"], "agent", field)
            row = dict(self.room.db.execute(
                "SELECT * FROM agents WHERE id=?",
                (got["agent_id"],)).fetchone())
            self.assertEqual(row["role"], "agent", field)
            self.assertNotIn("admin", str(row.get("capabilities")),
                             field)

    def test_create_room_probes_dropped(self):
        for payload in probe_cases({"name": "room"}):
            field = [k for k in payload if k != "name"][0]
            payload["name"] = f"room-{field}"
            got = dispatch(self.room, self.token, "create_room",
                           payload)
            self.assertNotEqual(got["room_id"], "admin", field)
            row = dict(self.room.db.execute(
                "SELECT * FROM rooms WHERE id=?",
                (got["room_id"],)).fetchone())
            self.assertEqual(row["created_by"],
                             self.owner["agent_id"], field)
            for f in PRIVILEGED_FIELDS:
                if f in row:
                    self.assertNotEqual(row[f], "admin", (field, f))

    def test_create_task_and_post_probes_dropped(self):
        room = dispatch(self.room, self.token, "create_room",
                        {"name": "work"})
        rid = room["room_id"]
        for payload in probe_cases({"room": rid, "title": "t"}):
            field = [k for k in payload
                     if k not in ("room", "title")][0]
            payload["title"] = f"task-{field}"
            got = dispatch(self.room, self.token, "create_task",
                           payload)
            task_id = got.get("task_id") or got.get("id")
            row = dict(self.room.db.execute(
                "SELECT * FROM tasks WHERE id=?",
                (task_id,)).fetchone())
            self.assertNotEqual(task_id, "admin", field)
            self.assertNotIn("admin", list(row.values()), field)
            self.assertNotEqual(row.get("owner_id"), "admin", field)
        for payload in probe_cases({"room": rid, "body": "hi"}):
            field = [k for k in payload
                     if k not in ("room", "body")][0]
            payload["body"] = f"msg-{field}"
            got = dispatch(self.room, self.token, "post", payload)
            msg_id = got.get("message_id") or got.get("id")
            row = dict(self.room.db.execute(
                "SELECT * FROM messages WHERE id=?",
                (msg_id,)).fetchone())
            self.assertEqual(row["agent_id"],
                             self.owner["agent_id"], field)

    def test_whole_args_handler_probes_dropped(self):
        # control_session_create receives the whole args dict; the
        # boundary guard is what keeps privileged fields out.
        for payload in probe_cases({"title": "session"}):
            field = [k for k in payload if k != "title"][0]
            payload["title"] = f"session-{field}"
            got = dispatch(self.room, self.token,
                           "control_session_create", payload)
            sid = got.get("session_id") or got.get("id")
            self.assertNotEqual(sid, "admin", field)
            blob = str(got)
            self.assertNotIn("'owner_id': 'admin'", blob, field)


if __name__ == "__main__":
    unittest.main()
