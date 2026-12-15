#!/usr/bin/env python3
"""Reversible guard hook installer via core.hooksPath.

--dry-run prints what would change and touches nothing. Install saves
any previous core.hooksPath inside .git/ and points git at
guard/hooks; uninstall restores the previous value (or unsets it).
Nothing outside the repo's own git config is modified.
"""
import argparse
import subprocess
import sys
from pathlib import Path

HOOKS = "guard/hooks"
STATE = "guard-prev-hookspath"


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args],
                          capture_output=True, text=True)


def current(root):
    out = git(root, "config", "--local", "--get", "core.hooksPath")
    return out.stdout.strip() if out.returncode == 0 else None


def git_dir(root):
    out = git(root, "rev-parse", "--git-dir")
    path = Path(out.stdout.strip())
    return path if path.is_absolute() else Path(root) / path


def install(root, dry_run=False):
    prev = current(root)
    if prev == HOOKS:
        return f"already installed (core.hooksPath={HOOKS})"
    if dry_run:
        return (f"dry-run: would save previous core.hooksPath "
                f"({prev or 'unset'}) and set it to {HOOKS}")
    state = git_dir(root) / STATE
    state.write_text((prev or "") + "\n", encoding="utf-8")
    git(root, "config", "--local", "core.hooksPath", HOOKS)
    return f"installed: core.hooksPath={HOOKS} (previous: {prev or 'unset'})"


def uninstall(root, dry_run=False):
    prev_now = current(root)
    state = git_dir(root) / STATE
    saved = state.read_text(encoding="utf-8").strip() \
        if state.exists() else ""
    if prev_now != HOOKS and not state.exists():
        return "not installed; nothing to uninstall"
    if dry_run:
        return (f"dry-run: would restore core.hooksPath to "
                f"{saved or 'unset'}")
    if saved:
        git(root, "config", "--local", "core.hooksPath", saved)
    else:
        git(root, "config", "--local", "--unset", "core.hooksPath")
    if state.exists():
        state.unlink()
    return f"uninstalled: core.hooksPath restored to {saved or 'unset'}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Guard hook installer")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--root", default=str(
        Path(__file__).resolve().parent.parent))
    args = ap.parse_args(argv)
    fn = uninstall if args.uninstall else install
    print(fn(args.root, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
