# Offline relay — store & forward

Original Kevo Room slice. Behaviour patterns studied from Meshtastic
(GPL, learn-only: no code, text, or assets copied) and rebuilt for a
partner room: hold instead of fail, bound the wait, show last-heard
honestly, guide key backup.

## What it does

- **Offline queue** (`offline_enqueue` / `offline_queue`): a message
  for an offline partner is `held`, for a freshly-heard partner
  `ready`. Urgent goes first, then oldest. Re-sending with the same
  `client_id` returns the original entry — a flaky connection cannot
  double-post. Bodies pass the room secret scan; paused senders and
  revoked recipients are refused. Emergency-stop parity with core
  message reads: a paused non-owner (agent pause or global stop)
  cannot read the queue, collect, acknowledge, or read receipts;
  the owner keeps core's stopped-state read access. The queue is
  paginated (`limit`/`offset`, true-total counts). Every relay
  read/transition runs under the room lock, so a sender attempt
  can never overwrite a collection or acknowledgement.
- **Bounds**: every entry expires (1–168h, default 72h) and has a
  relay-attempt budget (1–7, default 3). Expiry and running out of
  attempts are visible states (`expired`, `dropped`) with receipts,
  never silent deletes. Retry delay doubles from 30s, capped at 1h,
  deterministic so a receipt can state the exact next try.
- **Store-forward receipts** (`offline_flush`, `offline_ack`,
  `offline_receipts`): a sender attempt only records trying. The
  recipient collecting marks `delivered`; only the recipient's
  acknowledgement marks `acknowledged`. Each event appends to a
  hash-chained receipt log; editing or reordering a row breaks
  verification. Receipts belong to sender and recipient (owner may
  read).
- **Presence tiers**: `fresh` (<5m, "heard just now"), `recent`
  (<1h), `stale` (<1d), `long-silent`, `unseen` — always a
  last-heard label, never "online" past the fresh window. A future
  heartbeat is clock skew, not presence.
- **Key-backup checklist** (`key_backup_create/list/update`): a card
  holds a public fingerprint in 8 groups of 4 and three ordered
  steps — written on paper, stored away from the device, verified by
  reading the first and last groups back off the paper. Verified
  cards lock. The key itself is never accepted or stored;
  private-key material is refused by the secret scan.

## Not claimed

No radio/mesh transport, no cross-device relay, no push delivery:
collection happens when the partner next talks to this room server.
Device behaviour is UNVERIFIED until tried on a real phone/laptop
pair with a partner actually offline.
