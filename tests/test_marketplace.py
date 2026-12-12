import copy, unittest
from kevoroom.core import Room
from kevoroom.marketplace import generate_signing_key, sign_manifest
from kevoroom.server import dispatch

def manifest(key, slug="spanish-drill", kind="skill", version="1.0.0",
             scopes=("read", "post"), payload=None, **extra):
    payloads = {
        "skill": {"instructions": "Drill phrases, original content only."},
        "bot_role": {"role": "Spanish bot", "prompt": "Teach real Spanish."},
        "room_template": {"room_name": "Spanish", "visibility": "invite-only"},
        "adapter": {"partner": "grok", "adapter_version": "1.0.0",
                    "api_versions": ["1"]},
        "automation_recipe": {"trigger": "pr_merged", "action": "queue_task"},
    }
    m = {"slug": slug, "name": slug.replace("-", " ").title(), "kind": kind,
         "version": version, "description": f"A private {kind}.",
         "scopes": list(scopes), "payload": payload or payloads[kind], **extra}
    return sign_manifest(m, key["private_key"])

class Marketplace(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("Kelvin", "owner")
        self.actor = self.room.auth(self.owner["token"])
        self.agent = self.room.register_agent("Grok")
        self.agent_actor = self.room.auth(self.agent["token"])
        self.key = generate_signing_key()

    def publish(self, **kw):
        return self.room.marketplace_publish(self.actor, manifest(self.key, **kw))

    def test_all_kinds_publish_search_install(self):
        for i, kind in enumerate(("skill", "bot_role", "room_template",
                                  "adapter", "automation_recipe")):
            out = self.publish(slug=f"item-{i}", kind=kind)
            self.assertTrue(out["signature_verified"])
        self.assertEqual(len(self.room.marketplace_search(self.actor)), 5)
        self.assertEqual(len(self.room.marketplace_search(
            self.actor, kind="adapter")), 1)
        self.assertEqual(len(self.room.marketplace_search(
            self.actor, query="item-2")), 1)
        self.assertEqual(self.room.marketplace_search(
            self.actor, query="nope"), [])

    def test_owner_only_everywhere(self):
        self.publish()
        for call in (lambda: self.room.marketplace_search(self.agent_actor),
                     lambda: self.room.marketplace_preview(self.agent_actor, "spanish-drill"),
                     lambda: self.room.marketplace_install(self.agent_actor, "spanish-drill", approve=True),
                     lambda: self.room.marketplace_publish(
                         self.agent_actor, manifest(self.key, slug="other-item")),
                     lambda: self.room.marketplace_installed(self.agent_actor)):
            with self.assertRaises(PermissionError):
                call()

    def test_signature_tamper_and_wrong_key_rejected(self):
        good = manifest(self.key)
        tampered = copy.deepcopy(good)
        tampered["scopes"] = ["read", "post", "claim"]
        with self.assertRaises(ValueError):
            self.room.marketplace_publish(self.actor, tampered)
        other = generate_signing_key()
        forged = manifest(self.key)
        forged["signer_public_key"] = other["public_key"]
        with self.assertRaises(ValueError):
            self.room.marketplace_publish(self.actor, forged)
        unsigned = manifest(self.key); del unsigned["signature"]
        with self.assertRaises(ValueError):
            self.room.marketplace_publish(self.actor, unsigned)

    def test_no_paid_no_public_no_forbidden_scopes(self):
        for extra in ({"price": 5},):
            with self.assertRaises(ValueError):
                manifest(self.key, **extra) and self.room.marketplace_publish(
                    self.actor, manifest(self.key, **extra))
        with self.assertRaises(ValueError):
            self.publish(payload={"instructions": "x", "price_cents": 100})
        with self.assertRaises(ValueError):
            self.publish(kind="room_template",
                         payload={"room_name": "x", "visibility": "public-join"})
        for scope in ("merge", "approve", "spend", "release", "admin"):
            with self.assertRaises(ValueError):
                self.publish(scopes=("read", scope))
        with self.assertRaises(ValueError):
            self.publish(kind="automation_recipe",
                         payload={"trigger": "pr_merged", "action": "merge"})

    def test_secret_in_payload_blocked(self):
        with self.assertRaises(ValueError):
            self.publish(payload={"instructions": "use ghp_" + "a" * 30})

    def test_version_immutable_and_kind_fixed(self):
        self.publish()
        again = self.publish()
        self.assertTrue(again["already_published"])
        with self.assertRaises(ValueError):
            self.publish(scopes=("read",))
        with self.assertRaises(ValueError):
            self.publish(kind="bot_role", version="2.0.0")

    def test_install_needs_approval_and_diff_is_honest(self):
        self.publish()
        preview = self.room.marketplace_preview(self.actor, "spanish-drill")
        self.assertEqual(preview["scopes_added"], ["post", "read"])
        self.assertIsNone(preview["from_version"])
        with self.assertRaises(PermissionError):
            self.room.marketplace_install(self.actor, "spanish-drill")
        out = self.room.marketplace_install(
            self.actor, "spanish-drill", version="1.0.0", approve=True)
        self.assertTrue(out["installed"])
        self.publish(version="1.1.0", scopes=("read", "claim"))
        preview = self.room.marketplace_preview(self.actor, "spanish-drill")
        self.assertEqual(preview["from_version"], "1.0.0")
        self.assertEqual(preview["to_version"], "1.1.0")
        self.assertEqual(preview["scopes_added"], ["claim"])
        self.assertEqual(preview["scopes_removed"], ["post"])
        self.assertFalse(preview["signer_changed"])

    def test_signer_change_flagged_in_diff(self):
        self.publish()
        self.room.marketplace_install(self.actor, "spanish-drill", version="1.0.0", approve=True)
        other = generate_signing_key()
        self.room.marketplace_publish(
            self.actor, manifest(other, version="2.0.0"))
        preview = self.room.marketplace_preview(self.actor, "spanish-drill")
        self.assertTrue(preview["signer_changed"])

    def test_sandbox_scope_gate(self):
        self.publish(scopes=("read",))
        with self.assertRaises(PermissionError):
            self.room.marketplace_require_scope("spanish-drill", "read")
        self.room.marketplace_install(self.actor, "spanish-drill", version="1.0.0", approve=True)
        self.assertTrue(self.room.marketplace_require_scope(
            "spanish-drill", "read")["ok"])
        with self.assertRaises(PermissionError):
            self.room.marketplace_require_scope("spanish-drill", "claim")
        with self.assertRaises(PermissionError):
            self.room.marketplace_require_scope("spanish-drill", "merge")

    def test_rollback_and_uninstall(self):
        self.publish()
        self.room.marketplace_install(self.actor, "spanish-drill", version="1.0.0", approve=True)
        self.publish(version="1.1.0", scopes=("read", "claim"))
        self.room.marketplace_install(self.actor, "spanish-drill", version="1.1.0", approve=True)
        with self.assertRaises(PermissionError):
            self.room.marketplace_rollback(self.actor, "spanish-drill", version="1.0.0")
        with self.assertRaises(ValueError):  # rollback must pin previewed version
            self.room.marketplace_rollback(self.actor, "spanish-drill", approve=True)
        out = self.room.marketplace_rollback(
            self.actor, "spanish-drill", version="1.0.0", approve=True)
        self.assertEqual(out["to_version"], "1.0.0")
        with self.assertRaises(PermissionError):
            self.room.marketplace_require_scope("spanish-drill", "claim")
        with self.assertRaises(PermissionError):
            self.room.marketplace_uninstall(self.actor, "spanish-drill")
        out = self.room.marketplace_uninstall(
            self.actor, "spanish-drill", approve=True)
        self.assertTrue(out["uninstalled"])
        with self.assertRaises(PermissionError):
            self.room.marketplace_require_scope("spanish-drill", "read")
        found = self.room.marketplace_search(self.actor)
        self.assertIsNone(found[0]["installed_version"])
        # reinstall after uninstall works
        self.room.marketplace_install(self.actor, "spanish-drill",
                                      version="1.1.0", approve=True)
        self.assertTrue(self.room.marketplace_require_scope(
            "spanish-drill", "claim")["ok"])

    def test_emergency_stop_blocks_install(self):
        self.publish()
        self.room.set_pause(self.actor, "global", paused=True)
        with self.assertRaises(PermissionError):
            self.room.marketplace_install(
                self.actor, "spanish-drill", approve=True)

    def test_review_blockers(self):
        # smuggled paid/public/secret payload fields rejected
        for payload in ({"instructions": "x", "visibility": "Public"},
                        {"instructions": "x", "pricing": {"amount": 5}},
                        {"instructions": "x", "api_key": "supersecretvalue123"},
                        {"instructions": "x", "extra_field": "y"}):
            with self.assertRaises(ValueError):
                self.publish(payload=payload)
        # install must pin the previewed version (no latest-swap escalation)
        self.publish()
        with self.assertRaises(ValueError):
            self.room.marketplace_install(self.actor, "spanish-drill", approve=True)
        self.room.marketplace_install(self.actor, "spanish-drill",
                                      version="1.0.0", approve=True)
        self.publish(version="1.1.0", scopes=("read", "claim"))
        self.room.marketplace_install(self.actor, "spanish-drill",
                                      version="1.1.0", approve=True)
        # same-version reinstall preserves rollback target
        out = self.room.marketplace_install(self.actor, "spanish-drill",
                                            version="1.1.0", approve=True)
        self.assertTrue(out["already_installed"])
        out = self.room.marketplace_rollback(self.actor, "spanish-drill",
                                             version="1.0.0", approve=True)
        self.assertEqual(out["to_version"], "1.0.0")
        # sandbox gate respects emergency stop
        self.room.set_pause(self.actor, "global", paused=True)
        with self.assertRaises(PermissionError):
            self.room.marketplace_require_scope("spanish-drill", "read")

    def test_review_round2_blockers(self):
        # nested-object smuggling via allowed fields rejected
        for kind, payload in (
                ("adapter", {"partner": "grok", "adapter_version": "1.0.0",
                             "api_versions": ["1"],
                             "capabilities": [{"cost": 999, "is_public": True}]}),
                ("bot_role", {"role": "r", "prompt": "p",
                              "lane": {"billing": {"amount": 5}}}),
                ("skill", {"instructions": {"cost": 5, "is_public": True}}),
                ("room_template", {"room_name": "x",
                                   "description": {"fee": 5}})):
            with self.assertRaises(ValueError):
                self.publish(slug=f"bad-{kind}", kind=kind, payload=payload)
        # signer laundering via intermediate version still flagged
        self.publish()
        other = generate_signing_key()
        self.room.marketplace_publish(self.actor, manifest(other, version="1.1.0"))
        self.room.marketplace_publish(self.actor, manifest(other, version="1.2.0"))
        preview = self.room.marketplace_preview(self.actor, "spanish-drill",
                                                version="1.2.0")
        self.assertTrue(preview["signer_changed"])
        # backdated version cannot launder the signer change either
        self.room.marketplace_publish(self.actor, manifest(other, version="0.9.0"))
        preview = self.room.marketplace_preview(self.actor, "spanish-drill",
                                                version="1.2.0")
        self.assertTrue(preview["signer_changed"])
        # uninstall -> reinstall same version keeps rollback target
        self.room.marketplace_install(self.actor, "spanish-drill",
                                      version="1.0.0", approve=True)
        self.room.marketplace_install(self.actor, "spanish-drill",
                                      version="1.1.0", approve=True)
        self.room.marketplace_uninstall(self.actor, "spanish-drill", approve=True)
        self.room.marketplace_install(self.actor, "spanish-drill",
                                      version="1.1.0", approve=True)
        out = self.room.marketplace_rollback(self.actor, "spanish-drill",
                                             version="1.0.0", approve=True)
        self.assertEqual(out["to_version"], "1.0.0")

    def test_dispatch_and_export(self):
        token = self.owner["token"]
        out = dispatch(self.room, token, "marketplace_publish",
                       {"manifest": manifest(self.key)})
        self.assertTrue(out["signature_verified"])
        out = dispatch(self.room, token, "validate_marketplace_manifest",
                       manifest(self.key, slug="second-item"))
        self.assertTrue(out["signature_verified"])
        dispatch(self.room, token, "marketplace_install",
                 {"slug": "spanish-drill", "version": "1.0.0", "approve": True})
        exported = self.room.export(self.actor)
        self.assertEqual(len(exported["catalogue_versions"]), 1)
        self.assertEqual(len(exported["catalogue_installs"]), 1)
        self.assertTrue(exported["catalogue_history"])
        with self.assertRaises(PermissionError):
            dispatch(self.room, self.agent["token"], "marketplace_search", {})

if __name__ == "__main__":
    unittest.main()
