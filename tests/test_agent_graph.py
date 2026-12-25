import unittest

from kevoroom.agent_graph import dashboard, validate_customization, \
    validate_graph

NODES = [
    {"id": "kevo", "label": "Kevo", "kind": "agent", "status": "working",
     "updated_at": 1000},
    {"id": "brain", "label": "Local brain", "kind": "model",
     "status": "idle", "endpoint": "127.0.0.1:11434"},
    {"id": "mem", "label": "Memory", "kind": "memory", "status": "done"},
    {"id": "build", "label": "Build", "kind": "process",
     "status": "blocked"},
]
EDGES = [{"source": "kevo", "target": "brain", "kind": "uses"},
         {"source": "kevo", "target": "mem", "kind": "remembers"},
         {"source": "kevo", "target": "build", "kind": "runs"}]


class AgentGraph(unittest.TestCase):
    def test_dashboard_payload(self):
        d = dashboard(NODES, EDGES, now=1100)
        self.assertEqual(d["counts"]["working"], 1)
        self.assertEqual(d["attention"], ["build"])
        self.assertTrue(d["local_first"])
        self.assertEqual(d["remote_nodes"], [])
        self.assertTrue(all(0 <= n["x"] <= 1 for n in d["nodes"]))

    def test_stale_working_flagged(self):
        d = dashboard(NODES, EDGES, now=5000)
        self.assertIn("kevo", d["attention"])

    def test_secret_refused(self):
        bad = [dict(NODES[0], detail="api_key=abc")]
        self.assertTrue(validate_graph(bad, []))

    def test_remote_endpoint_needs_user_added(self):
        bad = [dict(NODES[1], endpoint="api.example.com")]
        self.assertTrue(validate_graph(bad, []))
        ok = [dict(NODES[1], endpoint="api.example.com", user_added=True)]
        self.assertEqual(validate_graph(ok, []), [])

    def test_customization_safety_floor(self):
        self.assertTrue(validate_customization(
            {"confirm_destructive": False}))
        self.assertTrue(validate_customization({"refresh_s": 1}))
        d = dashboard(NODES, EDGES, {"theme": "parchment",
                                     "layout": "list", "motion": "none"})
        self.assertEqual(d["layout"], "list")
        self.assertTrue(d["confirm_destructive"])


if __name__ == "__main__":
    unittest.main()


class ReviewBlockers(unittest.TestCase):
    def test_secret_formats_refused(self):
        for v in ("ghp_"+"a"*20, "AKIA"+"A"*16, "xoxb-123",
                  "-----BEGIN "+"PRIVATE KEY-----", "api key: abc",
                  "eyJ"+"a"*12+"."+"b"*12+".sig", "sk_"+"live_"+"a"*10, "AI"+"za"+"a"*12, "gl"+"pat-"+"a"*10, "hf_"+"a"*12):
            self.assertTrue(validate_graph(
                [dict(NODES[0], detail=v)], []), v)

    def test_task_id_not_secret(self):
        self.assertEqual(validate_graph(
            [dict(NODES[0], id="task-1")], []), [])

    def test_localhost_lookalikes_refused(self):
        for ep in ("localhost.evil.com", "127.0.0.1@evil.com"):
            self.assertTrue(validate_graph(
                [dict(NODES[1], endpoint=ep)], []), ep)
        self.assertTrue(validate_graph([dict(
            NODES[1], endpoint="api.example.com", user_added="false")], []))

    def test_palette_and_refresh_guards(self):
        self.assertTrue(validate_customization({"palette": {"bg": "#000000"}}))
        self.assertTrue(validate_customization({"refresh_s": float("nan")}))
        self.assertTrue(validate_customization({"theme": "bogus"}))


class HardeningFollowUp(unittest.TestCase):
    def test_palette_case_insensitive_contrast(self):
        base = {"bg": "#FFFFFF", "panel": "#000000", "ink": "#111111",
                "accent": "#222222", "alert": "#333333"}
        self.assertTrue(validate_customization(
            {"palette": dict(base, ink="#ffffff")}))
        self.assertTrue(validate_customization(
            {"palette": dict(base, alert="#FfFfFf")}))
        self.assertEqual(validate_customization({"palette": base}), [])
        self.assertTrue(validate_customization(
            {"palette": dict(base, bg=0xFFFFFF)}))

    def test_palette_not_aliased_and_normalized(self):
        from kevoroom.agent_graph import THEMES
        before = dict(THEMES["common_table"])
        d = dashboard(NODES, EDGES)
        d["palette"]["bg"] = "#000000"
        self.assertEqual(THEMES["common_table"], before)
        pal = {"bg": "#AABBCC", "panel": "#000000", "ink": "#111111",
               "accent": "#222222", "alert": "#333333"}
        d = dashboard(NODES, EDGES, {"palette": pal})
        self.assertEqual(d["palette"]["bg"], "#aabbcc")
        d["palette"]["bg"] = "#000000"
        self.assertEqual(pal["bg"], "#AABBCC")

    def test_empty_id_or_label_refused(self):
        for node in (dict(NODES[0], id=""), dict(NODES[0], id="  "),
                     dict(NODES[0], label=""), dict(NODES[0], label=" \t")):
            self.assertTrue(validate_graph([node], []), node)

    def test_ordinary_words_not_secrets(self):
        for label in ("Token budget", "Password manager", "Secret sauce",
                      "Bearer authentication", "API key rotation",
                      "Secretary notes", "my token is ready"):
            self.assertEqual(validate_graph(
                [dict(NODES[0], label=label)], []), [], label)
        self.assertEqual(validate_graph(
            [dict(NODES[0], token_budget=5000)], []), [])

    def test_secret_assignments_and_fields_refused(self):
        for v in ("token=" + "abc123", "password is " + "hunter2",
                  "client_secret: " + "xyz", "bearer " + "abc12345xyz"):
            self.assertTrue(validate_graph(
                [dict(NODES[0], detail=v)], []), v)
        self.assertTrue(validate_graph(
            [dict(NODES[0], **{"token": "abc"})], []))

    def test_more_secret_prefixes_refused(self):
        for v in ("npm_" + "a" * 20, "gho_" + "a" * 20,
                  "xapp-" + "1-" + "a" * 10, "whsec_" + "a" * 20,
                  "gsk_" + "a" * 20, "xai-" + "a" * 20,
                  "sbp_" + "a" * 20, "shpat_" + "a" * 20,
                  "ASIA" + "A" * 16, "SG." + "a" * 12 + "." + "b" * 12,
                  "rk_" + "live_" + "a" * 10,
                  "https://user:" + "pass123" + "@example.com"):
            self.assertTrue(validate_graph(
                [dict(NODES[0], detail=v)], []), v)
        self.assertEqual(validate_graph([dict(
            NODES[1], endpoint="https://example.com",
            user_added=True)], []), [])

    def test_malformed_types_reported_not_raised(self):
        for nodes in (123, {"a": 1}, "ab", None, []):
            self.assertTrue(validate_graph(nodes, []), nodes)
        for edges in (123, "ab", {"a": 1}):
            self.assertTrue(validate_graph(NODES, edges), edges)
        self.assertTrue(validate_graph([dict(NODES[0], kind=[])], []))
        self.assertTrue(validate_graph([dict(NODES[0], status={})], []))
        self.assertTrue(validate_graph(
            NODES, [{"source": [], "target": "kevo", "kind": []}]))
        self.assertTrue(validate_graph(
            [dict(NODES[0], endpoint=["127.0.0.1"])], []))
        self.assertTrue(validate_graph(
            [dict(NODES[0], endpoint="http://[::1")], []))
        for key in ("theme", "layout", "density", "motion"):
            self.assertTrue(validate_customization({key: []}), key)
        for refresh in (10 ** 400, float("inf"), True, "15"):
            self.assertTrue(validate_customization(
                {"refresh_s": refresh}), refresh)

    def test_nonserializable_and_circular_nodes(self):
        self.assertEqual(validate_graph(
            [dict(NODES[0], detail={1, 2})], []), [])
        node = dict(NODES[0])
        node["self"] = node
        self.assertEqual(validate_graph([node], []), [])
        node["detail"] = "ghp_" + "a" * 20
        self.assertTrue(validate_graph([node], []))
        deep = current = []
        for _ in range(200):
            nxt = []
            current.append(nxt)
            current = nxt
        self.assertTrue(validate_graph(
            [dict(NODES[0], detail=deep)], []))

    def test_confirm_destructive_any_non_true_refused(self):
        for v in (False, 0, "false", None):
            self.assertTrue(validate_customization(
                {"confirm_destructive": v}), v)
        self.assertEqual(validate_customization(
            {"confirm_destructive": True}), [])
        self.assertTrue(dashboard(NODES, EDGES)["confirm_destructive"])

    def test_dashboard_malformed_now_and_updated_at(self):
        for now in ("x", True, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                dashboard(NODES, EDGES, now=now)
        for updated in (True, "1", float("nan"), 10 ** 400):
            d = dashboard([dict(NODES[0], updated_at=updated)], [],
                          now=10 ** 9)
            self.assertEqual(d["nodes"][0]["status"], "working")


class ReviewRound2Secrets(unittest.TestCase):
    def test_bearer_letters_only_refused(self):
        self.assertTrue(validate_graph(
            [dict(NODES[0], label="Bearer " + "abcdefghij")], []))
        for label in ("Bearer authentication", "Bearer bonds"):
            self.assertEqual(validate_graph(
                [dict(NODES[0], label=label)], []), [], label)

    def test_space_separated_digit_values_refused(self):
        for v in ("password " + "hunter2", "token " + "abc123def456",
                  "api key " + "abc123", "pwd " + "hunter2"):
            self.assertTrue(validate_graph(
                [dict(NODES[0], label=v)], []), v)
        for label in ("Token budget", "Password manager",
                      "token budget 5000", "Auth 2.0 flow",
                      "secret is sauce", "password: required"):
            self.assertEqual(validate_graph(
                [dict(NODES[0], label=label)], []), [], label)

    def test_more_credential_names_refused(self):
        for v in ("pwd=" + "xyz", "auth: " + "xyz",
                  "credential: " + "xyz", "x-api-key: " + "xyz"):
            self.assertTrue(validate_graph(
                [dict(NODES[0], label=v)], []), v)
        for key in ("x-api-key", "auth", "pwd", "credential",
                    "credentials"):
            self.assertTrue(validate_graph(
                [dict(NODES[0], **{key: "abc"})], []), key)

    def test_credential_fields_any_value_refused(self):
        for key, value in (("token", 123), ("password", ["x"]),
                           ("secret", b"x"), ("token", 0)):
            self.assertTrue(validate_graph(
                [dict(NODES[0], **{key: value})], []), key)
        for key, value in (("token", None), ("password", "")):
            self.assertEqual(validate_graph(
                [dict(NODES[0], **{key: value})], []), [], key)
