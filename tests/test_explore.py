import unittest

from kevoroom.explore import ExploreGallery


def gallery():
    g = ExploreGallery(admins={"owner"})
    g.add("tracker", "Escalation tracker", "partner-a", kind="tracker",
          files={"app.html": "<h1>tracker</h1>"},
          saved_data={"rows": [1, 2]}, comments=["hi"],
          uploads=["notes.txt"], labels=["ops"],
          asks=["task title"], destinations=["room only"])
    return g


class ExploreTest(unittest.TestCase):
    def test_private_by_default_not_in_gallery(self):
        g = gallery()
        self.assertEqual(g.gallery("anyone"), [])
        with self.assertRaises(ValueError):
            g.set_show_on_explore("tracker", "partner-a", True)

    def test_share_show_featured_order_and_label(self):
        g = gallery()
        g.add("dash", "Dash", "partner-b", labels=["ops"])
        for item, author in (("tracker", "partner-a"), ("dash", "partner-b")):
            g.share(item, author, "team")
            g.set_show_on_explore(item, author, True)
        g.set_featured("dash", "owner", True)
        self.assertEqual([i["id"] for i in g.gallery("x", label="ops")],
                         ["dash", "tracker"])
        # Owner toggle off beats admin featuring.
        g.set_show_on_explore("dash", "partner-b", False)
        with self.assertRaises(ValueError):
            g.set_featured("dash", "owner", True)
        self.assertEqual([i["id"] for i in g.gallery("x")], ["tracker"])

    def test_only_owner_shares_and_toggles(self):
        g = gallery()
        with self.assertRaises(ValueError):
            g.share("tracker", "someone-else", "team")
        g.share("tracker", "partner-a", "team")
        with self.assertRaises(ValueError):
            g.set_show_on_explore("tracker", "owner", True)

    def test_secret_and_pii_block_share(self):
        g = ExploreGallery()
        g.add("leaky", "Leaky", "a",
              files={"x": "api_key = abcdefgh12345678"})
        check = g.safety_check("leaky")
        self.assertFalse(check["ok"])
        self.assertIn("secret", check["findings"])
        self.assertNotIn("abcdefgh", str(check))  # never echo it
        with self.assertRaises(ValueError):
            g.share("leaky", "a", "team")
        g.add("mail", "Mail", "a", saved_data={"who": "x@example.com"})
        self.assertIn("email", g.safety_check("mail")["findings"])
        with self.assertRaises(ValueError):
            g.share("mail", "a", "link")

    def test_safety_check_names_maker_asks_destinations(self):
        check = gallery().safety_check("tracker")
        self.assertTrue(check["ok"])
        self.assertEqual(check["made_by"], "partner-a")
        self.assertEqual(check["asks"], ["task title"])
        self.assertEqual(check["destinations"], ["room only"])

    def test_remix_team_copies_files_and_saved_data_not_comments(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        copy_ = g.remix("tracker", "partner-b", "tracker-2",
                        prompt="add approval stage")
        self.assertEqual(copy_["scope"], "private")
        self.assertEqual(copy_["based_on"],
                         {"id": "tracker", "author": "partner-a"})
        self.assertEqual(copy_["remix_prompt"], "add approval stage")
        item = g._items["tracker-2"]
        self.assertEqual(item.saved_data, {"rows": [1, 2]})
        self.assertEqual(item.comments, [])
        self.assertEqual(item.uploads, [])
        item.files["app.html"] = "changed"
        self.assertNotEqual(g._items["tracker"].files["app.html"], "changed")

    def test_remix_link_starts_empty_and_invited_gate(self):
        g = gallery()
        g.share("tracker", "partner-a", "link")
        g.remix("tracker", "partner-b", "t2")
        self.assertIsNone(g._items["t2"].saved_data)
        g.share("tracker", "partner-a", "invited", invited=["partner-c"])
        with self.assertRaises(ValueError):
            g.remix("tracker", "partner-b", "t3")
        g.remix("tracker", "partner-c", "t3")
        self.assertIsNone(g._items["t3"].saved_data)

    def test_doc_kind_not_copied_by_others(self):
        g = ExploreGallery()
        g.add("doc", "Doc", "a", kind="doc", files={"d": "text"})
        g.share("doc", "a", "team")
        with self.assertRaises(ValueError):
            g.remix("doc", "b", "doc-2")


if __name__ == "__main__":
    unittest.main()
