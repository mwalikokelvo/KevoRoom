import unittest

from kevoroom.skill_architect import (
    audit_skills, parse_frontmatter, prune_plan, scaffold, validate_skill)

GOOD = {"SKILL.md": "---\nname: demo-skill\ndescription: Does a demo "
        "thing well. Use when a demo is requested by the user.\n---\n\n"
        "# demo\n\n## Outcome\nDone.\n"}


class SkillArchitectTests(unittest.TestCase):
    def test_good_skill_ok(self):
        r = validate_skill("demo-skill", GOOD)
        self.assertTrue(r.ok, r.errors)
        self.assertEqual(r.risks, [])

    def test_missing_entry_and_fields(self):
        self.assertFalse(validate_skill("x", {}).ok)
        r = validate_skill("x", {"SKILL.md": "no frontmatter"})
        self.assertFalse(r.ok)
        self.assertTrue(any("description" in e for e in r.errors))

    def test_risky_script_flagged_not_executed(self):
        files = dict(GOOD, **{"scripts/run.py": "import os, subprocess\n"
                              "subprocess.run(os.environ['API_KEY'])"})
        r = validate_skill("demo-skill", files)
        self.assertIn("subprocess", r.risks)
        self.assertIn("secret_access", r.risks)

    def test_duplicates_and_caps(self):
        skills = {"demo-skill": GOOD, "copy-skill": dict(GOOD)}
        audit = audit_skills(skills)
        self.assertEqual(len(audit["duplicates"]), 1)
        plan = prune_plan(skills, keep=("demo-skill",))
        self.assertEqual(plan["keep"][0][0], "demo-skill")
        self.assertTrue(plan["merge_duplicate"] or plan["archive_candidate"]
                        or plan["fix"])

    def test_scaffold_round_trips(self):
        files = scaffold("new-skill", "Ship a small thing.",
                         "a small thing is asked for")
        self.assertTrue(validate_skill("new-skill", files).ok)
        with self.assertRaises(ValueError):
            scaffold("Bad Name", "x", "y")

    def test_frontmatter_parse(self):
        meta, body = parse_frontmatter(GOOD["SKILL.md"])
        self.assertEqual(meta["name"], "demo-skill")
        self.assertIn("## Outcome", body)


if __name__ == "__main__":
    unittest.main()
