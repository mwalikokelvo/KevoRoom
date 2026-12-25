"""Folder-shape classifier: which of five shapes is this tree, and what is missing?

Original implementation inspired by the general idea that agent workspaces
recur in a few folder shapes. Shapes:

- pipeline: numbered stages, same input in, deliverable out, every run.
- record_library: the unit is a record (source/document/client/session)
  that accumulates; a stable second brain.
- knowledge_bundle: the product is the knowledge itself (brand, decks,
  linked notes); shifts over time, projects live inside.
- context_map: an organization as a graph; where to find everything
  (meta/teams/governance/jobs/processes/data/patterns), node cards with
  In / Movement / Out / Edges.
- system_map: a body of work (codebase) as an edit graph; how it flows.

Pure stdlib, read-only. CLI:
    python -m kevoroom.folder_shapes <path> [--html out.html] [--json]
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import stat
import sys
from dataclasses import dataclass, field

SHAPES = ("pipeline", "record_library", "knowledge_bundle",
          "context_map", "system_map")

_STAGE = re.compile(r"^\d{2}[_-]")
_RECORD_DIRS = {"records", "clients", "sessions", "sources", "documents",
                "people", "cases", "patients", "students"}
_BUNDLE_DIRS = {"brand", "decks", "concepts", "notes", "knowledge",
                "projects", "topics", "ideas"}
_CONTEXT_DIRS = {"meta", "teams", "governance", "jobs", "processes",
                 "data", "patterns", "org", "departments"}
_CODE_DIRS = {"src", "tests", "test", "crates", "android", "windows",
              "app", "core", "lib", "packages"}
_CATALOGS = {"MAP.md", "AGENTS.md", "CONTEXT.md", "CLAUDE.md", "README.md"}
_SCAN_BYTES = 64 * 1024
_TEMPLATE = re.compile(r"(?:^|[-_. ])templates?(?:$|[-_. ])", re.I)
_CODE_EXT = {".py", ".js", ".ts", ".rs", ".kt", ".java", ".go", ".html"}


@dataclass
class ShapeReport:
    root: str
    shape: str
    scores: dict = field(default_factory=dict)
    signals: dict = field(default_factory=dict)
    gaps: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)

    def to_dict(self):
        return {"root": self.root, "shape": self.shape,
                "scores": self.scores, "signals": self.signals,
                "gaps": self.gaps, "counts": self.counts}


def _walk(root, max_depth=3):
    dirs, files = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        depth = os.path.relpath(dirpath, root).count(os.sep)
        if os.path.relpath(dirpath, root) == ".":
            depth = 0
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(".git") and d != "__pycache__"
                       and d != "node_modules"]
        if depth >= max_depth:
            dirnames[:] = []
        for d in dirnames:
            dirs.append(os.path.relpath(os.path.join(dirpath, d), root))
        for f in filenames:
            files.append(os.path.relpath(os.path.join(dirpath, f), root))
    return dirs, files



def _read_prefix(root, rel):
    """Inspect at most one small prefix of a regular, non-symlink file."""
    base = os.path.realpath(root)
    path = os.path.join(base, rel)
    if os.path.realpath(path) != path or not os.path.isfile(path):
        return b""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return b""
            return fh.read(_SCAN_BYTES)
    except OSError:
        return b""


def _is_node_card(root, rel):
    lines = _read_prefix(root, rel).decode("utf-8-sig", errors="replace").splitlines()
    if len(lines) < 2 or not lines[0].startswith("# Node: ") or not lines[0][8:].strip():
        return False
    if lines[1] not in ("Shape: context_map", "Shape: system_map"):
        return False
    headings = [i for i, line in enumerate(lines) if line.startswith("## ")]
    if [lines[i].strip() for i in headings] != ["## In", "## Movement", "## Out", "## Edges"]:
        return False
    return all(any(line.startswith("- ") and line[2:].strip()
                   for line in lines[start + 1:end])
               for start, end in zip(headings, headings[1:] + [len(lines)]))


def _is_record_template(root, rel):
    parts = rel.split(os.sep)
    # A template belongs to an actual record shelf, not an unrelated root folder.
    for i, part in enumerate(parts[:-1]):
        if part.lower() in _RECORD_DIRS:
            if any(_TEMPLATE.search(name) for name in parts[i + 1:]):
                return bool(_read_prefix(root, rel).strip())
    return False


def classify(root):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise ValueError(f"not a directory: {root}")
    dirs, files = _walk(root)
    base_dirs = [os.path.basename(d).lower() for d in dirs]
    top_dirs = [d.lower() for d in dirs if os.sep not in d]
    top_files = [f for f in files if os.sep not in f]
    md_files = [f for f in files if f.endswith(".md")]
    code_files = [f for f in files
                   if os.path.splitext(f)[1] in _CODE_EXT]
    stages = [d for d in top_dirs if _STAGE.match(d)]
    scores = {s: 0 for s in SHAPES}
    signals = {s: [] for s in SHAPES}

    def hit(shape, pts, why):
        scores[shape] += pts
        signals[shape].append(why)

    if len(stages) >= 2:
        hit("pipeline", 3, f"{len(stages)} numbered stage folders")
    if any(os.path.basename(d) == "output" for d in dirs) and stages:
        hit("pipeline", 2, "stage output/ handoff folders")
    for name in ("research", "script", "production", "draft", "publish"):
        if any(name in d for d in stages):
            hit("pipeline", 1, f"stage named for {name}")

    rec = [d for d in base_dirs if d in _RECORD_DIRS]
    if rec:
        hit("record_library", 3, f"record shelves: {', '.join(sorted(set(rec)))}")
    if len(md_files) >= 20 and not code_files:
        hit("record_library", 1, f"{len(md_files)} markdown records, no code")

    bun = [d for d in base_dirs if d in _BUNDLE_DIRS]
    if bun:
        hit("knowledge_bundle", 3, f"bundle shelves: {', '.join(sorted(set(bun)))}")
    if any(f.lower().endswith((".pptx", ".key")) for f in files):
        hit("knowledge_bundle", 1, "deck files present")

    ctx = [d for d in base_dirs if d in _CONTEXT_DIRS]
    if ctx:
        hit("context_map", 3, f"context shelves: {', '.join(sorted(set(ctx)))}")
    catalogs = [f for f in top_files if f in _CATALOGS]
    if "MAP.md" in catalogs:
        hit("context_map", 2, "MAP.md catalog at root")
    if any(d in ("queue", "registry", "prompts", "evidence")
           for d in top_dirs):
        hit("context_map", 2, "coordination shelves (queue/registry/prompts/evidence)")

    code_dirs = [d for d in base_dirs if d in _CODE_DIRS]
    if code_dirs and code_files:
        hit("system_map", 3, f"code shelves: {', '.join(sorted(set(code_dirs)))}")
    if len(code_files) >= 10:
        hit("system_map", 2, f"{len(code_files)} code files")
    if any(f in ("ARCHITECTURE.md", "FOLDMAP.md") for f in top_files):
        hit("system_map", 1, "architecture/fold map at root")

    shape = max(SHAPES, key=lambda s: scores[s])
    if scores[shape] == 0:
        shape = "unclassified"

    gaps = []
    if not catalogs:
        gaps.append("no catalog file (MAP.md/AGENTS.md) — a cold agent "
                    "cannot answer 'where am I, where do I go'")
    for c in catalogs:
        lines = _read_prefix(root, c).decode("utf-8", errors="replace").splitlines()
        if len(lines) > 80:
            gaps.append(f"catalog {c} exceeds 80 lines — routing files "
                        "should point, not carry content")
    root_md = [f for f in top_files if f.endswith(".md")]
    if len(root_md) > 20:
        gaps.append(f"{len(root_md)} markdown files at root — catalog "
                    "sprawl; move content to shelves, keep one catalog")
    if shape == "pipeline" and not any(
            os.path.basename(d) == "output" for d in dirs):
        gaps.append("pipeline stages have no output/ handoff folder")
    if shape in ("context_map", "system_map") and not any(
            _is_node_card(root, f) for f in md_files):
        gaps.append("no node cards (In/Movement/Out/Edges) — edges live "
                    "in heads, not on disk")
    if shape == "record_library" and not any(
            _is_record_template(root, f) for f in files):
        gaps.append("record shelf has no template — records will drift "
                    "out of shape")

    return ShapeReport(
        root=root, shape=shape, scores=scores, signals=signals, gaps=gaps,
        counts={"dirs": len(dirs), "files": len(files),
                "markdown": len(md_files), "code": len(code_files),
                "root_markdown": len(root_md), "stages": len(stages)})


def node_card(name, shape, inputs, movement, outputs, edges):
    """One context/system-map node card. Edges name other nodes, not prose."""
    def block(title, items):
        body = "\n".join(f"- {i}" for i in items) or "- (none yet)"
        return f"## {title}\n{body}"
    return (f"# Node: {name}\nShape: {shape}\n\n"
            + block("In", inputs) + "\n\n"
            + block("Movement", movement) + "\n\n"
            + block("Out", outputs) + "\n\n"
            + block("Edges", edges) + "\n")


def render_html(report):
    rows = "".join(
        f"<tr class='{'win' if s == report.shape else ''}'>"
        f"<td>{html.escape(s)}</td><td>{report.scores[s]}</td>"
        f"<td>{html.escape('; '.join(report.signals[s]) or '—')}</td></tr>"
        for s in SHAPES)
    gaps = "".join(f"<li>{html.escape(g)}</li>" for g in report.gaps) \
        or "<li>No gaps found.</li>"
    counts = " · ".join(f"{k}: {v}" for k, v in report.counts.items())
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Folder shape — {html.escape(os.path.basename(report.root))}</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0b2e1f;color:#f5eeda;
margin:0;padding:24px;box-sizing:border-box}}
.card{{max-width:880px;margin:auto;background:rgba(255,255,255,.06);
border:1px solid rgba(212,175,55,.45);border-radius:16px;padding:24px}}
h1{{font-size:28px;margin:0 0 4px}} .shape{{color:#d4af37;font-size:22px;
font-weight:700}} table{{width:100%;border-collapse:collapse;margin:16px 0}}
td,th{{padding:10px;border-bottom:1px solid rgba(255,255,255,.15);
text-align:left;vertical-align:top;word-break:break-word}} tr.win td{{color:#d4af37;font-weight:600}}
li{{margin:8px 0;line-height:1.45}} .counts{{opacity:.8}}
@media(max-width:640px){{body{{padding:12px}}td,th{{padding:8px 6px}}}}
</style></head><body><main class="card">
<h1>Folder shape audit</h1>
<div class="shape">{html.escape(report.shape.replace('_', ' '))}</div>
<p class="counts">{html.escape(report.root)}<br>{html.escape(counts)}</p>
<table><tr><th>Shape</th><th>Score</th><th>Signals</th></tr>{rows}</table>
<h2>Gaps</h2><ul>{gaps}</ul>
</main></body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path")
    ap.add_argument("--html", metavar="OUT")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        report = classify(args.path)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.html:
        with open(args.html, "w", encoding="utf-8") as fh:
            fh.write(render_html(report))
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(f"{report.root}: {report.shape} {report.scores}")
        for g in report.gaps:
            print(f"  gap: {g}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
