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
        restored = ApprovalInbox.import_(data, now=NOW + 2)
        # Import never trusts an approval: downgraded to pending, fresh
        # human approval required before it can dispatch.
        got = restored.get(item["id"])
        self.assertEqual((got["status"], got["approval"]), ("pending", None))
        with self.assertRaises(ApprovalError):
            restored.dispatch(item["id"], adapter=self.adapter, now=NOW + 3)
        restored.approve(item["id"], signal_kind="thumbs_up", signal="👍",
                         now=NOW + 4)
        restored.dispatch(item["id"], adapter=self.adapter, now=NOW + 5)
        self.assertEqual(len(self.adapter.calls), 1)
        data["items"][0]["exact_text"] = "tampered"
        with self.assertRaises(ApprovalError):
            ApprovalInbox.import_(data)

    def test_voice_counterexamples_never_approve(self):
        cases = {
            "don\u2019t send it": "dismiss",   # curly apostrophe
            "dont send it": "dismiss",          # dropped apostrophe
            "do n't send it": "dismiss",
            "yeah, no, let's skip it": "dismiss",
            "yes? no": "dismiss",
            "never send that": "dismiss",
            "skip it": "dismiss",
            "she said yes but I haven't decided": "unknown",
            "remember to send the invoice tomorrow": "unknown",
            "yes, but not yet": "unknown",
            "send it?": "unknown",
            "no problem, send it": "approve",
            "yeah, go ahead and send": "approve",
            "please send it now": "approve",
            "yes": "approve",
        }
        for transcript, verdict in cases.items():
            with self.subTest(transcript=transcript):
                self.assertEqual(
                    parse_signal("voice_transcript", transcript), verdict)
        self.assertEqual(parse_signal("short_reply", "don\u2019t send"),
                         "dismiss")
        self.assertEqual(parse_signal("short_reply", "dont send it"),
                         "dismiss")

    def test_voice_nt_refusal_deferral_reported_speech_never_approve(self):
        cases = {
            # Any n't contraction vetoes before the strong phrase.
            "you shouldn't send it": "dismiss",
            "we can't send it": "dismiss",
            "cannot send it": "dismiss",
            "can not send it": "dismiss",
            "I won't send it": "dismiss",
            "I didn't say send it": "dismiss",
            "I couldn\u2019t send it": "dismiss",  # curly apostrophe
            "you should n't send it": "dismiss",  # spaced n't
            "she said we shouldn't send it": "dismiss",
            # Dropped-apostrophe forms veto the same way.
            "shouldnt send it": "dismiss",
            "cant send it": "dismiss",
            "wont send it": "dismiss",
            "I didnt say send it": "dismiss",
            "couldnt send it": "dismiss",
            "wouldnt send it": "dismiss",
            "it isnt ready, send it": "dismiss",
            "hasnt been checked, send it": "dismiss",
            "aint ready, send it": "dismiss",
            # Refuse/decline dismiss; hold off/pause/delay defer.
            "I refuse, send it": "dismiss",
            "refuse to send it": "dismiss",
            "decline and send it": "dismiss",
            "hold off, send it": "unknown",
            "hold off on that, send it later": "unknown",
            "pause, send it": "unknown",
            "delay it, then send it": "unknown",
            # Reported speech is not the user's instruction.
            "she wants me to send it": "unknown",
            "they want me to send it": "unknown",
            "he wrote send it": "unknown",
            "she texted send it": "unknown",
            "she is asking me to send it": "unknown",
            # "haven't decided" stays a hedge, not a dismissal.
            "I haven't decided, send it": "unknown",
            "she said yes but I haven't decided": "unknown",
            # Legitimate first-person approvals still approve.
            "I want you to send it": "approve",
            "please send it now": "approve",
            "no problem, send it": "approve",
        }
        for transcript, verdict in cases.items():
            with self.subTest(transcript=transcript):
                self.assertEqual(
                    parse_signal("voice_transcript", transcript), verdict)
        self.assertEqual(parse_signal("short_reply", "shouldn't send it"),
                         "dismiss")
        self.assertEqual(parse_signal("short_reply", "cant send it"),
                         "dismiss")
        self.assertEqual(parse_signal("short_reply", "cannot send"),
                         "dismiss")

    def test_reported_speech_gerunds_and_holdoff_never_approve(self):
        cases = {
            # Residual: contracted/auxiliary subjects and "keeps" --
            # the gerund itself hedges, no subject pattern needed.
            "she's asking me to send it": "unknown",
            "he's telling me to send it": "unknown",
            "they're saying send it": "unknown",
            "they were asking me to send it": "unknown",
            "he keeps saying send it": "unknown",
            "she is texting me send it": "unknown",
            "holdoff send it": "unknown",
            "hold-off send it": "unknown",
            # Same class, other reporting verbs/forms.
            "she's texting me, send it": "unknown",
            "he's emailing me send it": "unknown",
            "they're messaging me send it": "unknown",
            "she keeps telling me send it": "unknown",
            "they keep asking, send it": "unknown",
            "she asks me to send it": "unknown",
            "he tells me send it": "unknown",
            "she texts send it": "unknown",
            "they say send it": "unknown",
            "they tell me to send it": "unknown",
            "he is writing send it": "unknown",
            "she's calling me send it": "unknown",
            # Explicit dismissal still wins over the hedge.
            "she's asking but don't send it": "dismiss",
            # First-person legit approvals carry no reporting verb.
            "I want you to send it": "approve",
            "please send it now": "approve",
            "no problem, send it": "approve",
            "yeah, go ahead and send": "approve",
            "yes, send it": "approve",
            "I approve, send it": "approve",
        }
        for transcript, verdict in cases.items():
            with self.subTest(transcript=transcript):
                self.assertEqual(
                    parse_signal("voice_transcript", transcript), verdict)

    def test_voice_strong_phrase_only_leading_or_first_person(self):
        cases = {
            # Leading / first-person framing approves.
            "send it": "approve",
            "go ahead": "approve",
            "go ahead and send it": "approve",
            "I want you to send it": "approve",
            "I need you to send it": "approve",
            "I would like you to send it": "approve",
            "I'd like you to send it": "approve",
            "I'm asking you to send it": "approve",
            "I'm requesting you to send it": "approve",
            "I insist you send it": "approve",
            "please send it": "approve",
            "yes send it": "approve",
            "yes, please send it": "approve",
            "no problem send it": "approve",
            "no problem at all, send it": "approve",
            "no worries, send it": "approve",
            "I approve": "approve",
            "I'm approving, send it": "approve",
            "send it please": "approve",
            "looks good, send it": "approve",
            "sure, send it": "approve",
            # Reported / third-person framing never approves, in any
            # verb form: base, past, present, gerund, contracted or
            # auxiliary subject, and synonyms (urging / begging /
            # requesting / insisting / messaging / needs / would like).
            "she is urging me to send it": "unknown",
            "he urges me send it": "unknown",
            "she urged me, send it": "unknown",
            "urge me to send it, she said": "unknown",
            "she begged me send it": "unknown",
            "he's begging me to send it": "unknown",
            "they beg me to send it": "unknown",
            "she requests send it": "unknown",
            "they are requesting me to send it": "unknown",
            "he requested, send it": "unknown",
            "he insists send it": "unknown",
            "she insists that I send it": "unknown",
            "they insisted, send it": "unknown",
            "she needs me to send it": "unknown",
            "he needed me to send it": "unknown",
            "they need me to send it": "unknown",
            "she would like me to send it": "unknown",
            "they would like us to send it": "unknown",
            "she'd like me to send it": "unknown",
            "she messages me send it": "unknown",
            "he messaged send it": "unknown",
            "she will message me, send it": "unknown",
            "they are messaging me send it": "unknown",
            # Structural: no reporting verb at all still cannot match
            # an anchored leading/first-person pattern.
            "my boss, send it": "unknown",
            "from Sarah, send it": "unknown",
            "after lunch, send it": "unknown",
            "I read the draft, send it": "unknown",
            "the note says send it": "unknown",
            "send the invoice": "unknown",
            "please send the invoice": "unknown",
            "fine": "unknown",
        }
        for transcript, verdict in cases.items():
            with self.subTest(transcript=transcript):
                self.assertEqual(
                    parse_signal("voice_transcript", transcript), verdict)

    def test_idempotency_key_includes_action_hash(self):
        # Same text, different recipient: different action, so the key
        # must differ and carry the action hash -- B can never dedupe
        # onto A's receipt.
        item_a = draft(self.inbox, recipient="A. Example")
        item_b = draft(self.inbox, recipient="B. Example")
        self.assertEqual(item_a["text_sha256"], item_b["text_sha256"])
        for item in (item_a, item_b):
            self.inbox.approve(item["id"], signal_kind="thumbs_up",
                               signal="👍", now=NOW + 1)
            self.inbox.dispatch(item["id"], adapter=self.adapter,
                                now=NOW + 2)
        keys = [c["idempotency_key"] for c in self.adapter.calls]
        self.assertNotEqual(keys[0], keys[1])
        self.assertIn(item_a["action_sha256"], keys[0])
        self.assertIn(item_b["action_sha256"], keys[1])
        self.assertEqual([c["recipient"] for c in self.adapter.calls],
                         ["A. Example", "B. Example"])

    def test_thumbs_up_payload_strict(self):
        self.assertEqual(parse_signal("thumbs_up", True), "approve")
        self.assertEqual(parse_signal("thumbs_up", "👍"), "approve")
        for payload in (1, 0, "true", "yes", None):
            with self.subTest(payload=payload):
                self.assertEqual(parse_signal("thumbs_up", payload),
                                 "unknown")

    def test_import_cannot_forge_approval_or_watcher_or_digest(self):
        item = draft(self.inbox)
        sha = item["text_sha256"]
        for status in ("approved", "send_failed"):
            data = self.inbox.export()
            data["items"][0].update(
                status=status, approval={"text_sha256": sha})
            restored = ApprovalInbox.import_(data, now=NOW + 1)
            got = restored.get(item["id"])
            self.assertEqual((got["status"], got["approval"]),
                             ("pending", None))
            with self.assertRaises(ApprovalError):
                restored.dispatch(item["id"], adapter=self.adapter,
                                  now=NOW + 2)
        self.assertEqual(self.adapter.calls, [])
        # Recipient swapped under an old action hash: refused outright.
        data = self.inbox.export()
        data["items"][0]["recipient"] = "Someone Else"
        with self.assertRaises(ApprovalError):
            ApprovalInbox.import_(data)
        # Watcher bypassing the delivery-target / cadence rules: refused.
        watcher = self.inbox.define_watcher(
            name="w", cadence_minutes=60, source="email",
            instruction="draft follow-ups", now=NOW)
        for field, value in (("deliver_to", "send_directly"),
                             ("cadence_minutes", 1),
                             ("cadence_minutes", "60"),
                             ("enabled", "false")):
            data = self.inbox.export()
            data["watchers"][0][field] = value
            with self.subTest(field=field, value=value):
                with self.assertRaises(ApprovalError):
                    ApprovalInbox.import_(data)
        # Digest arriving pre-delivered/acknowledged: downgraded.
        digest = self.inbox.build_digest(
            date_label="2026-12-25", deliver_at=NOW + 3600,
            sections=[{"heading": "Overnight", "lines": ["x"]}], now=NOW)
        data = self.inbox.export()
        data["digests"][0].update(status="acknowledged",
                                  receipt={"receipt_id": "forged"},
                                  acknowledged_at=NOW)
        restored = ApprovalInbox.import_(data, now=NOW + 1)
        got = restored._digests[digest["id"]]
        self.assertEqual((got["status"], got["receipt"]), ("queued", None))
        self.assertNotIn("acknowledged_at", got)
        # Malformed / duplicate records: ApprovalError, not KeyError.
        for bad in ({"items": [{"id": "x"}]},
                    {"items": "nope"},
                    {"watchers": [{"id": "w"}]},
                    "not-a-dict"):
            with self.subTest(bad=repr(bad)[:40]):
                with self.assertRaises(ApprovalError):
                    ApprovalInbox.import_(bad)
        data = self.inbox.export()
        data["items"].append(dict(data["items"][0]))
        with self.assertRaises(ApprovalError):
            ApprovalInbox.import_(data)

    def test_approval_binds_recipient_channel_and_version(self):
        item = draft(self.inbox)
        other = draft(self.inbox, recipient="B. Example")
        self.assertEqual(item["text_sha256"], other["text_sha256"])
        self.assertNotEqual(item["action_sha256"], other["action_sha256"])
        with self.assertRaises(ApprovalError):
            self.inbox.approve(item["id"], signal_kind="thumbs_up",
                               signal="👍",
                               expected_action_sha256=other["action_sha256"],
                               now=NOW + 1)
        approved = self.inbox.approve(
            item["id"], signal_kind="thumbs_up", signal="👍",
            expected_action_sha256=item["action_sha256"], now=NOW + 2)
        self.assertEqual(approved["approval"]["recipient"], "A. Example")
        # Recipient swapped after approval: dispatch refuses.
        self.inbox._items[item["id"]]["recipient"] = "Someone Else"
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 3)
        self.inbox._items[item["id"]]["recipient"] = "A. Example"
        # Version drift after approval: dispatch refuses.
        self.inbox._items[item["id"]]["version"] += 1
        with self.assertRaises(ApprovalError):
            self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 4)
        self.assertEqual(self.adapter.calls, [])

    def test_digest_sections_bounded_and_approved_expiry(self):
        with self.assertRaises(ApprovalError):
            self.inbox.build_digest(
                date_label="d", deliver_at=NOW + 60,
                sections=[{"heading": f"s{i}", "lines": []}
                          for i in range(21)], now=NOW)
        with self.assertRaises(ApprovalError):
            self.inbox.build_digest(
                date_label="d", deliver_at=NOW + 60,
                sections=[{"heading": "s", "lines": ["x" * 1001]}], now=NOW)
        with self.assertRaises(ApprovalError):
            self.inbox.build_digest(
                date_label="d", deliver_at=NOW + 60,
                sections=[{"heading": "s", "lines": ["x"] * 101}], now=NOW)
        item = draft(self.inbox, expires_at=NOW + 60)
        self.inbox.approve(item["id"], signal_kind="thumbs_up", signal="👍",
                           now=NOW + 10)
        self.assertEqual(self.inbox.expire_due(now=NOW + 61), [item["id"]])
        self.assertEqual(self.inbox.get(item["id"])["status"], "expired")

    def test_sent_import_stays_terminal(self):
        item = draft(self.inbox)
        self.inbox.approve(item["id"], signal_kind="thumbs_up", signal="👍",
                           now=NOW + 1)
        self.inbox.dispatch(item["id"], adapter=self.adapter, now=NOW + 2)
        restored = ApprovalInbox.import_(self.inbox.export(), now=NOW + 3)
        self.assertEqual(restored.get(item["id"])["status"], "sent")
        with self.assertRaises(ApprovalError):
            restored.dispatch(item["id"], adapter=self.adapter, now=NOW + 4)
        self.assertEqual(len(self.adapter.calls), 1)


if __name__ == "__main__":
    unittest.main()
