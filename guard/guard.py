#!/usr/bin/env python3
"""Guard pilot: shadow-first checks, catastrophic-only blocking.

One manifest (rules.json, 30 rules) drives local hooks and CI alike, so
parity is structural: same script, same manifest, same verdict. Modes:
block (catastrophic six only) fails; warn prints; shadow only counts
into metrics until promoted. Auto-fix touches only deterministic
whitespace rules (G22-G24) and never a catastrophic finding.
Stdlib only. See GUARD.md.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = Path(__file__).resolve().parent / "rules.json"
CATASTROPHIC = {"G01", "G02", "G03", "G04", "G05", "G06"}
AUTOFIX = {"G22", "G23", "G24"}
CONTEXT_FILES = ["CONTEXT.md", "kevoroom/CONTEXT.md",
                 "tests/CONTEXT.md", "guard/CONTEXT.md"]
TEXT_EXT = {".py", ".js", ".html", ".css", ".md", ".json", ".yml",
            ".yaml", ".txt", ".sh", ".toml", ".cfg", ".ini"}
CODE_EXT = {".py", ".js", ".html", ".sh", ".yml", ".yaml"}
MODEL_EXT = {".gguf", ".safetensors", ".onnx", ".pt", ".pth", ".ckpt"}
WILDCARD = "0.0.0" + ".0"
SECRET_RES = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\b(?:sk|ghp|gho|xox[baprs])-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password)\s*[:=]\s*"
               r"[\"'][^\"'\s]{12,}[\"']"),
]
PLACEHOLDER = re.compile(r"(?i)example|placeholder|changeme|redacted|"
                         r"your[-_]|xxxx|test[-_]?only|dummy|fake|"
                         r"not[-_ ]real")
RELEASE_RE = re.compile(
    r"\bgh\s+release\s+(?:create|upload)\b|"
    r"action-gh-" + r"release|softprops/action-gh-" + r"release|"
    r"git\s+push\s+\S+\s+(?:--tags|refs/tags/)")
PATTERNS = {  # rule -> (regex, extensions or None for all text)
    "G08": (re.compile(r"shell\s*=\s*True"), {".py"}),
    "G09": (re.compile(r"\b(?:eval|exec)\s*\("), {".py", ".js"}),
    "G10": (re.compile(r"^\s*except\s*:"), {".py"}),
    "G11": (re.compile(r"^\s*print\s*\("), {".py"}),
    "G12": (re.compile(r"console\.log\s*\("), {".js", ".html"}),
    "G13": (re.compile(r"\." + "inner" + r"HTML\s*="), {".js", ".html"}),
    "G14": (re.compile(r"http://(?!(?:localhost|127\.0\.0\.1)"
                       r"(?:[:/\s\"']|$))[a-z0-9.-]+"), CODE_EXT),
    "G16": (re.compile(r"^\s*from\s+\S+\s+import\s+\*"), {".py"}),
    "G17": (re.compile(r"datetime\.(?:utcnow\s*\(|now\s*\(\s*\))"),
            {".py"}),
    "G18": (re.compile(r"\.execute\s*\(\s*(?:f[\"']|[\"'][^\"']*[\"']\s*"
                       r"(?:%|\+))"), {".py"}),
    "G20": (re.compile(r"\b(?:" + "TO" + r"DO|FIX" + r"ME)\b"), None),
    "G26": (re.compile(r"Access-Control-Allow-" + r"Origin[^\n]*\*"),
            CODE_EXT),
    "G27": (re.compile(r"(?i)[\"']?\bdebug[\"']?\s*[:=]\s*(?:True|true|1)\b"),
            CODE_EXT),
    "G28": (re.compile(r"SimpleHTTP" + r"RequestHandler|autoindex\s+on"),
            CODE_EXT),
    "G29": (re.compile(r"(?i)(?:log|logger|logging|print|console\.log)[\w.]*\s*\([^)]*"
                       r"\b(?:token|password|api[_-]?key|secret)\b"),
            {".py", ".js"}),
    "G30": (re.compile(r"traceback\.format_exc|format_exception"),
            {".py"}),
}


def load_manifest():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return data, {r["id"]: r for r in data["rules"]}


def check_manifest(rules):
    """Parity gate: exactly 30 rules, ids match this implementation,
    only the catastrophic six may block, autofix only G22-G24."""
    errors = []
    if len(rules) != 30:
        errors.append(f"manifest has {len(rules)} rules, want 30")
    implemented = (CATASTROPHIC | AUTOFIX | set(PATTERNS) |
                   {"G07", "G15", "G19", "G21", "G25"})
    if set(rules) != implemented:
        errors.append(f"manifest/implementation mismatch: "
                      f"{sorted(set(rules) ^ implemented)}")
    for rid, rule in rules.items():
        if rule["mode"] == "block" and rid not in CATASTROPHIC:
            errors.append(f"{rid} blocks but is not catastrophic")
        if rid in CATASTROPHIC and rule["mode"] != "block":
            errors.append(f"{rid} is catastrophic but does not block")
        if rule.get("autofix") and rid not in AUTOFIX:
            errors.append(f"{rid} autofix outside deterministic set")
    return errors


def git_lines(*args):
    out = subprocess.run(["git", "-C", str(ROOT), *args],
                         capture_output=True, text=True)
    return [ln for ln in out.stdout.splitlines() if ln.strip()]


def current_branch():
    lines = git_lines("branch", "--show-current")
    return lines[0].strip() if lines else ""


class Guard:
    def __init__(self, rules, root=ROOT):
        self.rules, self.root = rules, Path(root)
        self.findings = []

    def add(self, rid, path, line, detail):
        self.findings.append({"rule": rid, "name": self.rules[rid]["name"],
                              "mode": self.rules[rid]["mode"],
                              "path": str(path), "line": line,
                              "detail": detail})

    def scan(self, rel_paths, changed=None, branch=None):
        for rel in rel_paths:
            self.scan_file(rel)
        if changed is not None:
            self.check_missing_tests(changed)
        for ctx in CONTEXT_FILES:
            if not (self.root / ctx).exists():
                self.add("G25", ctx, 0, "CONTEXT hierarchy file missing")
        if branch == "main":
            self.add("G06", "(branch)", 0,
                     "direct work on main; use a branch + PR")
        return self.findings

    def check_missing_tests(self, changed):
        changed = set(changed)
        for rel in sorted(changed):
            if rel.startswith("kevoroom/") and rel.endswith(".py") \
                    and not rel.endswith("__init__.py"):
                stem = Path(rel).stem
                if not any(c.startswith("tests/") and stem in c
                           for c in changed):
                    self.add("G19", rel, 0, "no matching test changed")

    def scan_file(self, rel):
        path = self.root / rel
        if not path.is_file():
            return
        name = path.name
        if (name == ".env" or name.startswith(".env.")) and name not in (
                ".env.example", ".env.sample"):
            self.add("G01", rel, 0, "env file must never be committed")
            return
        if path.suffix.lower() in MODEL_EXT:
            self.add("G03", rel, 0, "model weights must not be committed")
            return
        size = path.stat().st_size
        if size > 1024 * 1024:
            self.add("G07", rel, 0, f"{size} bytes > 1 MiB")
        if path.suffix.lower() not in TEXT_EXT and name not in (
                "pre-commit", "pre-push"):
            return
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return
        self.scan_text(rel, text, raw)

    def scan_text(self, rel, text, raw=b""):
        ext = Path(rel).suffix.lower()
        in_tests = rel.startswith("tests/")
        tokens = [t for t in os.environ.get(
            "GUARD_NAME_TOKENS", "").split(",") if t.strip()]
        if b"\r\n" in raw:
            self.add("G24", rel, 0, "CRLF line endings")
        if text and not text.endswith("\n"):
            self.add("G23", rel, text.count("\n") + 1,
                     "missing final newline")
        if ext in CODE_EXT and re.search(
                r"https?://\S+\.(?:gguf|safetensors|onnx|pt|bin)\b", text) \
                and "sha256" not in text.lower():
            self.add("G03", rel, 0,
                     "model download without SHA-256 pin in file")
        if ext == ".txt" and "requirement" in rel:
            for i, line in enumerate(text.splitlines(), 1):
                line = line.strip()
                if line and not line.startswith("#") and "==" not in line:
                    self.add("G15", rel, i, f"unpinned: {line[:60]}")
        for i, line in enumerate(text.splitlines(), 1):
            # Narrow, reviewable per-line exemption for fake fixtures:
            # a trailing "guard:allow G01" comment skips only that rule
            # on only that line.
            allowed = set(re.findall(r"guard:allow\s+(G\d\d)", line))
            if line != line.rstrip():
                self.add("G22", rel, i, "trailing whitespace")
            if len(line) > 120:
                self.add("G21", rel, i, f"{len(line)} chars")
            for rx in SECRET_RES:
                if "G01" not in allowed and rx.search(line) and not PLACEHOLDER.search(line):
                    self.add("G01", rel, i, "possible secret material")
                    break
            for tok in tokens:
                if "G02" not in allowed and re.search(r"(?i)\b" + re.escape(tok.strip()) + r"\b",
                             line):
                    self.add("G02", rel, i,
                             "personal name in repo; use 'user'")
                    break
            if "G04" not in allowed and not in_tests and ext in CODE_EXT and WILDCARD in line \
                    and not line.strip().startswith("#"):
                self.add("G04", rel, i, "wildcard bind; loopback only")
            if "G05" not in allowed and ext in CODE_EXT and RELEASE_RE.search(line):
                self.add("G05", rel, i,
                         "scripted release; releases are user-tap only")
            for rid, (rx, exts) in PATTERNS.items():
                if exts is not None and ext not in exts:
                    continue
                if rid == "G11" and not rel.startswith("kevoroom/"):
                    continue
                if rid not in allowed and rx.search(line):
                    self.add(rid, rel, i, line.strip()[:80])


def autofix(root, rel_paths):
    """Deterministic whitespace only (G22-G24). Returns fixed paths."""
    fixed = []
    for rel in rel_paths:
        path = Path(root) / rel
        if not path.is_file() or path.suffix.lower() not in TEXT_EXT:
            continue
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        new = text.replace("\r\n", "\n")
        new = "\n".join(ln.rstrip() for ln in new.split("\n"))
        if new and not new.endswith("\n"):
            new += "\n"
        if new != text:
            path.write_text(new, encoding="utf-8", newline="\n")
            fixed.append(rel)
    return fixed


def metrics(findings, files_scanned, manifest_bytes, seconds):
    by_rule, by_mode = {}, {"block": 0, "warn": 0, "shadow": 0}
    for f in findings:
        by_rule[f["rule"]] = by_rule.get(f["rule"], 0) + 1
        by_mode[f["mode"]] += 1
    return {"files_scanned": files_scanned, "findings": len(findings),
            "by_mode": by_mode, "by_rule": dict(sorted(by_rule.items())),
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "seconds": round(seconds, 3)}


def summary_md(m):
    rows = "\n".join(f"| {r} | {n} |" for r, n in m["by_rule"].items())
    return ("## Guard metrics\n\n"
            f"Files scanned: {m['files_scanned']} · block: "
            f"{m['by_mode']['block']} · warn: {m['by_mode']['warn']} · "
            f"shadow: {m['by_mode']['shadow']} · manifest "
            f"`{m['manifest_sha256'][:12]}`\n\n"
            "| Rule | Findings |\n|---|---|\n" + (rows or "| — | 0 |")
            + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Guard pilot checks")
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--all", action="store_true",
                    help="scan all git-tracked files (CI mirror)")
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--changed", metavar="BASE",
                    help="scan files changed vs BASE (PR mode)")
    ap.add_argument("--branch", default=None,
                    help="branch name for G06 (default: current)")
    ap.add_argument("--fix", action="store_true",
                    help="apply deterministic autofixes G22-G24 only")
    ap.add_argument("--strict", action="store_true",
                    help="warn findings also fail")
    ap.add_argument("--verbose", action="store_true",
                    help="print shadow findings too")
    ap.add_argument("--check-manifest", action="store_true")
    ap.add_argument("--metrics", metavar="PATH", help="write JSON metrics")
    ap.add_argument("--summary", action="store_true",
                    help="print markdown metrics summary")
    args = ap.parse_args(argv)
    started = time.time()
    _, rules = load_manifest()
    errors = check_manifest(rules)
    if errors:
        for e in errors:
            print(f"MANIFEST ERROR: {e}")
        return 2
    if args.check_manifest and not (args.all or args.staged
                                    or args.changed or args.paths):
        print(f"manifest ok: {len(rules)} rules, catastrophic-only "
              "blocking, autofix G22-G24")
        return 0
    changed = None
    if args.all:
        paths = git_lines("ls-files")
    elif args.staged:
        paths = git_lines("diff", "--cached", "--name-only",
                          "--diff-filter=ACM")
        changed = paths
    elif args.changed:
        paths = git_lines("diff", "--name-only", "--diff-filter=ACM",
                          f"{args.changed}...HEAD")
        changed = paths
    else:
        paths = args.paths
    if args.fix:
        for rel in autofix(ROOT, paths):
            print(f"fixed (G22-G24): {rel}")
    branch = args.branch if args.branch is not None else current_branch()
    # CI checks out a detached PR merge commit; G06 is a local-hook and
    # pre-push concern, so only enforce it for staged/local scans.
    if args.all or args.changed:
        branch = None
    guard = Guard(rules)
    findings = guard.scan(paths, changed=changed, branch=branch)
    for f in findings:
        if f["mode"] == "shadow" and not args.verbose:
            continue
        print(f"{f['mode'].upper()} {f['rule']} {f['name']} "
              f"{f['path']}:{f['line']} {f['detail']}")
    m = metrics(findings, len(paths), MANIFEST.read_bytes(),
                time.time() - started)
    if args.metrics:
        Path(args.metrics).write_text(json.dumps(m, indent=2) + "\n",
                                      encoding="utf-8")
    if args.summary:
        print(summary_md(m))
    print(f"guard: {m['by_mode']['block']} block, "
          f"{m['by_mode']['warn']} warn, {m['by_mode']['shadow']} shadow "
          f"across {len(paths)} files")
    if m["by_mode"]["block"]:
        return 1
    if args.strict and m["by_mode"]["warn"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
