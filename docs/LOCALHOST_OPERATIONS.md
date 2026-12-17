# Localhost operations — deploy, backup, restore, rollback

One checklist for running the room on the user's own machine. No cloud,
no domain, no spending, no public launch. Mechanisms and the seven-day
soak live in `HARDENING.md`; this is the order of operations.

## Deploy / update

- [ ] Pull the merged commit you mean to run; note the previous commit
      (that is the rollback target).
- [ ] `pip install -r requirements-e2ee.txt` only if E2EE/catalogue
      signing is used on this machine; core is stdlib-only.
- [ ] Run the test suite once on this machine.
- [ ] Back up the live database and verify it (below) before starting
      the new code against it.
- [ ] Environment set from `.env.example` names in the OS/secret store,
      never a committed file. Unset optional features stay off.
- [ ] Start: `python3 -m kevoroom` — loopback `127.0.0.1:8765` by
      default; non-loopback binds are refused in code.
- [ ] First run only: bootstrap the owner **before** exposing any
      tunnel (first caller becomes owner — PROJECT_MAP G1).
- [ ] Remote access, if any: HTTPS tunnel/proxy forwarding to
      localhost only. Never plain HTTP on a network; the owner token
      must never cross in cleartext.
- [ ] Check `/health`, sign in to the PWA, test emergency stop and
      resume, confirm scheduler tick if enabled.

## Backup

```sh
python3 -m kevoroom.hardening backup kevoroom.db backups/kevoroom-YYYYMMDD.db
python3 -m kevoroom.hardening verify backups/kevoroom-YYYYMMDD.db
```

- [ ] Weekly backup; destination must be new (overwrite is refused).
- [ ] Keep backup + `.manifest.json` together, private (0600 where
      supported), never committed — they contain token hashes and
      room content. E2EE bodies stay ciphertext.
- [ ] Anything leaving the machine goes through the passphrase
      encrypted container first (`kevoroom/encrypted_backup.py`).
      Off-machine location is the user's choice, still UNVERIFIED.
- [ ] Monthly: restore to a temp path and verify counts.

## Restore

```sh
python3 -m kevoroom.hardening restore backups/kevoroom-YYYYMMDD.db restored.db
```

- [ ] Restore writes a new path only; it never overwrites a live DB.
- [ ] Stop the server, move the current DB aside (do not delete it),
      put the restored file in place, restart, check `/health` and
      sign in before telling partners it is back.

## Rollback

- [ ] Code: check out the previous noted commit (or revert the PR and
      pull); additive migrations mean old code usually tolerates new
      columns, but the pre-update backup is the guarantee.
- [ ] Data: restore the pre-update backup as above.
- [ ] In-app: automation recipes and catalogue installs have their
      own version rollback; use those before reaching for files.

## Watching it (local only)

`/health`, presence/stale agents, allowance counts, audit log,
rate-limit 429s. There is no error log yet (PROJECT_MAP G6) and no
cloud monitoring by design — if the room misbehaves, reproduce
against a temp DB rather than guessing.
