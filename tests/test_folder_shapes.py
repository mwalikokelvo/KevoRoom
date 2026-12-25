import contextlib
import io
import os
import tempfile
import unittest

from kevoroom.folder_shapes import ShapeReport, classify, main, node_card, render_html


def tree(spec):
    root = tempfile.mkdtemp()
    for rel, body in spec.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
    return root


class FolderShapesTest(unittest.TestCase):
    def test_pipeline(self):
        root = tree({
            "AGENTS.md": "# map\n",
            "01_research/output/findings.md": "x",
            "02_script/output/script.md": "x",
            "03_production/output/final.md": "x",
        })
        r = classify(root)
        self.assertEqual(r.shape, "pipeline")
        self.assertFalse(any("output/" in g for g in r.gaps))

    def test_record_library(self):
        root = tree({"AGENTS.md": "# map\n",
                     "clients/a.md": "status: active",
                     "sessions/s1.md": "status: done",
                     "sources/paper.md": "x"})
        r = classify(root)
        self.assertEqual(r.shape, "record_library")
        self.assertTrue(any("template" in g for g in r.gaps))

    def test_knowledge_bundle(self):
        root = tree({"README.md": "# brand\n", "brand/voice.md": "x",
                     "decks/pitch.pptx": "x", "projects/launch/plan.md": "x"})
        self.assertEqual(classify(root).shape, "knowledge_bundle")

    def test_context_map(self):
        root = tree({"MAP.md": "# map\n", "teams/ops.md": "x",
                     "processes/intake.md": "x", "governance/rules.md": "x",
                     "queue/card.md": "x"})
        r = classify(root)
        self.assertEqual(r.shape, "context_map")
        self.assertTrue(any("node cards" in g for g in r.gaps))

    def test_system_map(self):
        spec = {"AGENTS.md": "# map\n", "ARCHITECTURE.md": "# arch\n"}
        for i in range(12):
            spec[f"src/mod{i}.py"] = "x = 1\n"
            spec[f"tests/test_mod{i}.py"] = "x = 1\n"
        self.assertEqual(classify(tree(spec)).shape, "system_map")

    def test_root_sprawl_gap(self):
        spec = {f"NOTE{i}.md": "x" for i in range(25)}
        spec["AGENTS.md"] = "# map\n"
        r = classify(tree(spec))
        self.assertTrue(any("sprawl" in g for g in r.gaps))

    def test_no_catalog_gap(self):
        r = classify(tree({"clients/a.md": "x"}))
        self.assertTrue(any("no catalog" in g for g in r.gaps))

    def test_node_card(self):
        card = node_card("queue", "context_map", ["study gaps"],
                         ["claim, build, review"], ["evidence verdict"],
                         ["evidence", "registry"])
        for needle in ("# Node: queue", "## In", "## Movement",
                       "## Out", "## Edges", "- evidence"):
            self.assertIn(needle, card)

    def test_context_card_by_structure_not_filename(self):
        root = tree({"MAP.md": "# map", "teams/ops.md": node_card(
            "ops", "context_map", ["input"], ["work"], ["output"], ["next"])})
        self.assertFalse(any("node cards" in g for g in classify(root).gaps))
        for contents in ("# Node: ops\nShape: context_map\n## In\n- one\n",
                         "# Ordinary note\n## In\n## Movement\n## Out\n## Edges\n"):
            with open(os.path.join(root, "teams", "ops.md"), "w") as fh:
                fh.write(contents)
            with open(os.path.join(root, "node-version.txt"), "w") as fh:
                fh.write("version 1")
            self.assertTrue(any("node cards" in g for g in classify(root).gaps))

    def test_system_card_by_structure(self):
        root = tree({"AGENTS.md": "# map", "src/mod.py": "x=1",
                     "src/module.md": node_card("module", "system_map", [], [], [], [])})
        self.assertEqual(classify(root).shape, "system_map")
        self.assertFalse(any("node cards" in g for g in classify(root).gaps))

    def test_record_template_file_evidence(self):
        root = tree({"AGENTS.md": "# map", "clients/a.md": "record",
                     "clients/template.md": "   \n", "templates/example.md": "unrelated"})
        os.makedirs(os.path.join(root, "clients", "templates"))
        self.assertTrue(any("template" in g for g in classify(root).gaps))
        with open(os.path.join(root, "clients", "template.md"), "w") as fh:
            fh.write("# Record template")
        self.assertFalse(any("template" in g for g in classify(root).gaps))
        with open(os.path.join(root, "clients", "template.md"), "w") as fh:
            fh.write("")
        with open(os.path.join(root, "clients", "templates", "example.md"), "w") as fh:
            fh.write("# Record template")
        self.assertFalse(any("template" in g for g in classify(root).gaps))

    def test_catalog_threshold_is_not_exact_count(self):
        for count in (80, 81, 160):
            root = tree({"MAP.md": "line\n" * count})
            gaps = [g for g in classify(root).gaps if "catalog MAP.md" in g]
            self.assertEqual(bool(gaps), count > 80)
            if gaps:
                self.assertIn("exceeds 80 lines", gaps[0])
                self.assertNotIn(f"is {count} lines", gaps[0])

    def test_content_scan_ignores_symlink_and_limits_prefix(self):
        card = node_card("ops", "context_map", [], [], [], [])
        root = tree({"MAP.md": "# map", "teams/card.txt": card,
                     "teams/late.md": "x" * (64 * 1024) + "\n" + card})
        self.assertTrue(any("node cards" in g for g in classify(root).gaps))
        try:
            os.symlink("card.txt", os.path.join(root, "teams", "link.md"))
        except (OSError, NotImplementedError):
            return  # Some platforms prohibit creating symlinks.
        self.assertTrue(any("node cards" in g for g in classify(root).gaps))

    def test_invalid_regular_file_root(self):
        root = tree({"MAP.md": "# map"})
        with self.assertRaises(ValueError):
            classify(os.path.join(root, "MAP.md"))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main([os.path.join(root, "MAP.md"), "--json"]), 2)
        self.assertFalse(out.getvalue())
        self.assertIn("not a directory", err.getvalue())

    def test_render_html_escapes(self):
        # Hand-built report: "<" is illegal in Windows paths, so a real
        # tree cannot carry the payload on every platform.
        shapes = ("pipeline", "record_library", "knowledge_bundle",
                  "context_map", "system_map")
        report = ShapeReport(
            root="/tmp/<b>shape", shape="context_map",
            scores={s: 4 if s == "context_map" else 0 for s in shapes},
            signals={s: ["<i>sig</i>"] if s == "context_map" else []
                     for s in shapes},
                             gaps=["<u>gap</u>"], counts={"files": 1})
        page = render_html(report)
        self.assertIn("&lt;b&gt;shape", page)
        self.assertNotIn("<b>shape", page)
        self.assertNotIn("<i>sig</i>", page)
        self.assertNotIn("<u>gap</u>", page)

    def test_missing_path_raises(self):
        with self.assertRaises(ValueError):
            classify("/nonexistent-folder-shapes-path")


if __name__ == "__main__":
    unittest.main()
