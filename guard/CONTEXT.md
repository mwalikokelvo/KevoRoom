# CONTEXT — guard/

Parent: `../CONTEXT.md`. One manifest (`rules.json`, 25 rules) drives
hooks and CI. Shadow-first: only the catastrophic six block (secrets,
personal name, unsafe models, wildcard bind, scripted release,
direct main). Auto-fix is deterministic whitespace only. Installer is
reversible via `core.hooksPath` with dry-run/uninstall. Promotion
shadow -> warn -> block needs clean metrics plus user approval.
See `../GUARD.md`.
