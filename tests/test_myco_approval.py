"""Approval inbox / watchers / morning digest: exact-text binding,
human-only approval signals, expiry, never auto-send, adapter receipts.
Synthetic adapter only; no channel is read or sent to."""
import hashlib
import unittest

from kevoroom.myco_approval import (ApprovalError, ApprovalInbox,
                                    SyntheticAdapter, parse_signal)

NOW = 1_800_000_000
TEXT = "Hi, following up on Tuesday — does Thursday still work?"


def draft(inbox, **kw):
    kw.setdefault("recipient", "A. Example")
    kw.setdefault("channel", "email")
    kw.setdefault("exact_text", TEXT)
    kw.setdefault("expires_at", NOW + 3600)
    kw.setdefault("now", NOW)
    return inbox.create_draft(**kw)


class ApprovalInboxTests(unittest.TestCase):
    def setUp(self):
        self.inbox = ApprovalInbox()
        self.adapter = SyntheticAdapter()

    def test_exact_text_bound_by_hash_and_verbatim(self):
        item = draft(self.inbox, exact_text="  spaced text  ")
        self.assertEqual(item["exact_text"], "  spaced text  ")
        self.assertEqual(item["text_sha256"],
                         hashlib.sha256(b"  spaced text  ").hexdigest())
        self.assertEqual(item["status"], "pending")

    def test_auto_send_option_refused_not_ignored(self):
        with self.assertRaises(ApprovalError):
            draft(self.inbox, auto_send=True)

    def test_approve_by_each_signal_kind_then_dispatch_receipt(self):
        for kind, signal in [("thumbs_up", "👍"), ("short_reply", "Send it"),
                             ("voice_transcript", "yeah, go ahead and send")]:
            inbox, adapter = ApprovalInbox(), SyntheticAdapter()
            item = draft(inbox)
            approved = inbox.approve(item["id"], signal_kind=kind,
                                     signal=signal, now=NOW + 1)
            self.assertEqual(approved["status"], "approved")
            self.assertEqual(adapter.calls, [])  # approval alone sends nothing
            sent = inbox.dispatch(item["id"], adapter=adapter, now=NOW + 2)
            self.assertEqual(sent["status"], "sent")
            self.assertTrue(sent["receipt"]["receipt_id"].startswith("syn-"))
            self.assertEqual(sent["receipt"]["text_sha256"], item["text_sha256"])
            self.assertEqual(adapter.calls[0]["text"], TEXT)

    def test_negated_or_unknown_signal_never_approves(self):
        self.assertEqual(parse_signal("voice_transcript", "don't send it yet"),
                         "dismiss")
        self.assertEqual(parse_signal("short_reply", "maybe later"), "unknown")
        self.assertEqual(
            parse_signal("voice_transcript", "yes, but not yet"), "unknown")
        item = draft(self.inbox)
        with self.assertRaises(ApprovalError):
            self.inbox.approve(item["id"], signal_kind="short_reply",
                               signal="maybe later", now=NOW + 1)
        self.assertEqual(self.inbox.get(item["id"])["status"], "pending")

    def test_dismiss_signal_and_human_only(self):
        item = draft(self.inbox)
        with self.assertRaises(ApprovalError):
            self.inbox.approve(item["id"], signal_kind="thumbs_up",
                               signal="👍", actor="agent", now=NOW + 1)
        gone = self.inbox.approve(item["id"], signal_kind="short_reply",
                                  signal="don't send", now=NOW + 2)
        self.assertEqual(gone["status"], "dismissed")
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 3)
        self.assertEqual(self.adapter.calls, [])

    def test_stale_expected_hash_refused(self):
        item = draft(self.inbox)
        with self.assertRaises(ApprovalError):
            self.inbox.approve(item["id"], signal_kind="thumbs_up",
                               signal="👍", expected_sha256="0" * 64, now=NOW + 1)
        self.assertEqual(self.inbox.get(item["id"])["status"], "pending")

    def test_edit_clears_approval_and_needs_fresh_approval(self):
        item = draft(self.inbox)
        self.inbox.approve(item["id"], signal_kind="thumbs_up", signal="👍",
                           now=NOW + 1)
        edited = self.inbox.edit(item["id"], exact_text="Edited follow-up.",
                                 now=NOW + 2)
        self.assertEqual((edited["version"], edited["status"],
                          edited["approval"]), (2, "pending", None))
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 3)
        self.inbox.approve(item["id"], signal_kind="short_reply", signal="yes",
                           now=NOW + 4)
        sent = self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 5)
        self.assertEqual(self.adapter.calls[0]["text"], "Edited follow-up.")
        self.assertEqual(sent["receipt"]["version"], 2)

    def test_expiry_blocks_approve_and_dispatch_sends_nothing(self):
        item = draft(self.inbox, expires_at=NOW + 60)
        with self.assertRaises(ApprovalError):
            self.inbox.approve(item["id"], signal_kind="thumbs_up",
                               signal="👍", now=NOW + 61)
        self.assertEqual(self.inbox.get(item["id"])["status"], "expired")
        item2 = draft(self.inbox, expires_at=NOW + 60)
        self.inbox.approve(item2["id"], signal_kind="thumbs_up", signal="👍",
                           now=NOW + 10)
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item2["id"], adapter=self.adapter, now=NOW + 61)
        self.assertEqual(self.adapter.calls, [])

    def test_unapproved_dispatch_and_double_dispatch_refused(self):
        item = draft(self.inbox)
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 1)
        self.inbox.approve(item["id"], signal_kind="thumbs_up", signal="👍",
                           now=NOW + 2)
        self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 3)
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 4)
        self.assertEqual(len(self.adapter.calls), 1)

    def test_adapter_failure_retry_same_idempotency_key(self):
        adapter = SyntheticAdapter(fail_times=1)
        item = draft(self.inbox)
        self.inbox.approve(item["id"], signal_kind="thumbs_up", signal="👍",
                           now=NOW + 1)
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item["id"], adapter=adapter, now=NOW + 2)
        self.assertEqual(self.inbox.get(item["id"])["status"], "send_failed")
        sent = self.inbox.dispatch(item["id"], adapter=adapter, now=NOW + 3)
        self.assertEqual(sent["status"], "sent")
        keys = [c["idempotency_key"] for c in adapter.calls]
        self.assertEqual(keys[0], keys[1])

    def test_attention_item_shape(self):
        item = draft(self.inbox)
        shape = self.inbox.attention_item(item["id"], now=NOW + 1)
        self.assertEqual((shape["kind"], shape["action"],
                          shape["waiting_on"], shape["actionable"]),
                         ("approval", "decide", "user", True))
        self.assertNotIn("exact_text", shape)

    def test_watcher_definitions_due_and_no_direct_send(self):
        watcher = self.inbox.define_watcher(
            name="inbox follow-ups", cadence_minutes=240, source="email",
            instruction="Draft follow-ups for threads waiting over a day",
            now=NOW)
        self.assertEqual([w["id"] for w in self.inbox.due_watchers(now=NOW)],
                         [watcher["id"]])
        self.inbox.mark_watcher_run(watcher["id"], now=NOW)
        self.assertEqual(self.inbox.due_watchers(now=NOW + 3600), [])
        self.assertEqual(len(self.inbox.due_watchers(now=NOW + 240 * 60)), 1)
        self.inbox.set_watcher_enabled(watcher["id"], False)
        self.assertEqual(self.inbox.due_watchers(now=NOW + 99999), [])
        with self.assertRaises(ApprovalError):
            self.inbox.define_watcher(name="bad", cadence_minutes=60,
                                      source="email", instruction="send it",
                                      deliver_to="send_directly", now=NOW)
        with self.assertRaises(ApprovalError):
            self.inbox.define_watcher(name="fast", cadence_minutes=1,
                                      source="email", instruction="x", now=NOW)

    def test_morning_digest_lifecycle(self):
        item = draft(self.inbox)
        digest = self.inbox.build_digest(
            date_label="2026-12-25", deliver_at=NOW + 3600,
            sections=[{"heading": "Overnight", "lines": ["Two threads moved."]}],
            now=NOW)
        self.assertEqual(digest["status"], "queued")
        self.assertEqual(digest["pending_approvals"][0]["id"], item["id"])
        self.assertNotIn("exact_text", digest["pending_approvals"][0])
        with self.assertRaises(ApprovalError):
            self.inbox.acknowledge_digest(digest["id"], now=NOW + 1)
        delivered = self.inbox.deliver_digest(digest["id"],
                                              receipt_id="digest-1", now=NOW + 2)
        self.assertEqual(delivered["receipt"]["receipt_id"], "digest-1")
        acked = self.inbox.acknowledge_digest(digest["id"], now=NOW + 3)
        self.assertEqual(acked["status"], "acknowledged")
        self.assertEqual(self.adapter.calls, [])  # digest sends no follow-up

    def test_export_import_round_trip_and_tamper_refused(self):
        item = draft(self.inbox)
        self.inbox.approve(item["id"], signal_kind="thumbs_up", signal="👍",
                           now=NOW + 1)
        data = self.inbox.export()
        restored = ApprovalInbox.import_(data)
        self.assertEqual(restored.get(item["id"])["status"], "approved")
        data["items"][0]["exact_text"] = "tampered"
        with self.assertRaises(ApprovalError):
            ApprovalInbox.import_(data)


if __name__ == "__main__":
    unittest.main()
