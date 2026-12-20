import tempfile, threading, time, unittest
from pathlib import Path
from kevoroom.errands import (Store, link_card, refund_card, timed_card,
    approve, preapprove, revoke_preapproval, record_check, mark_sent,
    finish, due, run_due, clean_url)

class Errands(unittest.TestCase):
    def setUp(self): self.s = Store(tempfile.mktemp())
    def test_link_dedupe_and_watch(self):
        c, n = link_card(self.s, url="https://www.instagram.com/reel/ABC/?igsh=x&utm_source=y", why="house", watch="price")
        self.assertTrue(n); self.assertNotIn("igsh", c["url"])
        self.assertTrue(c["route"].startswith("public_fetch"))
        c2, n2 = link_card(self.s, url="https://www.instagram.com/reel/ABC")
        self.assertFalse(n2); self.assertEqual(c2["id"], c["id"])
        self.assertFalse(record_check(self.s, c, "$950k"))
        self.assertTrue(record_check(self.s, c, "$900k"))
    def test_refund_needs_facts_and_approval(self):
        with self.assertRaises(ValueError): refund_card(self.s, "X", "", "")
        r, _ = refund_card(self.s, "Example", "Two items were missing.", "receipt.jpg")
        with self.assertRaises(PermissionError): mark_sent(self.s, r, "x")
        approve(self.s, r); mark_sent(self.s, r, "id1")
        self.assertEqual(r["status"], "waiting_reply")
    def test_preapproval_acts_alone(self):
        preapprove(self.s, "refund"); preapprove(self.s, "timed")
        r, _ = refund_card(self.s, "Shop", "Item arrived broken.", "photo.jpg")
        self.assertEqual(r["status"], "approved")
        sent = []
        out = run_due(self.s, {"refund": lambda c: sent.append(c["draft"]) or "receipt-1"})
        self.assertEqual(out, [(r["id"], "sent")]); self.assertIn("broken", sent[0])
        revoke_preapproval(self.s, "refund")
        r2, _ = refund_card(self.s, "Other", "Wrong size sent.", "label.jpg")
        self.assertEqual(r2["status"], "awaiting_approval")
    def test_timed_verified_or_unknown_never_retried(self):
        with self.assertRaises(ValueError): timed_card(self.s, "x", "buy", 1, "y")
        preapprove(self.s, "timed")
        t, _ = timed_card(self.s, "charger", "stop", int(time.time())-1, "Not Charging")
        out = run_due(self.s, {"timed": lambda c: "Status: Not Charging"})
        self.assertEqual(out, [(t["id"], "done")])
        t2, _ = timed_card(self.s, "trial", "cancel", int(time.time())-1, "Cancelled")
        run_due(self.s, {"timed": lambda c: (_ for _ in ()).throw(TimeoutError("x"))})
        self.assertEqual(t2["status"], "unknown")
        self.assertNotIn(t2, due(self.s, 9999999999))
    def test_watch_runs_and_reports_change(self):
        c, _ = link_card(self.s, url="https://example.com/house", watch="price", interval_h=1)
        c["next_check"] = 1; self.s.save()
        self.assertEqual(run_due(self.s, {"link": lambda c: "$900k"}, now=10),
                         [(c["id"], "checked")])

    def test_revocation_stops_pending_explicit_still_runs(self):
        keep, _ = refund_card(self.s, "Keep", "Missing item.", "r.jpg")
        approve(self.s, keep)  # explicit per-card yes
        preapprove(self.s, "refund"); preapprove(self.s, "timed")
        r, _ = refund_card(self.s, "Shop", "Broken.", "p.jpg")
        t, _ = timed_card(self.s, "trial", "cancel", 1, "Cancelled")
        revoke_preapproval(self.s, "refund"); revoke_preapproval(self.s, "timed")
        calls = []
        out = dict(run_due(self.s, {
            "refund": lambda c: calls.append(c["id"]) or "receipt",
            "timed": lambda c: calls.append(c["id"]) or "Cancelled"}))
        self.assertEqual(calls, [keep["id"]])  # zero revoked calls
        self.assertEqual((out[r["id"]], out[t["id"]]), ("revoked", "revoked"))
    def test_verification_blank_negated_wrong_account_unknown(self):
        with self.assertRaises(ValueError): timed_card(self.s, "x", "stop", 1, "  ")
        preapprove(self.s, "timed")
        for svc, seen, hint in [("a", "", ""), ("b", "Plan is not cancelled", ""),
                                ("c", "other@example.com: Cancelled", "me@example.com")]:
            c, _ = timed_card(self.s, svc, "cancel", 1, "Cancelled", hint)
            self.assertFalse(finish(self.s, c, seen)); self.assertEqual(c["status"], "unknown")
        c, _ = timed_card(self.s, "d", "cancel", 1, "Cancelled", "me@example.com")
        self.assertTrue(finish(self.s, c, "me@example.com - Cancelled"))
        a, _ = timed_card(self.s, "same", "cancel", 1, "Cancelled", "a@x")
        b, new = timed_card(self.s, "same", "cancel", 1, "Cancelled", "b@x")
        self.assertTrue(new); self.assertNotEqual(a["id"], b["id"])
    def test_refund_cap_before_adapter_and_in_flight_never_resent(self):
        r, _ = refund_card(self.s, "Shop", "Broken.", "p.jpg"); approve(self.s, r)
        for i in range(3): mark_sent(self.s, r, f"id{i}")
        with self.assertRaises(PermissionError): approve(self.s, r)
        r["status"] = "approved"; r["next_check"] = 1; self.s.save()
        calls = []
        self.assertEqual(run_due(self.s, {"refund": lambda c: calls.append(1)}),
                         [(r["id"], "capped")]); self.assertEqual(calls, [])
        preapprove(self.s, "refund")
        r2, _ = refund_card(self.s, "Two", "Wrong item.", "l.jpg")
        def crash(c): calls.append(c["id"]); raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt): run_due(self.s, {"refund": crash})
        s2 = Store(self.s.p)  # process died mid-send; reload from disk
        self.assertEqual(s2.get(r2["id"])["status"], "in_flight")
        self.assertEqual(run_due(s2, {"refund": crash}), []); self.assertEqual(len(calls), 1)
    def test_plain_link_runs_once_and_url_keeps_real_params(self):
        self.assertEqual(clean_url("https://user:pw@example.com/item;version=2?preview=&q=room&utm_source=x"),
                         "https://example.com/item;version=2?preview=&q=room")
        self.assertNotEqual(clean_url("https://example.com/docs/"),
                            clean_url("https://example.com/docs"))
        c, _ = link_card(self.s, url="https://example.com/page")
        calls = []
        self.assertEqual(run_due(self.s, {"link": lambda c: calls.append(1) or "text"}),
                         [(c["id"], "checked")])
        self.assertEqual((c["status"], c["next_check"]), ("done", None))
        self.assertEqual(run_due(self.s, {"link": lambda c: calls.append(1)}), [])
        self.assertEqual(len(calls), 1)

    def test_preapproval_activates_waiting_and_proof_is_account_scoped(self):
        t, _ = timed_card(self.s, "trial", "cancel", 1, "Cancelled", "a@example.com")
        self.assertEqual(t["status"], "awaiting_preapproval")
        preapprove(self.s, "timed")
        self.assertEqual(t["status"], "approved")
        self.assertFalse(finish(self.s, t, "a@example.com: Active. b@example.com: Cancelled"))
        t2, _ = timed_card(self.s, "two", "cancel", 1, "Cancelled", "a@example.com")
        self.assertTrue(finish(self.s, t2, "b@example.com: Active. a@example.com: Cancelled"))
    def test_repeat_id_watch_upgrade_and_empty_link(self):
        c, _ = link_card(self.s, url="https://example.com/x")
        c2, new = link_card(self.s, url="https://example.com/x", watch="price", interval_h=2)
        self.assertFalse(new); self.assertEqual((c2["watch"], c2["interval_h"]), ("price", 2))
        self.assertEqual(run_due(self.s, {"link": lambda c: None}, now=9999999999),
                         [(c["id"], "check_failed")])
        p, _ = link_card(self.s, url="https://example.com/y")
        self.assertEqual(run_due(self.s, {"link": lambda c: ""}), [(p["id"], "unknown")])
        q, _ = link_card(self.s, url="https://example.com/z")
        run_due(self.s, {"link": lambda c: "text"})
        q2, new2 = link_card(self.s, url="https://example.com/z")
        self.assertTrue(new2); self.assertNotEqual(q["id"], q2["id"])
        self.assertIs(self.s.get(q2["id"]), q2)

    def test_overlapping_runners_send_once_and_mutable_snapshot(self):
        preapprove(self.s, "refund")
        r, _ = refund_card(self.s, "Shop", "Broken.", "p.jpg")
        other = Store(self.s.p)  # loaded the same due card before either runs
        calls, nested = [], []
        def send(c):
            calls.append(c["id"])
            nested.append(run_due(other, {"refund": send}))  # locked out
            return "receipt"
        run_due(self.s, {"refund": send})
        self.assertEqual(nested, [[]])
        self.assertEqual(run_due(other, {"refund": send}), [])  # fresh read
        self.assertEqual(calls, [r["id"]])
        c, _ = link_card(self.s, url="https://example.com/house", watch="price", interval_h=1)
        seen = {"price": 100}; c["next_check"] = 1; self.s.save()
        run_due(self.s, {"link": lambda c: seen}, now=10)
        seen["price"] = 90; c["next_check"] = 11; self.s.save()
        self.assertEqual(run_due(self.s, {"link": lambda c: seen}, now=12),
                         [(c["id"], "changed")])
        self.assertEqual(c["history"][0]["value"], {"price": 100})

    def test_two_writers_keep_both_cards_and_fragments(self):
        other = Store(self.s.p)
        a, _ = link_card(self.s, url="https://example.com/#/orders/1")
        b, _ = link_card(other, url="https://example.com/#/orders/2")
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual({c["id"] for c in Store(self.s.p).d["cards"]},
                         {a["id"], b["id"]})

    def test_keyword_card_rebound_after_other_writer(self):
        r, _ = refund_card(self.s, "Shop", "Broken.", "p.jpg")
        link_card(Store(self.s.p), url="https://example.com/other")
        approve(self.s, c=r)
        self.assertEqual(Store(self.s.p).get(r["id"])["status"], "approved")

    def test_shared_store_second_thread_locked_out(self):
        preapprove(self.s, "refund")
        r, _ = refund_card(self.s, "Shop", "Broken.", "p.jpg")
        started, release, calls = threading.Event(), threading.Event(), []
        def send(c):
            calls.append(c["id"]); started.set(); release.wait(5); return "receipt"
        th = threading.Thread(target=lambda: run_due(self.s, {"refund": send}))
        th.start(); self.assertTrue(started.wait(5))
        self.assertEqual(run_due(self.s, {"refund": send}), [])
        release.set(); th.join(5); self.assertEqual(calls, [r["id"]])

    def test_path_file_card_persists(self):
        f = Path(tempfile.mktemp()); f.write_text("receipt")
        c, _ = link_card(self.s, file=f)
        self.assertEqual(Store(self.s.p).get(c["id"])["file"], str(f))
if __name__ == "__main__": unittest.main()
