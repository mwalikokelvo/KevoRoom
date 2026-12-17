import unittest

from kevoroom.foldmap import (PRIMITIVES, estimate_tokens, fold_map,
                              runner_config, simulate, unfold)

SRC = {
    "kevoroom/a.py": '"""Alpha module."""\nimport json\nfrom .core import Room\n\n'
                     'def run(room, x=1):\n    """Run it."""\n    return x\n\n'
                     'def _hidden():\n    pass\n\n'
                     'class Box:\n    def open(self):\n        pass\n',
    "kevoroom/b.py": '"""Beta."""\n\ndef go():\n    pass\n',
}


class FoldMap(unittest.TestCase):
    def test_level0_interface_no_bodies_or_defaults(self):
        r = fold_map(SRC, 2000)
        self.assertEqual(r["level"], 0)
        self.assertIn("run(room, x)", r["map"])
        self.assertNotIn("return x", r["map"])
        self.assertNotIn("x=1", r["map"])
        self.assertIn("class Box: open(self)", r["map"])

    def test_budget_folds_harder_and_says_so(self):
        many = {f"m{i:03}.py": '"""' + "word " * 20 + '"""\n' +
                "\n".join(f"def f{j}(a, b, c): pass" for j in range(20))
                for i in range(40)}
        r = fold_map(many, 300)
        self.assertLessEqual(r["estimated_tokens"], 300)
        self.assertGreaterEqual(r["level"], 2)

    def test_tiny_budget_counts_omitted(self):
        r = fold_map({f"module_number_{i:03}.py": "def f(): pass\n"
                      for i in range(60)}, 50)
        self.assertGreater(r["omitted_modules"], 0)
        self.assertIn("omitted", r["map"])
        self.assertLessEqual(r["estimated_tokens"], 60)

    def test_unfold_one_and_unknown_refused(self):
        self.assertIn("_hidden()", unfold(SRC, "kevoroom/a.py"))
        with self.assertRaises(ValueError):
            unfold(SRC, "nope.py")

    def test_secret_docstring_redacted_and_syntax_error_honest(self):
        r = fold_map({"x.py": '"""api_key = abcdefghij"""\ndef f(): pass\n',
                      "y.py": "def broken(:\n"}, 2000)
        self.assertIn("[redacted]", r["map"])
        self.assertIn("syntax error", r["map"])

    def test_unsafe_path_refused(self):
        with self.assertRaises(ValueError):
            fold_map({"../evil.py": "def f(): pass\n"})


def graph():
    nodes = [{"id": "in", "kind": "trigger"},
             {"id": "pick", "kind": "transform", "op": "pick",
              "config": {"key": "title"}},
             {"id": "ask", "kind": "human"},
             {"id": "ship", "kind": "queue_task", "action": "merge"}]
    edges = [{"from": "in", "to": "pick"}, {"from": "pick", "to": "ask"},
             {"from": "ask", "to": "ship"}]
    return nodes, edges


class Simulate(unittest.TestCase):
    def test_approval_parks_and_downstream_skips(self):
        nodes, edges = graph()
        r = simulate(nodes, edges, {"title": "Hello"})
        st = {j["node"]: j["status"] for j in r["journal"]}
        self.assertEqual(st, {"in": "done", "pick": "done",
                              "ask": "parked", "ship": "skipped"})
        self.assertFalse(r["executed_for_real"])

    def test_consequential_action_parks_even_if_claimed_none(self):
        r = simulate([{"id": "m", "kind": "queue_task", "action": "release",
                       "approval": "none"}], [], {})
        self.assertEqual(r["parked"], ["m"])

    def test_credentials_refused_anywhere(self):
        nodes, edges = graph()
        with self.assertRaises(ValueError):
            simulate(nodes, edges, {"nested": {"api_key": "x"}})
        with self.assertRaises(ValueError):
            simulate([{"id": "t", "kind": "transform", "op": "constant",
                       "config": {"token": "x"}}], [], {})

    def test_cycle_and_unknown_wire_refused_before_running(self):
        two = [{"id": "a", "kind": "digest"}, {"id": "b", "kind": "digest"}]
        with self.assertRaises(ValueError):
            simulate(two, [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}], {})
        with self.assertRaises(ValueError):
            simulate(two, [{"from": "a", "to": "ghost"}], {})

    def test_bad_test_data_is_error_not_guess(self):
        r = simulate([{"id": "p", "kind": "transform", "op": "pick",
                       "config": {"key": "missing"}}], [], {})
        self.assertEqual(r["journal"][0]["status"], "error")

    def test_runner_config_dry_only_and_catalogue(self):
        self.assertEqual(runner_config()["credentials"], "none")
        with self.assertRaises(ValueError):
            simulate([{"id": "a", "kind": "digest"}], [], {},
                     config={"mode": "real", "credentials": "none",
                             "max_nodes": 9, "max_steps": 9})
        self.assertEqual(PRIMITIVES["human"]["approval"], "human")
        self.assertEqual(PRIMITIVES["model"]["approval"], "spend")


# Fake secrets, assembled so no scanner mistakes them for real ones.
GH = "ghp_" + "A1" * 12
FAKES = ["token: abc123xyz", "auth=abc123xyz", "credential: abc123",
         "api key = abc123xyz", "session_id: abc123",
         "sk_" + "live_" + "A1" * 10, "rk_" + "live_" + "A1" * 10,
         "glpat-" + "A1" * 10, "hf_" + "A1" * 10, "AIza" + "A1" * 12,
         "https://user:hunter2@example.com/x",
         "https://example.com/x?token=abc123xyz",
         "eyJ" + "a1" * 8 + "." + "b2" * 8 + "." + "c3" * 8,
         "A1b2" * 10, "Bearer " + "a1" * 12, GH,
         "postgres://db.example.com/app"]


def digest(**kw):
    return dict({"id": "a", "kind": "digest"}, **kw)


class Blockers(unittest.TestCase):
    def test_approval_floor_never_lowered_only_raised(self):
        for kind, meta in PRIMITIVES.items():
            if meta["approval"] == "none":
                continue
            r = simulate([{"id": "n", "kind": kind, "approval": "none"}], [], {})
            self.assertEqual(r["parked"], ["n"], kind)
            self.assertEqual(r["journal"][0]["approval"], meta["approval"], kind)
        r = simulate([{"id": "n", "kind": "model", "approval": "human"}], [], {})
        self.assertEqual(r["journal"][0]["approval"], "spend")
        r = simulate([digest(approval="spend")], [], {})
        self.assertEqual(r["parked"], ["a"])  # caller may raise

    def test_queue_task_parks_by_default(self):
        self.assertEqual(PRIMITIVES["queue_task"]["approval"], "write")
        self.assertEqual(simulate([{"id": "q", "kind": "queue_task"}], [],
                                  {})["parked"], ["q"])

    def test_unlisted_actions_park_safe_ones_run(self):
        for action in ("merge", " Merge ", "DELETE", "sync", "email",
                       "queue", "export", "read only", "frobnicate",
                       "transfer", "invite"):
            r = simulate([digest(action=action)], [], {})
            self.assertEqual(r["parked"], ["a"], action)
        for action in ("", "read", " READ ", "Digest", "preview", "count"):
            r = simulate([digest(action=action)], [], {})
            self.assertEqual(r["journal"][0]["status"], "done", action)

    def test_secret_shapes_redacted_and_claim_honest(self):
        for fake in FAKES:
            r = fold_map({"x.py": f'"""{fake}"""\ndef f(): pass\n'}, 2000)
            self.assertNotIn(fake, r["map"], fake)
            self.assertIn("[redacted]", r["map"], fake)
        self.assertIn("secret-like text redacted, not a guarantee", r["note"])
        self.assertIn("estimate", r["note"])

    def test_every_rendered_field_redacted(self):
        name = "sk_" + "live_" + "A1" * 8
        src = (f"import {GH}\n"
               f"def {name}(): pass\n"
               f"def g({'hf_' + 'A1' * 8}): pass\n"
               f"class C:\n    def {name}(self): pass\n")
        r = fold_map({GH + ".py": src}, 2000)
        for leak in (GH, name, "hf_"):
            self.assertNotIn(leak, r["map"])
        self.assertGreaterEqual(r["map"].count("[redacted]"), 4)

    def test_credential_refusal_reaches_everywhere(self):
        bad_data = [{"x": GH.encode()}, {"x": {GH}}, {"x": (GH,)},
                    {"to\u200bken": "x"}, {"x": "gh\u200bp_" + "A1" * 8},
                    {"x": "postgres://db.example.com/app"},
                    {"auth": "x"}, {"session": "x"}, {"dsn": "x"},
                    {"session_id": "x"}, {"apiKey": "x"},
                    {"Authorization": "x"}, {"key": "title"},
                    {GH: "x"}, {"x": b"token=abc123"}]
        for data in bad_data:
            with self.assertRaises(ValueError, msg=repr(data)):
                simulate([digest()], [], data)
        with self.assertRaises(ValueError):  # node id
            simulate([{"id": GH, "kind": "digest"}], [], {})
        with self.assertRaises(ValueError):  # action
            simulate([digest(action="token=abc123xyz")], [], {})
        two = [digest(), {"id": "b", "kind": "digest"}]
        with self.assertRaises(ValueError):  # edge field
            simulate(two, [{"from": "a", "to": "b", "note": GH}], {})
        # innocent words are not credential keys
        r = simulate([digest()], [], {"author": "x", "monkey": 1})
        self.assertEqual(r["journal"][0]["status"], "done")

    def test_pick_config_key_is_structural_only(self):
        pick = {"id": "p", "kind": "transform", "op": "pick",
                "config": {"key": "title"}}
        r = simulate([pick], [], {"title": "Hello"})
        self.assertEqual(r["journal"][0]["output"], "Hello")
        for cfg in ({"key": "api_key"}, {"key": "session_id"}, {"key": GH}):
            with self.assertRaises(ValueError):
                simulate([dict(pick, config=cfg)], [], {})
        with self.assertRaises(ValueError):  # nested, not structural
            simulate([{"id": "c", "kind": "transform", "op": "constant",
                       "config": {"value": {"key": "x"}}}], [], {})

    def test_config_always_revalidated(self):
        for cfg in ({"max_nodes": 99999}, {"max_nodes": "64"},
                    {"max_nodes": True}, {"max_steps": 0},
                    {"network": "yes"}, {"credentials": "env"},
                    {"shell": True}, "dry_run", 64):
            with self.assertRaises(ValueError, msg=repr(cfg)):
                simulate([digest()], [], {}, config=cfg)
        with self.assertRaises(ValueError):  # revalidated bound is used
            simulate([digest(), {"id": "b", "kind": "digest"}], [], {},
                     config={"max_nodes": 1})

    def test_bounds(self):
        with self.assertRaises(ValueError):
            fold_map({f"m{i}.py": "def f(): pass\n" for i in range(2001)})
        with self.assertRaises(ValueError):
            fold_map({"x.py": "#" * 1_000_001})
        with self.assertRaises(ValueError):
            fold_map({f"m{i}.py": "#" * 900_000 for i in range(9)})
        with self.assertRaises(ValueError):
            fold_map({"a" * 513 + ".py": "def f(): pass\n"})
        with self.assertRaises(ValueError):
            fold_map({"x.py": "\n".join(f"def f{i}(): pass"
                                        for i in range(2001))})
        with self.assertRaises(ValueError):
            simulate([digest(), {"id": "b", "kind": "digest"}],
                     [{"from": "a", "to": "b"}] * 4097, {})
        with self.assertRaises(ValueError):
            simulate([digest()], [], {"x": "y" * 70000})
        with self.assertRaises(ValueError):
            simulate([digest()], [], {"x": list(range(6000))})
        deep = cur = {}
        for _ in range(20):
            cur["x"] = cur = {}
        with self.assertRaises(ValueError):
            simulate([digest()], [], deep)
        for cfg in ({"template": "x " * 1001},
                    {"template": "{value}" * 200}):
            r = simulate([{"id": "t", "kind": "transform", "op": "template",
                           "config": cfg}], [], {"x": "y " * 250})
            self.assertEqual(r["journal"][0]["status"], "error", cfg)

    def test_unfold_budget_and_named_losses(self):
        files = {"x.py": "\n".join(f"def function_number_{i}(a, b): pass"
                                   for i in range(200))}
        text = unfold(files, "x.py", token_budget=100)
        self.assertLessEqual(estimate_tokens(text), 100)
        self.assertIn("truncated", text)
        self.assertEqual(estimate_tokens("x" * 300), 100)  # conservative
        self.assertIn("bodies", fold_map(SRC, 2000)["losses"])
        tiny = fold_map({f"module_number_{i:03}.py": "def f(): pass\n"
                         for i in range(60)}, 50)
        self.assertTrue(any("whole modules" in x for x in tiny["losses"]))
        self.assertIn("symbol names", tiny["losses"])

    def test_malformed_types_are_value_error_not_crash(self):
        for call in (lambda: fold_map(["x.py"]),
                     lambda: fold_map({"x.py": b"def f(): pass"}),
                     lambda: fold_map({"x.py": 3}),
                     lambda: fold_map(SRC, 2000.5),
                     lambda: unfold(SRC, 3),
                     lambda: simulate("nodes", [], {}),
                     lambda: simulate([{"id": 1, "kind": "digest"}], [], {}),
                     lambda: simulate([{"id": "a", "kind": ["digest"]}], [], {}),
                     lambda: simulate([digest(approval=["none"])], [], {}),
                     lambda: simulate([digest(config=[])], [], {}),
                     lambda: simulate([digest(action=3)], [], {}),
                     lambda: simulate([digest()], {"from": "a"}, {}),
                     lambda: simulate([digest()], [{"from": 1, "to": "a"}], {}),
                     lambda: simulate([digest()], [], object())):
            with self.assertRaises(ValueError):
                call()
        r = simulate([{"id": "t", "kind": "transform", "op": ["pick"]}],
                     [], {})
        self.assertEqual(r["journal"][0]["status"], "error")

    def test_multiple_inputs_refused_duplicate_wire_ok(self):
        nodes = [{"id": i, "kind": "digest"} for i in "abc"]
        with self.assertRaises(ValueError):
            simulate(nodes, [{"from": "a", "to": "c"},
                             {"from": "b", "to": "c"}], {})
        r = simulate(nodes[:2], [{"from": "a", "to": "b"}] * 2, {})
        self.assertEqual(len(r["journal"]), 2)

    def test_unsafe_paths(self):
        for path in ("a\\b.py", "C:/x.py", "C:x.py", "a\nb.py", "a\x00.py",
                     "", "~", "~/x.py", "~user/x.py", "a/../b.py", "../b.py",
                     "/abs.py", "a//b.py", "a/", " x.py", "a\x7f.py"):
            with self.assertRaises(ValueError, msg=repr(path)):
                fold_map({path: "def f(): pass\n"})


if __name__ == "__main__":
    unittest.main()
