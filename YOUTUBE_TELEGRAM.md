# YouTube music + Telegram as free server — study (Dec 13, 2026)

Kelvin asked: draw music from YouTube; is Telegram free-server hosting possible and a good idea?

## 1. YouTube → Navidrome / our apps

**Rejected: downloading/ripping copyrighted audio.** YouTube Terms allow download only where YouTube expressly authorizes (Premium offline button inside YouTube, own uploads via Studio, CC/permission) or prior written permission from YouTube + rights holders. Premium offline stays app-controlled, not MP3 files. Standing rule: no piracy automation, no auto-downloading copyrighted media. yt-dlp-style ripping into Navidrome = out, even personal-only (ToS breach; copyright grey by jurisdiction).

**Legitimate routes:**
- **Embed/API playback in AnF:** visible embedded player ≥200×200, user clicks play, ads intact, no audio-only/background/hidden player, no separating audio/video, metadata unmodified. That means YouTube lane in AnF is a *video* lane, not a background music player. Quota/API key needed for search (Data API); simple embeds by video ID/playlist need no key.
- **YouTube Music / Premium:** Kelvin's own subscription, offline inside their app. Not our storage.
- **Own uploads:** download via Studio, files into Navidrome Music folder legitimately.
- **Public-domain / Creative Commons:** obtain file from an authorized source (creator original, Audio Library download, archive.org) — CC label alone does not authorize ripping from YouTube. Provenance + licence + attribution recorded (Pocket Vault rule), into Navidrome/AnFBooks.
- **Owned files** (bought MP3s, CDs ripped own copies where lawful): Navidrome primary.

Verdict: seamless music = owned/CC files in Navidrome + YouTube embed lane in AnF for discovery/video. No bridge that converts YouTube to files.

## 2. Telegram as free server/storage — how it works

- **Saved Messages / private channel:** upload files as messages; cloud-synced all devices. Free: **2 GB per file**, Premium **4 GB** (paid — no spending, so 2 GB). No total quota stated; "unlimited" marketing, fair-use/abuse limits unpublished.
- **Bots:** hosted Bot API send **50 MB**, download via getFile **20 MB**; resend by file_id unlimited. **Local Bot API server** (open source, self-hosted): upload **2000 MB**, download unlimited. MTProto user clients (Telethon/Pyrogram-style) act as the account: 2 GB files, but automating a user account risks spam/abuse flags; bots are the sanctioned automation.
- **Streaming:** Telegram clients stream audio/video progressively; our apps would need download-then-play or range streaming via MTProto — no simple public HTTPS file URL / WebDAV / Subsonic. Navidrome cannot use Telegram as library backend. A bot could fetch on demand to laptop cache, then Navidrome serves — complexity + latency.
- **Privacy:** cloud chats/channels are **not E2EE**; client–server MTProto, Telegram holds keys, can technically access content; metadata retained. Secret chats are E2EE but 1:1, device-bound, useless as file server. **Encrypt before upload** (age/7z AES, key kept off Telegram) if anything private.
- **Reliability/deletion:** no SLA, no backup guarantee; account self-destructs after inactivity (default 18 months, settable 1–24); bans for spam/scam/illegal public content; public channels/bots subject to copyright takedown (dmca@telegram.org). Private channel lower moderation risk, still account-loss = data-loss. Speed: generally fast CDN, Premium faster downloads claimed; free throttling UNVERIFIED.
- **ToS/abuse:** storing own files privately is ordinary use; mass automated upload / using as public CDN / copyrighted distribution invites limits/bans. One account, human pace, private = low risk.

## Verdict: good idea for one slice only

**Yes:** encrypted *backup copy* (3rd copy) of owned music/books/app data in a private channel, files ≤2 GB, encrypted before upload, manifest with SHA-256 kept locally, restore tested. Free, off-site, survives laptop/SSD loss.
**No:** primary music server (no Navidrome backend, no seamless streaming API), no unencrypted private data, no copyrighted distribution, no sole copy, no Premium.

## Queued legitimate slices (Prompt Pyramid gate)

Outcome: Kelvin music seamless + data survives device loss, free, legal.
Pass/fail: embed lane plays visible video, ads intact; backup restore drill byte-identical; no ripped audio anywhere.
Research: this study. Interview: does Kelvin have Telegram account + own/CC files to seed? Examples: Navidrome owned-files lane (done Dec 13 setup), Pocket Vault provenance rule.

1. AnF YouTube embed lane (visible player, playlist by ID, no key first).
2. Telegram encrypted backup tool: pack → encrypt → private channel via bot (≤20 MB chunks hosted API so getFile restore works, or local Bot API server up to 2000 MB) → manifest → restore drill. Human-triggered, not mass automation.
3. CC/public-domain music seeding into Navidrome with provenance.

Rejected: YouTube ripping, Telegram primary streaming, unencrypted private upload, Premium.

Sources: core.telegram.org/bots/features; developers.google.com/youtube/terms/developer-policies; YouTube Terms Permissions and Restrictions (summarized in study search Dec 13).
