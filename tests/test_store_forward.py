import threading, unittest

from kevoroom import Room
from kevoroom.server import dispatch
from kevoroom import store_forward as sf

NOW = 1_800_000_000


class StoreForwardTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(k["token"]); self.owner_token = k["token"]
        c = self.r.register_agent("codex", "builder", ["read", "post"])
        self.codex = self.r.auth(c["token"]); self.codex_token = c["token"]
        v = self.r.register_agent("kevo", "reviewer", ["read", "post"])
        self.kevo = self.r.auth(v["token"])

    def heard(self, agent, at):
        self.r.db.execute("UPDATE agents SET last_heartbeat=? WHERE id=?",
                          (at, agent["id"])); self.r.db.commit()

    def test_held_for_offline_partner_then_collected_and_acked(self):
        e = sf.enqueue(self.r, self.owner, "codex", "Build notes ready",
                       now=NOW)
        self.assertEqual(e["state"], "held")
        self.assertEqual(e["recipient_presence"]["tier"], "unseen")
        # A sender attempt never claims delivery.
        out = sf.flush(self.r, self.owner, now=NOW + 10)
        self.assertEqual(out["attempted"], [e["id"]])
        q = sf.queue(self.r, self.owner, now=NOW + 10)
        self.assertEqual(q["outgoing"][0]["state"], "held")
        self.assertEqual(q["counts"]["waiting"], 1)
        # Recipient showing up is the delivery event.
        out = sf.flush(self.r, self.codex, now=NOW + 20)
        self.assertEqual(out["collected"], [e["id"]])
        with self.assertRaises(PermissionError):
            sf.ack(self.r, self.owner, e["id"], now=NOW + 30)
        self.assertFalse(sf.ack(self.r, self.codex, e["id"],
                                now=NOW + 30)["already"])
        self.assertTrue(sf.ack(self.r, self.codex, e["id"],
                               now=NOW + 40)["already"])
        rec = sf.receipts(self.r, self.owner, e["id"])
        self.assertTrue(rec["chain_valid"])
        self.assertEqual([x["event"] for x in rec["receipts"]],
                         ["held", "attempted", "delivered", "acknowledged"])

    def test_ready_when_recipient_fresh_and_dedupe_by_client_id(self):
        self.heard(self.codex, NOW - 60)
        e = sf.enqueue(self.r, self.owner, "codex", "Ping",
                       client_id="phone-1", now=NOW)
        self.assertEqual(e["state"], "ready")
        again = sf.enqueue(self.r, self.owner, "codex", "Ping",
                           client_id="phone-1", now=NOW + 5)
        self.assertTrue(again["deduped"])
        self.assertEqual(again["id"], e["id"])
        self.assertEqual(len(sf.queue(self.r, self.owner, now=NOW)
                             ["outgoing"]), 1)

    def test_urgent_first_then_oldest(self):
        sf.enqueue(self.r, self.owner, "codex", "normal one", now=NOW)
        sf.enqueue(self.r, self.owner, "codex", "urgent one",
                   priority="urgent", now=NOW + 1)
        bodies = [e["body"] for e in
                  sf.queue(self.r, self.owner, now=NOW + 2)["outgoing"]]
        self.assertEqual(bodies, ["urgent one", "normal one"])

    def test_expiry_is_visible_with_receipt(self):
        e = sf.enqueue(self.r, self.owner, "codex", "short lived",
                       ttl_hours=1, now=NOW)
        q = sf.queue(self.r, self.owner, now=NOW + 3601)
        self.assertEqual(q["outgoing"][0]["state"], "expired")
        rec = sf.receipts(self.r, self.owner, e["id"])
        self.assertEqual(rec["receipts"][-1]["event"], "expired")
        self.assertTrue(rec["chain_valid"])

    def test_hop_limit_drops_loudly(self):
        e = sf.enqueue(self.r, self.owner, "codex", "far away",
                       hop_limit=1, now=NOW)
        out = sf.flush(self.r, self.owner, now=NOW + 10)
        self.assertEqual(out["dropped"], [e["id"]])
        q = sf.queue(self.r, self.owner, now=NOW + 10)
        self.assertEqual(q["outgoing"][0]["state"], "dropped")

    def test_backoff_doubles_and_caps(self):
        self.assertEqual([sf.backoff_seconds(i) for i in range(4)],
                         [30, 60, 120, 240])
        self.assertEqual(sf.backoff_seconds(99), 3600)

    def test_presence_tiers_are_honest(self):
        self.assertEqual(sf.presence_tier(0, NOW)[0], "unseen")
        self.assertEqual(sf.presence_tier(NOW + 999, NOW)[0], "unseen")
        self.assertEqual(sf.presence_tier(NOW - 60, NOW),
                         ("fresh", "heard just now"))
        self.assertEqual(sf.presence_tier(NOW - 1800, NOW)[0], "recent")
        self.assertEqual(sf.presence_tier(NOW - 7200, NOW),
                         ("stale", "last heard 2h ago"))
        self.assertEqual(sf.presence_tier(NOW - 3 * 86400, NOW)[0],
                         "long-silent")

    def test_validation_and_secret_scan(self):
        with self.assertRaises(ValueError):
            sf.enqueue(self.r, self.owner, "nobody", "hi", now=NOW)
        with self.assertRaises(ValueError):
            sf.enqueue(self.r, self.owner, "owner", "hi", now=NOW)
        with self.assertRaises(ValueError):
            sf.enqueue(self.r, self.owner, "codex", "x" * 2001, now=NOW)
        with self.assertRaises(ValueError):
            sf.enqueue(self.r, self.owner, "codex", "hi",
                       priority="whenever", now=NOW)
        with self.assertRaises(ValueError):
            sf.enqueue(self.r, self.owner, "codex", "hi",
                       ttl_hours=999, now=NOW)
        with self.assertRaises(ValueError):  # secret-like body blocked
            sf.enqueue(self.r, self.owner, "codex",
                       "token: abcdefgh12345678", now=NOW)

    def test_paused_sender_cannot_enqueue(self):
        self.r.set_pause(self.owner, "agent", self.codex["id"], True)
        with self.assertRaises(PermissionError):
            sf.enqueue(self.r, self.codex, "kevo", "hi", now=NOW)

    def test_receipts_private_and_tamper_evident(self):
        e = sf.enqueue(self.r, self.owner, "codex", "private", now=NOW)
        with self.assertRaises(PermissionError):
            sf.receipts(self.r, self.kevo, e["id"])
        self.r.db.execute(
            "UPDATE offline_receipts SET detail='edited' WHERE entry_id=?",
            (e["id"],)); self.r.db.commit()
        self.assertFalse(sf.receipts(self.r, self.owner, e["id"])
                         ["chain_valid"])

    def test_key_backup_checklist_order_and_verify(self):
        card = sf.backup_create(self.r, self.owner, "Room key",
                                "0123456789abcdef" * 4, now=NOW)
        self.assertEqual(card["status"], "not-started")
        self.assertEqual(card["fingerprint"],
                         "0123 4567 89AB CDEF 0123 4567 89AB CDEF")
        with self.assertRaises(ValueError):  # separate before written
            sf.backup_update(self.r, self.owner, card["id"], "separate",
                             now=NOW)
        with self.assertRaises(ValueError):  # verify before both steps
            sf.backup_update(self.r, self.owner, card["id"], "verified",
                             check_groups="0123 CDEF", now=NOW)
        sf.backup_update(self.r, self.owner, card["id"], "written", now=NOW)
        card = sf.backup_update(self.r, self.owner, card["id"],
                                "separate", now=NOW)
        self.assertEqual(card["next_step"], "verified")
        with self.assertRaises(ValueError):  # wrong check groups
            sf.backup_update(self.r, self.owner, card["id"], "verified",
                             check_groups="0123 9999", now=NOW)
        card = sf.backup_update(self.r, self.owner, card["id"], "verified",
                                check_groups="0123-cdef", now=NOW)
        self.assertEqual(card["status"], "backed-up")
        with self.assertRaises(ValueError):  # verified card is locked
            sf.backup_update(self.r, self.owner, card["id"], "written",
                             done=False, now=NOW)

    def test_key_backup_never_stores_key_material(self):
        with self.assertRaises(ValueError):
            sf.backup_create(self.r, self.owner, "bad",
                             "-"*5 + "BEGIN " + "PRIVATE" + " KEY" + "-"*5 + " abc", now=NOW)
        card = sf.backup_create(self.r, self.owner, "Device key",
                                "some public key text", now=NOW)
        self.assertNotIn("some public", str(card))
        listed = sf.backup_list(self.r, self.owner)
        self.assertIn("never stored", listed["note"])
        # Another partner's cards are not listed for the owner.
        self.assertEqual(sf.backup_list(self.r, self.codex)["cards"], [])

    def test_dispatch_round_trip(self):
        e = dispatch(self.r, self.owner_token, "offline_enqueue",
                     {"recipient": "codex", "body": "via api",
                      "client_id": "api-1"})
        self.assertEqual(e["state"], "held")
        q = dispatch(self.r, self.codex_token, "offline_queue", {})
        self.assertEqual(q["counts"]["for_you"], 1)
        out = dispatch(self.r, self.codex_token, "offline_flush", {})
        self.assertEqual(out["collected"], [e["id"]])
        ack = dispatch(self.r, self.codex_token, "offline_ack",
                       {"entry_id": e["id"]})
        self.assertEqual(ack["state"], "acknowledged")
        card = dispatch(self.r, self.owner_token, "key_backup_create",
                        {"label": "Room key",
                         "fingerprint": "aabbccdd" * 8})
        self.assertEqual(card["status"], "not-started")
        cards = dispatch(self.r, self.owner_token, "key_backup_list", {})
        self.assertEqual(len(cards["cards"]), 1)

    def test_paused_recipient_cannot_read_collect_or_ack(self):
        e = sf.enqueue(self.r, self.owner, "codex", "private body",
                       now=NOW)
        self.r.set_pause(self.owner, "agent", self.codex["id"], True)
        for call in (lambda: sf.queue(self.r, self.codex, now=NOW),
                     lambda: sf.flush(self.r, self.codex, now=NOW),
                     lambda: sf.ack(self.r, self.codex, e["id"], now=NOW),
                     lambda: sf.receipts(self.r, self.codex, e["id"]),
                     lambda: dispatch(self.r, self.codex_token,
                                      "offline_queue", {}),
                     lambda: dispatch(self.r, self.codex_token,
                                      "offline_flush", {})):
            with self.assertRaises(PermissionError):
                call()
        # Nothing moved while paused; owner still sees it held.
        q = sf.queue(self.r, self.owner, now=NOW)
        self.assertEqual(q["outgoing"][0]["state"], "held")
        # Unpaused, collection + ack work again.
        self.r.set_pause(self.owner, "agent", self.codex["id"], False)
        self.assertEqual(sf.flush(self.r, self.codex, now=NOW + 1)
                         ["collected"], [e["id"]])
        self.assertEqual(sf.ack(self.r, self.codex, e["id"], now=NOW + 2)
                         ["state"], "acknowledged")

    def test_global_stop_blocks_non_owner_but_not_owner_reads(self):
        e = sf.enqueue(self.r, self.owner, "codex", "held body", now=NOW)
        self.r.set_pause(self.owner, "global", None, True)
        with self.assertRaises(PermissionError):
            sf.queue(self.r, self.codex, now=NOW)
        with self.assertRaises(PermissionError):
            sf.flush(self.r, self.codex, now=NOW)
        q = sf.queue(self.r, self.owner, now=NOW)  # owner parity w/ core
        self.assertEqual(q["outgoing"][0]["id"], e["id"])
        self.r.set_pause(self.owner, "global", None, False)
        self.assertEqual(sf.flush(self.r, self.codex, now=NOW + 1)
                         ["collected"], [e["id"]])

    def test_sender_flush_never_overwrites_acknowledged(self):
        # Concurrent sender attempts vs recipient collect+ack: the
        # acknowledged terminal state must always win, collection
        # must happen exactly once, receipts stay a valid chain.
        for round_no in range(25):
            e = sf.enqueue(self.r, self.owner, "codex",
                           f"race {round_no}", hop_limit=7, now=NOW)
            barrier = threading.Barrier(2)
            errors = []
            def sender():
                try:
                    barrier.wait(timeout=5)
                    # Same instant: one attempt is due, the rest are
                    # backoff-blocked, so the budget cannot drop the
                    # entry out from under the recipient mid-race.
                    for _ in range(20):
                        sf.flush(self.r, self.owner, now=NOW + 10)
                except Exception as exc:  # noqa: BLE001 - asserted below
                    errors.append(exc)
            def recipient():
                try:
                    barrier.wait(timeout=5)
                    sf.flush(self.r, self.codex, now=NOW + 5)
                    sf.ack(self.r, self.codex, e["id"], now=NOW + 6)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)
            threads = [threading.Thread(target=sender),
                       threading.Thread(target=recipient)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            self.assertEqual(errors, [])
            row = self.r.db.execute(
                "SELECT state,delivered,acknowledged FROM offline_outbox "
                "WHERE id=?", (e["id"],)).fetchone()
            self.assertEqual(row["state"], "acknowledged")
            self.assertTrue(row["delivered"] and row["acknowledged"])
            rec = sf.receipts(self.r, self.owner, e["id"])
            self.assertTrue(rec["chain_valid"])
            events = [x["event"] for x in rec["receipts"]]
            self.assertEqual(events.count("delivered"), 1)
            self.assertEqual(events.count("acknowledged"), 1)
            self.assertEqual(events[-1], "acknowledged")
            # No repeat collection after acknowledgement.
            out = sf.flush(self.r, self.codex, now=NOW + 99999)
            self.assertNotIn(e["id"], out["collected"])

    def test_attempt_budget_applies_to_fresh_recipient(self):
        self.heard(self.codex, NOW - 60)  # fresh, never collects
        e = sf.enqueue(self.r, self.owner, "codex", "one try only",
                       hop_limit=1, now=NOW)
        out = sf.flush(self.r, self.owner, now=NOW + 10)
        self.assertEqual(out["dropped"], [e["id"]])
        out = sf.flush(self.r, self.owner, now=NOW + 3600)
        self.assertEqual(out["attempted"], [])

    def test_queue_pagination_reaches_past_100(self):
        for i in range(105):
            sf.enqueue(self.r, self.owner, "codex", f"msg {i}",
                       now=NOW + i)
        page1 = sf.queue(self.r, self.codex, now=NOW + 200)
        self.assertEqual(len(page1["incoming"]), 100)
        self.assertEqual(page1["counts"]["for_you"], 105)
        self.assertEqual(page1["pagination"]["incoming_total"], 105)
        self.assertTrue(page1["pagination"]["has_more"])
        page2 = sf.queue(self.r, self.codex, now=NOW + 200,
                         limit=100, offset=100)
        self.assertEqual([e["body"] for e in page2["incoming"]],
                         [f"msg {i}" for i in range(100, 105)])
        self.assertFalse(page2["pagination"]["has_more"])
        via_api = dispatch(self.r, self.codex_token, "offline_queue",
                           {"limit": 5, "offset": 100})
        self.assertEqual(len(via_api["incoming"]), 5)


if __name__ == "__main__":
    unittest.main()
