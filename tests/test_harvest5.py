import unittest

from kevoroom.harvest5 import (opml_export, parse_feed, study_request_mode,
                               validate_claim, validate_lesson)

ATOM = """<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>yt:1</id><title>New lesson</title>
<link href="https://www.youtube.com/watch?v=abc"/>
<published>2026-12-15T10:00:00Z</published></entry>
<entry><id>yt:1</id><title>dup</title>
<link href="https://www.youtube.com/watch?v=abc"/>
<published>2026-12-15T10:00:00Z</published></entry>
<entry><id>bad</id><title>proxy</title>
<link href="http://invidious.example/watch"/>
<published>2026-12-16T10:00:00Z</published></entry></feed>"""


class Harvest5Test(unittest.TestCase):
    def test_feed_dedupe_https_only(self):
        items = parse_feed(ATOM, "chan")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "New lesson")

    def test_feed_refuses_dtd(self):
        with self.assertRaises(ValueError):
            parse_feed('<!DOCTYPE x [<!ENTITY e "x">]><feed/>', "s")

    def test_opml(self):
        out = opml_export([{"title": "A&B", "feed_url": "https://x/feed"},
                           {"title": "no", "feed_url": "http://x"}])
        self.assertIn("A&amp;B", out)
        self.assertNotIn("http://x", out)

    def test_claim_ledger(self):
        good = {"text": "Basil taught...", "kind": "paraphrase",
                "source": {"title": "On Social Justice", "locator": "p.41",
                           "doi": "10.1234/abc", "status": "verified"}}
        self.assertEqual(validate_claim(good), [])
        bad = {"text": "x", "kind": "quote",
               "source": {"title": "T", "doi": "not-a-doi",
                          "status": "retracted"}}
        probs = validate_claim(bad)
        self.assertTrue(any("locator" in p for p in probs))
        self.assertTrue(any("DOI" in p for p in probs))
        self.assertTrue(any("retracted" in p for p in probs))

    def test_integrity_mode(self):
        self.assertEqual(study_request_mode("write my essay please"),
                         "tutoring-only")
        self.assertEqual(study_request_mode("explain Basil"), "study-help")

    def test_lesson_contract(self):
        ok = {"scenes": [{"kind": "explain",
                          "claims": [{"citation": "ch.2"}]}],
              "budget_cap": 0, "estimated_cost": 0}
        self.assertEqual(validate_lesson(ok), [])
        bad = {"scenes": [{"kind": "explain", "claims": [{}],
                           "html": "<script>x</script>"}],
               "budget_cap": 1, "estimated_cost": 5}
        probs = validate_lesson(bad)
        self.assertEqual(len(probs), 3)


    def test_review_fixes(self):
        evil = ATOM.replace("https://www.youtube.com/watch?v=abc",
                            "https://www.youtube.com@evil.example/x")
        self.assertEqual(parse_feed(evil, "c"), [])
        with self.assertRaises(ValueError):
            parse_feed("<feed><unclosed>", "c")
        self.assertEqual(study_request_mode("draft my paper"),
                         "tutoring-only")
        self.assertEqual(study_request_mode("fabricate a citation"),
                         "tutoring-only")
        bad = {"scenes": [{"kind": "explain",
                           "html": "<img onerror=alert(1)>"}]}
        self.assertTrue(validate_lesson(bad))
        rss = ("<rss><channel>"
               "<item><title>old</title><link>https://x/1</link>"
               "<pubDate>Wed, 02 Dec 2026 10:00:00 GMT</pubDate></item>"
               "<item><title>new</title><link>https://x/2</link>"
               "<pubDate>Tue, 15 Dec 2026 10:00:00 GMT</pubDate></item>"
               "</channel></rss>")
        self.assertEqual(parse_feed(rss, "c")[0]["title"], "new")
        for phrase in ("do the homework", "finish my homework",
                       "compose my essay",
                       "invent references for my paper"):
            self.assertEqual(study_request_mode(phrase), "tutoring-only",
                             phrase)
        mixed = ("<feed xmlns=\"http://www.w3.org/2005/Atom\">"
                 "<entry><id>1</id><title>a</title>"
                 "<link href=\"https://x/1\"/>"
                 "<published>2026-12-15T10:00:00</published></entry>"
                 "</feed>")
        self.assertEqual(len(parse_feed(mixed, "c")), 1)
        rss2 = ("<rss><channel>"
                "<item><title>naive</title><link>https://x/1</link>"
                "<pubDate>Tue, 15 Dec 2026 10:00:00</pubDate></item>"
                "<item><title>aware</title><link>https://x/2</link>"
                "<pubDate>Wed, 02 Dec 2026 10:00:00 GMT</pubDate></item>"
                "</channel></rss>")
        self.assertEqual(parse_feed(rss2, "c")[0]["title"], "naive")


if __name__ == "__main__":
    unittest.main()
