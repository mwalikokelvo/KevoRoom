import unittest

from kevoroom.listing_draft import build_draft, render_preview_html

FULL = {
    "intent": "showcase", "name": "Drill Cards",
    "pitch": "Spanish drills that adapt to your mistakes.",
    "description": "A small drill app built for one learner, now tidy.",
    "works": ["Daily drill", "Offline mode"],
    "does_not_work": ["No sync yet"],
    "transfers": ["Source code", "Docs"],
    "stack": ["Python", "SQLite"],
    "metrics": [{"label": "Users", "value": "12",
                 "source": "self_reported", "as_of": "2026-12-25"}],
    "demo_url": "https://example.invalid/demo",
}


class ListingDraftTests(unittest.TestCase):
    def test_full_draft_ready_and_honest_labels(self):
        d = build_draft(FULL)
        self.assertTrue(d["readiness"]["ready"])
        self.assertIn("self-reported, as of 2026-12-25", d["markdown"])
        self.assertIn("not posted, priced, or offered for sale", d["markdown"])

    def test_missing_parts_named_not_hidden(self):
        d = build_draft({"name": "X", "pitch": "Y", "description": "Z"})
        self.assertFalse(d["readiness"]["ready"])
        self.assertIn("says_what_does_not", d["readiness"]["missing"])

    def test_price_and_public_fields_rejected(self):
        for field in ("price", "public", "for_sale"):
            with self.assertRaises(ValueError):
                build_draft({**FULL, field: 1})

    def test_verified_metric_must_name_provider(self):
        bad = {**FULL, "metrics": [{"label": "Revenue", "value": "$10",
                "source": "provider_verified", "as_of": "2026-12-25"}]}
        with self.assertRaises(ValueError):
            build_draft(bad)
        ok = {**FULL, "metrics": [{**bad["metrics"][0], "provider": "Stripe"}]}
        self.assertIn("verified via Stripe", build_draft(ok)["markdown"])

    def test_secret_and_bad_intent_rejected(self):
        with self.assertRaises(ValueError):
            build_draft({**FULL, "description": "key sk-abcdefgh12345678"})
        with self.assertRaises(ValueError):
            build_draft({**FULL, "intent": "sell_it_now"})

    def test_preview_escapes_html(self):
        d = build_draft({**FULL, "name": "<script>x</script>"})
        page = render_preview_html(d)
        self.assertNotIn("<script>x", page)
        self.assertIn("&lt;script&gt;", page)


if __name__ == "__main__":
    unittest.main()
