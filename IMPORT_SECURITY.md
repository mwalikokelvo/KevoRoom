# Import / HTTP body security — Dec 17, 2026

Outcome: nothing outside the room can smuggle, stall, bloat or booby-trap
it through a request body, an import form or a backup file — and the
"no uploads" shape is pinned so an upload pipeline cannot appear
unaudited.

## What exists (whole-tree check)

No file upload anywhere: no multipart, filename, avatar/attachment
endpoint, archive/zip/tar handling, or Content-Encoding decoding in
`kevoroom/`. The server is GET (fixed static allowlist + /health),
POST JSON (`/api/*`, `/mcp`, signed `/webhooks/github`), OPTIONS; other
methods 405. The PWA renders stored text with `textContent` only (no
innerHTML in the tree). `gitread` is owner-only argv-list git with
validated refs/paths; the runner client refuses redirects; explore,
reel, adapters and alwayson touch no files or network. Upload-video
lessons (magic bytes, random names, quarantine, EXIF re-save, AV) are
therefore not applicable today — if uploads ever land, that gate is:
magic-byte allowlist, random names, non-executable dir outside code,
image re-encode/EXIF strip, size caps, optional AV hook last, no cloud.

## Fixed in this round

- `kevoroom/imports.py` — one bounded JSON parser for outside bytes:
  byte cap, strict UTF-8, depth ≤ 32 scanned *before* the recursive C
  parser, NaN/Infinity/1e999 refused, duplicate keys refused, ≤ 50,000
  nodes. Used by the API/MCP body, the signed webhook payload, the
  backup manifest and the owner seed file (larger caps there).
- HTTP framing: duplicate Content-Length refused (smuggling behind a
  tunnel proxy), non-identity Content-Encoding refused, a declared
  non-JSON Content-Type refused (absent stays allowed for plain
  partners; the signed webhook keeps GitHub's setting), short bodies
  refused, and an overall 30 s body deadline on top of the per-recv
  socket timeout (a byte every 29 s no longer holds a thread).
  `serve()` caps concurrent connections at 64 instead of unbounded
  threads.
- Order of checks: unknown POST routes 404 without parsing; a pre-parse
  per-client rate bucket (180/min, above the 120 working default) and,
  when a Bearer is presented, authentication run *before* the JSON
  parser. Honest limit: a legacy body token cannot be checked before
  parsing, so it relies on the bucket plus the bounded parser;
  bootstrap registration has no owner yet.
- Bot `public.read`: no executor is wired, but the URL gate no longer
  is a prefix check — https only, no userinfo, port 443/none, IP
  literals must be globally routable, names must be real multi-label
  DNS names (kills 2130706433 / 0x7f000001 / 0177.0.0.1 / 127.1 /
  localhost / .local / .internal). A gate cannot stop DNS rebinding:
  whoever wires an executor must resolve, check every address, pin the
  connection, and re-check redirects (noted in `imports.py`).
- Backups: a checksum is not authenticity, so verify/restore refuse a
  DB carrying triggers, views or virtual tables (the app creates
  none) instead of handing crafted SQL to the app. Manifest capped
  and shape-checked, table identifiers quote-doubled, read-only URIs
  percent-encoded (`?`/`#` in a filename cannot change the mode).
  Encrypted backups: create-only 0600 writes (a dangling symlink is
  refused, never written through), size cap, header cap, exact
  salt/nonce lengths. The Gate conflict-patch file is create-only too.
- Forms: room messages ≤ 32,000 chars with a short kind label (the
  1 MB body was the only bound), desk workflow non-object steps are a
  400 not a 500, marketplace adapter lists ≤ 64, check_run provenance
  must be a clean URL, not just a prefix.
- Personal-name identifier rename: the waiting-on-the-user task status
  ("Needs User"), automation action (`notify_needs_user`), API keys
  (`needs_user`, `needs_user_tasks`, `needs_user_conversations`),
  board group and urgency label use the `user` form everywhere (code,
  UI, tests, docs). Persisted values migrate by shape on open/ensure
  (tasks, sync items, recipes, version snapshots — these are the only
  "Needs …" / `notify_needs_*` values), and inputs in the old shape
  (recipe action, coordination heading, signed marketplace payload)
  are accepted and normalised. The old strings are never written in
  this repo again, tests included (they use a stand-in word). External
  partners reading the old API key names must switch to the new keys;
  the bundled PWA already has.

## Deferred / accepted

- Optimizer source dir TOCTOU symlink swap: local owner directory,
  read-only, capped — accepted.
- E2EE base64 decodes before length-checking the string: bounded by
  the 1 MB body — accepted.
- No AV/ClamAV, no upload pipeline: nothing to scan until uploads
  exist.

## UNVERIFIED

- Live tunnel/proxy header handling, Windows ACL/symlink behaviour
  (tests skip symlinks where unavailable), real-device PWA judgement,
  a live GitHub webhook delivery, and partner clients that send a
  declared non-JSON Content-Type (they would now get a clear 400).
