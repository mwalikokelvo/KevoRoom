# Git side (v2 Phase B read-only; Phase C Gate in GATE.md)

Original implementation; feature ideas only. Private/free.

## Lanes (read-only first)
Owner registers repos that exist on the room host (name, path, optional
GitHub owner/name, never-merge branch list). Every git call is an
allowlisted argv (no shell), `GIT_OPTIONAL_LOCKS=0`, terminal prompts
off, output capped, refs/paths validated (no `..`, no leading `-`, no
`@{...}`). Nothing in Phase B writes a repo, branch, or GitHub.

- Visual commit graph with branch lanes (parent-link lane assignment),
  refs, author, age; click a commit for files + diff (capped).
- Branches with upstream ahead/behind; main and never-merge branches
  shown locked. WIP staged/unstaged/untracked. Worktrees, stashes, tags.
- Diff between refs with test-merge conflict check (`merge-tree`);
  conflict prediction failure is reported UNVERIFIED, never guessed.
- File story: history/timeline across branches (`--follow`) and blame.
- PR/issue lanes from GitHub sync (issues now ingested like PRs:
  UNVERIFIED-labelled tasks; closed → In review, never Done by sync).
- Board: needs-User / blocked / needs-review / waiting / working /
  ready-candidate / draft-queued / stale over conversations + PRs +
  issues, with owner pin/snooze. PR check/review state stays UNVERIFIED
  until Gate evidence exists (Phase C) — the Board never asserts ready.
- Seats: partner presence/stale/claim/adapter/runner health + worktrees
  on disk. Stale/offline seats are labelled UNVERIFIED.
- Integrations status: GitHub sync (last event, conflicts, webhook
  configured or not — secret never shown), runner, marketplace, public
  rooms, E2EE, each with its honest note.

UNVERIFIED: registering the user's real repos on the laptop host and
reading them there, live GitHub webhook issue/PR delivery, real-device
Lanes/Board look.
