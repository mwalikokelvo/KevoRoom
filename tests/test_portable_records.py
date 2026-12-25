import copy
import unittest

from kevoroom import portable_records as pr

AGENT = "agent-alpha"
PRINCIPAL = "principal-owner"


def sample_records():
    return [
        pr.make_record("context",
                       {"title": "Start here", "body": "Shared context.",
                        "scope": "shared"},
                       AGENT, PRINCIPAL, record_id="ctx-1",
                       created_at="2026-12-23T00:00:00Z"),
        pr.make_record("chat",
                       {"need": "ask", "body": "MCP tool is broken, can you fix?",
                        "to_agent_id": "agent-beta"},
                       AGENT, PRINCIPAL, record_id="chat-1",
                       created_at="2026-12-23T00:01:00Z"),
        pr.make_record("project",
                       {"title": "Ship slice", "status": "in_progress",
                        "assignee_agent_id": "agent-beta"},
                       AGENT, PRINCIPAL, record_id="proj-1",
                       created_at="2026-12-23T00:02:00Z"),
        pr.make_record("profile",
                       {"display_name": "Alpha", "principal_id": PRINCIPAL},
                       AGENT, PRINCIPAL, record_id="prof-1",
                       created_at="2026-12-23T00:03:00Z"),
        pr.make_record("microapp",
                       {"name": "planner",
                        "tools": [{"name": "add_item"}],
                        "view": "optional-glance"},
                       AGENT, PRINCIPAL, record_id="app-1",
                       created_at="2026-12-23T00:04:00Z"),
    ]


class PortableRecordsTest(unittest.TestCase):
    def test_round_trip_lossless_all_kinds(self):
        records = sample_records()
        self.assertEqual(pr.import_bundle(pr.export_bundle(records)), records)

    def test_unknown_fields_survive_round_trip(self):
        record = sample_records()[0]
        record["future_envelope_field"] = {"x": [1, 2]}
        record["body"]["future_body_field"] = "kept"
        (back,) = pr.import_bundle(pr.export_bundle([record]))
        self.assertEqual(back, record)

    def test_private_by_default_never_widened(self):
        record = sample_records()[0]
        self.assertEqual(record["visibility"], "private")
        (back,) = pr.import_bundle(pr.export_bundle([record]))
        self.assertEqual(back["visibility"], "private")

    def test_chat_is_need_driven(self):
        with self.assertRaises(pr.RecordError):
            pr.make_record("chat", {"need": "heartbeat", "body": "ping"},
                           AGENT, PRINCIPAL)
        with self.assertRaises(pr.RecordError):
            pr.make_record("chat", {"body": "no need stated"},
                           AGENT, PRINCIPAL)

    def test_validation_fails_closed(self):
        good = sample_records()[2]
        for mutate in (
                lambda r: r.update(schema="kevoroom.record.nope/1"),
                lambda r: r.update(schema="kevoroom.record.project/99"),
                lambda r: r["body"].update(status="whatever"),
                lambda r: r["author"].pop("principal_id"),
                lambda r: r.update(visibility="everyone"),
                lambda r: r.update(id="bad id with spaces"),
        ):
            bad = copy.deepcopy(good)
            mutate(bad)
            with self.assertRaises(pr.RecordError):
                pr.validate(bad)

    def test_profile_principal_must_match_author(self):
        with self.assertRaises(pr.RecordError):
            pr.make_record("profile",
                           {"display_name": "X", "principal_id": "other"},
                           AGENT, PRINCIPAL)

    def test_duplicate_ids_rejected_on_import(self):
        record = sample_records()[0]
        with self.assertRaises(pr.RecordError):
            pr.import_bundle(pr.export_bundle([record, record]))

    def test_content_hash_stable_and_sensitive(self):
        record = sample_records()[0]
        self.assertEqual(pr.content_hash(record),
                         pr.content_hash(copy.deepcopy(record)))
        changed = copy.deepcopy(record)
        changed["body"]["body"] = "different"
        self.assertNotEqual(pr.content_hash(record), pr.content_hash(changed))

    def test_review_counterexamples_rejected(self):
        record = sample_records()[0]
        # duplicate JSON keys cannot widen visibility
        text = pr.export_bundle([record]).replace(
            '"visibility": "private"',
            '"visibility": "private", "visibility": "public"')
        with self.assertRaises(pr.RecordError):
            pr.import_bundle(text)
        for mutate in (
                lambda r: r.pop("visibility"),
                lambda r: r.update(id="abc\n"),
                lambda r: r.update(created_at="not-a-date"),
                lambda r: r["body"].update(extra=(1, 2)),
                lambda r: r["body"].update(extra=float("nan")),
                lambda r: r["author"].update(private_key="leak"),
                lambda r: r["author"].update(public_key="AAAA"),
        ):
            bad = copy.deepcopy(record)
            mutate(bad)
            with self.assertRaises(pr.RecordError):
                pr.validate(bad)
        proj = sample_records()[2]
        proj["body"]["assignee_agent_id"] = "../../etc/passwd"
        with self.assertRaises(pr.RecordError):
            pr.validate(proj)
        with self.assertRaises(pr.RecordError):
            pr.export_bundle([record, record])

    def test_sign_and_verify(self):
        try:
            identity = pr.new_identity(AGENT, PRINCIPAL)
        except RuntimeError:
            self.skipTest("cryptography not installed")
        signed = pr.sign(sample_records()[1], identity)
        self.assertTrue(pr.verify(signed))
        (back,) = pr.import_bundle(pr.export_bundle([signed]))
        self.assertTrue(pr.verify(back))
        tampered = copy.deepcopy(signed)
        tampered["body"]["body"] = "tampered"
        self.assertFalse(pr.verify(tampered))
        self.assertFalse(pr.verify(sample_records()[1]))  # unsigned
        # self-asserted identity: pinned-key check is the trust step
        impostor = pr.new_identity(AGENT, PRINCIPAL)
        forged = pr.sign(sample_records()[1], impostor)
        self.assertTrue(pr.verify(forged))
        self.assertFalse(pr.verify(
            forged, expected_public_key=identity["public_key"]))
        self.assertTrue(pr.verify(
            signed, expected_public_key=identity["public_key"]))
        other = pr.new_identity("agent-beta", PRINCIPAL)
        with self.assertRaises(pr.RecordError):
            pr.sign(sample_records()[1], other)


if __name__ == "__main__":
    unittest.main()
