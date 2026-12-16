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
