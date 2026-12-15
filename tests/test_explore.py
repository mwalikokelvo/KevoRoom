import unittest

from kevoroom.explore import ExploreGallery

MEMBERS = {"partner-a", "partner-b", "partner-c", "owner"}


def gallery():
    g = ExploreGallery(admins={"owner"}, members=MEMBERS)
    g.add("tracker", "Escalation tracker", "partner-a", kind="tracker",
          files={"app.html": "<h1>tracker</h1>"},
          saved_data={"rows": [1, 2]}, comments=["hi"],
          uploads=["notes.txt"], labels=["ops"],
          asks=["task title"], destinations=["room only"],
          spec_prompt="build a tracker",
          starter_prompts=["add approval stage"])
    return g


class ExploreTest(unittest.TestCase):
    def test_private_by_default_and_team_only_gallery(self):
        g = gallery()
        self.assertEqual(g.gallery("partner-b"), [])
        with self.assertRaises(ValueError):
            g.gallery("outsider")
        with self.assertRaises(ValueError):
            g.safety_check("tracker", "outsider")

    def test_share_show_featured_ranking_label(self):
        g = gallery()
        g.add("dash", "Dash", "partner-b", labels=["ops"])
        for item, author in (("tracker", "partner-a"), ("dash", "partner-b")):
            g.share(item, author, "team")
            g.set_show_on_explore(item, author, True)
        g.record("tracker", "partner-b", "heart")
        self.assertEqual([i["id"] for i in g.gallery("partner-c", "ops")],
                         ["tracker", "dash"])
        g.set_featured("dash", "owner", True)
        self.assertEqual(g.gallery("partner-c")[0]["id"], "dash")

    def test_downgrade_no_resurrection(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        g.set_show_on_explore("tracker", "partner-a", True)
        g.set_featured("tracker", "owner", True)
        g.share("tracker", "partner-a", "private")
        with self.assertRaises(ValueError):
            g.set_featured("tracker", "owner", True)
        g.share("tracker", "partner-a", "team")
        self.assertEqual(g.gallery("partner-b"), [])  # needs fresh toggle

    def test_scan_all_broadcast_fields_and_phone(self):
        for kw in ({"files": {"api_key=abcdefgh12345678.txt": "x"}},
                   {"labels": ["victim@example.com"]},
                   {"asks": ["token: abcdefgh12345678"]},
                   {"destinations": ["https://user:passw0rd@evil.example"]},
                   {"saved_data": {"phone": "+254712345678"}},
                   {"comments": ["mail a@example.com"]}):
            g = ExploreGallery(members=MEMBERS)
            g.add("x", "X", "partner-a", **kw)
            self.assertFalse(g.safety_check("x", "partner-a")["ok"], kw)
            with self.assertRaises(ValueError):
                g.share("x", "partner-a", "team")

    def test_type_confusion_rejected(self):
        g = gallery()
        with self.assertRaises(ValueError):
            g.share("tracker", "partner-a", "invited", invited="partner-c")
        with self.assertRaises(ValueError):
            g.add("y", "Y", "partner-a", labels="ops")

    def test_remix_fork_copy_rules_lineage_spec_onboarding(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        copy_ = g.remix("tracker", "partner-b", "tracker-2",
                        prompt="add approval stage")
        self.assertEqual(copy_["scope"], "private")
        self.assertEqual(copy_["based_on"],
                         {"id": "tracker", "author": "partner-a"})
        self.assertEqual(copy_["spec_prompt"], "add approval stage")
        self.assertEqual(copy_["onboarding"]["starter_prompts"],
                         ["add approval stage"])
        item = g._items["tracker-2"]
        self.assertEqual(item.saved_data, {"rows": [1, 2]})
        self.assertEqual((item.comments, item.uploads), ([], []))
        # Remix of remix keeps full lineage; to_dict cannot forge it.
        g.share("tracker-2", "partner-b", "team")
        g.remix("tracker-2", "partner-c", "tracker-3")
        graph = g.lineage_graph("tracker-2")
        self.assertEqual([a["id"] for a in graph["ancestors"]], ["tracker"])
        self.assertEqual(graph["children"], ["tracker-3"])
        forged = g._items["tracker-3"].to_dict()
        forged["lineage"][0]["author"] = "mallory"
        self.assertEqual(g._items["tracker-3"].lineage[0]["author"],
                         "partner-a")

    def test_data_class_and_link_token_and_live_mode(self):
        g = gallery()
        g.add("secret-data", "S", "partner-a", data_class="secret",
              saved_data={"rows": [9]})
        g.share("secret-data", "partner-a", "team")
        g.remix("secret-data", "partner-b", "s2")
        self.assertIsNone(g._items["s2"].saved_data)
        g.share("tracker", "partner-a", "link", link_token="tok123")
        with self.assertRaises(ValueError):
            g.remix("tracker", "outsider", "t2")
        g.remix("tracker", "outsider", "t2", link_token="tok123")
        self.assertIsNone(g._items["t2"].saved_data)
        g.add("live", "Live", "partner-a", data_mode="live",
              saved_data={"n": 1})
        g.share("live", "partner-a", "team")
        g.remix("live", "partner-b", "live-2")
        g._items["live-2"].saved_data["n"] = 2
        self.assertEqual(g._items["live"].saved_data["n"], 2)  # live-shared

    def test_remix_blocked_by_scan_and_prompt_scan(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        g._items["tracker"].files["leak"] = "token: abcdefgh12345678"
        with self.assertRaises(ValueError):
            g.remix("tracker", "partner-b", "t2")
        g2 = gallery()
        g2.share("tracker", "partner-a", "team")
        with self.assertRaises(ValueError):
            g2.remix("tracker", "partner-b", "t2",
                     prompt="mail a@example.com")

    def test_version_divergence_and_moderation(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        g.set_show_on_explore("tracker", "partner-a", True)
        g.remix("tracker", "partner-b", "t2")
        self.assertFalse(g.divergence("t2")["behind_source"])
        g.bump_version("tracker", "partner-a")
        self.assertTrue(g.divergence("t2")["behind_source"])
        g.report("tracker", "partner-b", "spam")
        g.remove_from_gallery("tracker", "owner")
        self.assertEqual(g.gallery("partner-b"), [])
        self.assertIn("remove", [a["action"] for a in g.audit])

    def test_doc_not_copied_and_declared_unverified(self):
        g = gallery()
        g.add("doc", "Doc", "partner-a", kind="doc")
        g.share("doc", "partner-a", "team")
        with self.assertRaises(ValueError):
            g.remix("doc", "partner-b", "doc-2")
        check = g.safety_check("tracker", "partner-a")
        self.assertEqual(check["asks_declared_unverified"], ["task title"])


if __name__ == "__main__":
    unittest.main()
