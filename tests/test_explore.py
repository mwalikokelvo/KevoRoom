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
        graph = g.lineage_graph("tracker-2", "partner-c")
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
        g.share("tracker", "partner-a", "link", link_token="tok1234567890123")
        with self.assertRaises(ValueError):
            g.remix("tracker", "outsider", "t2")
        g.remix("tracker", "outsider", "t2", link_token="tok1234567890123")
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
        self.assertFalse(g.divergence("t2", "partner-b")["behind_source"])
        g.bump_version("tracker", "partner-a")
        self.assertTrue(g.divergence("t2", "partner-b")["behind_source"])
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

    def test_no_forged_authorship_lineage_or_version(self):
        g = gallery()
        with self.assertRaises(ValueError):  # author must be a member
            g.add("fake", "Fake", "outsider")
        for kw in ({"lineage": [{"id": "tracker", "author": "partner-a"}]},
                   {"version": 99}, {"base_version": 1},
                   {"restricted": True}):
            with self.assertRaises(ValueError):
                g.add("fake", "Fake", "partner-a", **kw)
        with self.assertRaises(ValueError):  # members as a bare string
            ExploreGallery(members="partner-b")
        with self.assertRaises(ValueError):  # non-string file body
            g.add("bad", "Bad", "partner-a", files={"a": {"x": 1}})
        with self.assertRaises(ValueError):  # PII-shaped item id
            g.add("a@example.com", "Bad", "partner-a")

    def test_admin_moderates_but_cannot_open_private(self):
        g = gallery()
        for fn in (lambda: g.safety_check("tracker", "owner"),
                   lambda: g.remix("tracker", "owner", "stolen"),
                   lambda: g.record("tracker", "owner", "view"),
                   lambda: g.lineage_graph("tracker", "owner"),
                   lambda: g.divergence("tracker", "owner")):
            with self.assertRaises(ValueError):
                fn()
        # Unknown and inaccessible are indistinguishable.
        msgs = set()
        for item in ("tracker", "no-such-item"):
            try:
                g.safety_check(item, "partner-b")
            except ValueError as exc:
                msgs.add(str(exc))
        self.assertEqual(msgs, {"not allowed"})

    def test_link_and_invited_never_broadcast_or_widen(self):
        g = gallery()
        with self.assertRaises(ValueError):  # weak token
            g.share("tracker", "partner-a", "link", link_token="tok123")
        g.share("tracker", "partner-a", "link",
                link_token="tok1234567890123")
        with self.assertRaises(ValueError):  # link items not in gallery
            g.set_show_on_explore("tracker", "partner-a", True)
        self.assertEqual(g.gallery("partner-b"), [])
        self.assertNotIn("invited", g._items["tracker"].to_dict())
        # Token reuse across items is rejected; token stored hashed.
        g.add("dash", "Dash", "partner-b")
        with self.assertRaises(ValueError):
            g.share("dash", "partner-b", "link",
                    link_token="tok1234567890123")
        self.assertNotIn("tok1234567890123",
                         str(vars(g._items["tracker"])))
        # Link remix is personal only: it cannot be re-shared wider.
        copy_ = g.remix("tracker", "outsider", "t2",
                        link_token="tok1234567890123")
        self.assertTrue(copy_["restricted"])
        for scope in ("team", "link"):
            with self.assertRaises(ValueError):
                g.share("t2", "outsider", scope,
                        link_token="other-token-123456")
        # Invited must be team members; invited remix is restricted.
        with self.assertRaises(ValueError):
            g.share("tracker", "partner-a", "invited", invited=["outsider"])
        g.share("tracker", "partner-a", "invited", invited=["partner-b"])
        self.assertTrue(g.remix("tracker", "partner-b", "t3")["restricted"])
        with self.assertRaises(ValueError):
            g.share("t3", "partner-b", "team")

    def test_sideways_downgrade_no_featured_resurrection(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        g.set_show_on_explore("tracker", "partner-a", True)
        g.set_featured("tracker", "owner", True)
        g.share("tracker", "partner-a", "link",
                link_token="tok1234567890123")
        g.share("tracker", "partner-a", "team")
        self.assertEqual(g.gallery("partner-b"), [])  # fresh toggle needed

    def test_ranking_not_self_or_repeat_inflated(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        with self.assertRaises(ValueError):  # not shown yet
            g.record("tracker", "partner-b", "heart")
        g.set_show_on_explore("tracker", "partner-a", True)
        with self.assertRaises(ValueError):  # self-heart
            g.record("tracker", "partner-a", "heart")
        for _ in range(5):
            g.record("tracker", "partner-b", "heart")
            g.record("tracker", "partner-b", "view")
        item = g._items["tracker"]
        self.assertEqual((item.hearts, item.views), (1, 1))
        for i in range(3):  # self-remixes do not count
            g.remix("tracker", "partner-a", f"self-{i}")
        g.remix("tracker", "partner-b", "fork-1")
        g.remix("tracker", "partner-b", "fork-2")  # repeat remixer
        self.assertEqual(item.remixes, 1)

    def test_moderation_sticks_and_reports_are_gated(self):
        g = gallery()
        with self.assertRaises(ValueError):  # outsider, private item
            g.report("tracker", "outsider", "spam")
        g.share("tracker", "partner-a", "team")
        g.set_show_on_explore("tracker", "partner-a", True)
        with self.assertRaises(ValueError):  # PII in reason
            g.report("tracker", "partner-b", "mail a@example.com")
        g.report("tracker", "partner-b", "spam")
        with self.assertRaises(ValueError):  # one report per reporter
            g.report("tracker", "partner-b", "spam again")
        g.remove_from_gallery("tracker", "owner")
        with self.assertRaises(ValueError):  # owner cannot just re-show
            g.set_show_on_explore("tracker", "partner-a", True)
        with self.assertRaises(ValueError):  # nor others remix it
            g.remix("tracker", "partner-b", "t2")
        g.clear_moderation("tracker", "owner")
        g.set_show_on_explore("tracker", "partner-a", True)
        self.assertEqual([i["id"] for i in g.gallery("partner-b")],
                         ["tracker"])
        # Three distinct reports auto-hide.
        for who in ("partner-a", "partner-b", "partner-c"):
            g.report("tracker", who, "bad")
        self.assertEqual(g.gallery("partner-b"), [])
        self.assertTrue(g._items["tracker"].moderated)

    def test_live_alias_cut_and_revocation_severs_forks(self):
        data = {"n": 1}
        g = ExploreGallery(admins={"owner"}, members=MEMBERS)
        g.add("live", "Live", "partner-a", data_mode="live",
              saved_data=data)
        data["n"] = "token: abcdefgh12345678"  # caller alias must not leak
        g.share("live", "partner-a", "team")
        self.assertEqual(g._items["live"].saved_data, {"n": 1})
        g.remix("live", "partner-b", "live-2")
        g._items["live"].saved_data["n"] = 2
        self.assertEqual(g._items["live-2"].saved_data["n"], 2)  # live
        g.share("live", "partner-a", "private")  # revocation severs
        g._items["live"].saved_data["n"] = 99
        fork = g._items["live-2"]
        self.assertEqual((fork.saved_data["n"], fork.data_mode), (2, "fork"))
        # Divergence hides a withdrawn source's version activity.
        g.bump_version("live", "partner-a")
        div = g.divergence("live-2", "partner-b")
        self.assertEqual((div["behind_source"], div["source_version"]),
                         (False, None))

    def test_scan_normalization_and_pii_kinds(self):
        for label in ("tok\u200ben: abcdefgh12345678",
                      "+254 712 345 678", "0712 345 678",
                      "4111 1111 1111 1111", "123-45-6789",
                      "a @ example.com"):
            g = ExploreGallery(members=MEMBERS)
            g.add("x", "X", "partner-a", labels=[label])
            self.assertFalse(g.safety_check("x", "partner-a")["ok"], label)
        # A failing check echoes no declared fields.
        g = ExploreGallery(members=MEMBERS)
        g.add("x", "X", "partner-a", asks=["token: abcdefgh12345678"])
        check = g.safety_check("x", "partner-a")
        self.assertEqual(check["asks_declared_unverified"], [])
        self.assertNotIn("abcdefgh12345678", str(check))

    def test_gallery_and_feature_rescan_after_mutation(self):
        g = ExploreGallery(admins={"owner"}, members=MEMBERS)
        g.add("live", "Live", "partner-a", data_mode="live",
              saved_data={"n": 1})
        g.share("live", "partner-a", "team")
        g.set_show_on_explore("live", "partner-a", True)
        g._items["live"].saved_data["x"] = "a@example.com"
        self.assertEqual(g.gallery("partner-b"), [])
        with self.assertRaises(ValueError):
            g.set_featured("live", "owner", True)
        with self.assertRaises(ValueError):
            g.bump_version("live", "partner-a")

    def test_remix_scans_only_what_it_copies(self):
        g = gallery()
        g.share("tracker", "partner-a", "team")
        # Comments/uploads never copy, so they cannot block a remix.
        g._items["tracker"].comments = ["a@example.com"]
        g._items["tracker"].uploads = ["token: abcdefgh12345678"]
        self.assertEqual(g.remix("tracker", "partner-b", "t2")["id"], "t2")
        # Private/secret saved data does not copy or block either.
        g.add("sec", "Sec", "partner-a", data_class="secret",
              saved_data={"k": "token: abcdefgh12345678"})
        # (share itself still scans everything and blocks)
        with self.assertRaises(ValueError):
            g.share("sec", "partner-a", "team")


if __name__ == "__main__":
    unittest.main()
