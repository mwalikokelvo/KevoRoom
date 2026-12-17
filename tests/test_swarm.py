import unittest

from kevoroom.swarm import (BudgetExceeded, LocalEndpoint,
                             SwarmBudget, guarded_inference)


def transport_openai(method, url, headers, body, timeout):
    if url.endswith("/v1/models"):
        return 200, {"data": [{"id": "small-4b", "size_gib": 2.99},
                              {"id": "huge-35b", "size_gib": 24.47},
                              {"id": "mystery"}]}
    return 404, {}


class EndpointTests(unittest.TestCase):
    def test_loopback_literal_only(self):
        for bad in ("http://localhost:11434", "http://192.168.1.5:11434",
                    "http://example.com:80", "https://127.0.0.1:11434",
                    "http://127.0.0.1", "http://u:p@127.0.0.1:1",
                    "http://127.0.0.1:1?x=1", "http://127.0.0.1:99999"):
            with self.assertRaises(ValueError, msg=bad):
                LocalEndpoint(bad)
        self.assertEqual(LocalEndpoint("http://[::1]:11434").base,
                         "http://[::1]:11434")

    def test_discover_detects_mode_and_fit(self):
        e = LocalEndpoint("http://127.0.0.1:1234", transport=transport_openai)
        snap = e.discover()
        self.assertEqual(snap["api_mode"], "openai-compatible")
        fits = {m["id"]: m["fits"] for m in snap["models"]}
        self.assertEqual(fits, {"small-4b": True, "huge-35b": False,
                                "mystery": None})
        with self.assertRaises(ValueError):
            e.select("huge-35b")  # 24.47 GiB on 8.3 GB
        with self.assertRaises(ValueError):
            e.select("typed-from-memory")
        self.assertEqual(e.select("small-4b")["id"], "small-4b")

    def test_ollama_fallback_and_unknown_not_guessed(self):
        def ollama(m, url, h, b, t):
            if url.endswith("/api/tags"):
                return 200, {"models": [{"name": "q4", "size": 3 * 1024 ** 3}]}
            return 404, {}
        e = LocalEndpoint("http://127.0.0.1:11434", transport=ollama)
        self.assertEqual(e.test(), {"ok": True, "api_mode": "ollama",
                                    "models": 1, "tokens_burned": 0})
        dead = LocalEndpoint("http://127.0.0.1:9",
                             transport=lambda *a: (500, {}))
        with self.assertRaises(ValueError):
            dead.discover()

    def test_token_inference_only_and_never_shown(self):
        seen = {}
        def tr(m, url, h, b, t):
            seen.update(h)
            return transport_openai(m, url, h, b, t)
        e = LocalEndpoint("http://127.0.0.1:1234", token="s3cret-token",
                          transport=tr)
        e.discover()
        self.assertEqual(seen["Authorization"], "Bearer s3cret-token")
        self.assertNotIn("s3cret", str(e.snapshot()) + repr(e))
        for op in ("admin", "settings", "training", "files", "@evil.com/steal"):
            with self.assertRaises(ValueError):
                e._call(op)


def budget(**kw):
    args = dict(token_cap=10000, cost_cap_micro=1000000, step_cap=10,
                agent_cap=3)
    args.update(kw)
    b = SwarmBudget(**args)
    b.add_agent("a", "Agent A")
    return b


class BudgetTests(unittest.TestCase):
    def test_no_unlimited(self):
        for kw in (dict(token_cap=0), dict(token_cap=None),
                   dict(cost_cap_micro=-1), dict(step_cap=True),
                   dict(agent_cap=1.5)):
            with self.assertRaises(ValueError, msg=str(kw)):
                budget(**kw)

    def test_reserve_refused_before_burning(self):
        b = budget()
        b.reserve("a", 8000, 0)
        with self.assertRaises(BudgetExceeded):
            b.reserve("a", 3000, 0)  # reservations count, not just settled
        self.assertEqual(b.used["tokens"], 0)

    def test_unknown_usage_charges_full_reservation(self):
        b = budget()
        rid = b.reserve("a", 4000, est_cost_micro=500000)
        snap = b.settle(rid)
        self.assertEqual(snap["used"]["tokens"], 4000)
        self.assertEqual(snap["cost_dollars"], 0.5)

    def test_hard_stop_halts_lanes_and_swarm(self):
        b = budget()
        b.add_agent("c", "Agent C")
        rid = b.reserve("a", 5000, 0)
        snap = b.settle(rid, actual_tokens=10000)  # provider overran
        self.assertIn("hard stop", snap["halted"])
        self.assertTrue(all(l["status"] == "stopped"
                            for l in snap["lanes"]["lanes"]))
        with self.assertRaises(BudgetExceeded):
            b.reserve("c", 1, 0)
        with self.assertRaises(BudgetExceeded):
            b.add_agent("d", "late")

    def test_agent_step_and_per_lane_caps(self):
        b = budget(agent_cap=1)
        with self.assertRaises(BudgetExceeded):
            b.add_agent("c", "too many")
        b = budget(per_lane_token_cap=3000)
        b.reserve("a", 2000, 0)
        with self.assertRaises(BudgetExceeded):
            b.reserve("a", 2000, 0)  # open reservation counts per lane
        b = budget(step_cap=1)
        b.settle(b.reserve("a", 10, 0), actual_tokens=10)
        with self.assertRaises(BudgetExceeded):
            b.reserve("a", 10, 0)

    def test_raise_cap_owner_reason_audit(self):
        b = budget()
        for kw in (dict(owner=False, reason="x"), dict(owner=1, reason="x"),
                   dict(owner=True, reason="")):
            with self.assertRaises(ValueError):
                b.raise_cap("tokens", 20000, **kw)
        with self.assertRaises(ValueError):
            b.raise_cap("tokens", 5000, "lower", owner=True)
        snap = b.raise_cap("tokens", 20000, "overnight run approved",
                           owner=True)
        self.assertEqual(snap["audit"][-1]["event"], "raise_cap")

    def test_alerts_effort_and_double_settle(self):
        b = budget()
        rid = b.reserve("a", 6000, 0)
        snap = b.settle(rid, actual_tokens=6000)
        self.assertEqual(snap["alerts"][0]["threshold"], 0.5)
        with self.assertRaises(ValueError):
            b.settle(rid)
        with self.assertRaises(ValueError):
            b.reserve("a", 999999, 0, effort="low")
        with self.assertRaises(ValueError):
            b.reserve("ghost", 10, 0)


    def test_review_blockers(self):
        # invalid settle charges full, never frees
        b = budget()
        b.settle(b.reserve("a", 10000, 1000000), actual_tokens=1.5)
        self.assertEqual(b.used["tokens"], 10000); self.assertTrue(b.halted)
        # step probe does not halt; owner raise revives
        b = budget(step_cap=1); r = b.reserve("a", 10, 0)
        with self.assertRaises(BudgetExceeded): b.reserve("a", 10, 0)
        b.cancel(r); self.assertEqual(b.halted, ""); b.reserve("a", 10, 0)
        # stopped lane, inflight
        b = budget(); b.board.stop("a")
        with self.assertRaises(BudgetExceeded): b.reserve("a", 10, 0)
        b = budget(inflight_cap=1); b.reserve("a", 10, 0)
        with self.assertRaises(BudgetExceeded): b.reserve("a", 10, 0)
        # unknown size + duplicate worst + path root
        e = LocalEndpoint("http://127.0.0.1:1234", transport=transport_openai)
        e.discover()
        with self.assertRaises(ValueError): e.select("mystery")
        self.assertEqual(e.select("mystery", owner_ack_unknown=True)["id"], "mystery")
        with self.assertRaises(ValueError): LocalEndpoint("http://127.0.0.1:1/admin")
        dup = LocalEndpoint("http://127.0.0.1:2", transport=lambda *a: (200, {"data": [{"id":"d","size_gib":1},{"id":"d","size_gib":99}]}))
        dup.discover()
        with self.assertRaises(ValueError): dup.select("d")

    def test_guarded_inference_binds_max_tokens(self):
        seen = {}
        def tr(m, url, h, body, t):
            if url.endswith("/v1/models"): return transport_openai(m,url,h,body,t)
            seen.update(body); return 200, {"usage": {"total_tokens": 42}}
        e = LocalEndpoint("http://127.0.0.1:1234", transport=tr); e.discover()
        b = budget()
        guarded_inference(b, e, "a", "small-4b", [], 1000, 0)
        self.assertEqual(seen["max_tokens"], 1000)
        self.assertEqual(b.used["tokens"], 42)


if __name__ == "__main__":
    unittest.main()
