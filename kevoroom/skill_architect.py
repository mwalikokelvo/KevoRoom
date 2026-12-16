"""Skill-folder architect: validate, budget, and prune agent skills.

Original implementation of a simple idea: expertise belongs in small,
composable folders (one SKILL.md entry point, optional references and
scripts), loaded progressively -- metadata first, body on match, heavy
resources only on demand. This module never copies third-party skill
content, never executes skill scripts, and never deletes anything; it
produces evidence and a reviewable plan.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

MAX_SKILLS = 30
MAX_TOTAL_BYTES = 500_000
MAX_METADATA_CHARS = 600        # name + description shown up front
MAX_BODY_LINES = 200            # SKILL.md body budget
MAX_BODY_CHARS = 20_000
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")

# Script risk markers: presence means a human reviews before trust.
RISK_MARKERS = {
    "network": re.compile(r"\b(urllib|requests\.|socket|curl\s|wget\s|fetch\()"),
    "subprocess": re.compile(r"\b(subprocess|os\.system|Popen|exec\(|eval\()"),
    "secret_access": re.compile(r"(environ|getenv|\.env\b|api[_-]?key|token)", re.I),
    "destructive": re.compile(r"\b(rm\s+-rf|shutil\.rmtree|os\.remove|unlink\()"),
    "wildcard_bind": re.compile(r"0\.0\.0\.0"),
}


@dataclass
class SkillReport:
    name: str
    path: str
    ok: bool = True
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    metadata_chars: int = 0
    body_lines: int = 0
    total_bytes: int = 0
    risks: list = field(default_factory=list)
    digest: str = ""


def parse_frontmatter(text):
    """Return (meta dict, body) for a leading --- block, else ({}, text)."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta = {}
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip().strip("'\"")
    return meta, text[end + 4:].lstrip("\n")


def validate_skill(name, files):
    """files: {relative_path: text}. Returns SkillReport. Pure, no IO."""
    report = SkillReport(name=name, path=name)
    report.total_bytes = sum(len(t.encode()) for t in files.values())
    skill_md = files.get("SKILL.md")
    if skill_md is None:
        report.errors.append("missing SKILL.md entry point")
        report.ok = False
        return report
    meta, body = parse_frontmatter(skill_md)
    declared = meta.get("name", "")
    description = meta.get("description", "")
    if not declared:
        report.errors.append("frontmatter missing name")
    elif not NAME_RE.match(declared):
        report.errors.append("name must be lowercase kebab-case")
    elif declared != name:
        report.warnings.append("folder name differs from declared name")
    if not description:
        report.errors.append("frontmatter missing description (when to use it)")
    elif len(description) < 40:
        report.warnings.append("description too thin to route reliably")
    report.metadata_chars = len(declared) + len(description)
    if report.metadata_chars > MAX_METADATA_CHARS:
        report.warnings.append("metadata over budget; it loads for every task")
    report.body_lines = body.count("\n") + 1 if body else 0
    if report.body_lines > MAX_BODY_LINES or len(body) > MAX_BODY_CHARS:
        report.warnings.append("body over budget; move detail to references/")
    if "## " not in body:
        report.warnings.append("no sections; add outcome, steps, pass/fail check")
    for rel, text in sorted(files.items()):
        if rel.startswith("scripts/") or rel.endswith((".py", ".sh", ".js")):
            for risk, pattern in RISK_MARKERS.items():
                if pattern.search(text) and risk not in report.risks:
                    report.risks.append(risk)
    if report.risks:
        report.warnings.append(
            "scripts need human review before trust: " + ", ".join(report.risks))
    report.digest = hashlib.sha256(
        "\n".join(files[k] for k in sorted(files)).encode()).hexdigest()[:16]
    report.ok = not report.errors
    return report


def audit_skills(skills):
    """skills: {name: {relpath: text}}. Returns reports + duplicate groups."""
    reports = [validate_skill(name, files) for name, files in sorted(skills.items())]
    by_digest = {}
    for r in reports:
        if r.digest:
            by_digest.setdefault(r.digest, []).append(r.name)
    duplicates = [sorted(v) for v in by_digest.values() if len(v) > 1]
    return {
        "reports": reports,
        "duplicates": duplicates,
        "count": len(reports),
        "total_bytes": sum(r.total_bytes for r in reports),
        "metadata_chars": sum(r.metadata_chars for r in reports),
        "over_count_cap": len(reports) > MAX_SKILLS,
        "over_size_cap": sum(r.total_bytes for r in reports) > MAX_TOTAL_BYTES,
    }


def prune_plan(skills, keep=()):
    """Reviewable tiers, never a deletion. keep: names the user pinned."""
    audit = audit_skills(skills)
    dupes = {n for group in audit["duplicates"] for n in group[1:]}
    plan = {"keep": [], "fix": [], "merge_duplicate": [], "archive_candidate": []}
    for r in audit["reports"]:
        if r.name in keep:
            plan["keep"].append((r.name, "pinned by user"))
        elif r.name in dupes:
            plan["merge_duplicate"].append((r.name, "exact duplicate content"))
        elif r.errors:
            plan["archive_candidate"].append((r.name, "; ".join(r.errors)))
        elif r.warnings:
            plan["fix"].append((r.name, "; ".join(r.warnings)))
        else:
            plan["keep"].append((r.name, "valid, within budget"))
    plan["caps"] = {
        "max_skills": MAX_SKILLS, "max_total_bytes": MAX_TOTAL_BYTES,
        "count": audit["count"], "total_bytes": audit["total_bytes"],
        "over_count_cap": audit["over_count_cap"],
        "over_size_cap": audit["over_size_cap"],
    }
    plan["rule"] = ("Archive in reviewed batches only; a lockfile/index keeps "
                    "restore possible. Nothing here deletes.")
    return plan


def scaffold(name, outcome, when):
    """Return an original starter folder as {relpath: text}; caller writes."""
    if not NAME_RE.match(name):
        raise ValueError("name must be lowercase kebab-case")
    description = f"{outcome} Use when {when}."
    return {
        "SKILL.md": (
            f"---\nname: {name}\ndescription: {description}\n---\n\n"
            f"# {name}\n\n## Outcome\n{outcome}\n\n"
            "## Steps\n1. Read the nearest CONTEXT.md first.\n"
            "2. Do the smallest change that fully solves it.\n"
            "3. Prove it; mark anything unproven UNVERIFIED.\n\n"
            "## Pass/fail check\n- [ ] Outcome met and evidence shown\n"
            "- [ ] No secrets, no personal name, green checks\n"),
        "references/README.md": "# References\nHeavy detail lives here, "
                                "loaded only on demand.\n",
    }
