# Project listing drafts (local only)

A side project nobody can find might as well not exist — and a listing
nobody can trust is worse. Public side-project marketplaces solve this
with three intents (showcase, co-founder search, sale), a one-line
pitch, an honest what-works / what-does-not split, a what-transfers
list, and numbers whose source is visible (self-reported vs verified
through the payment provider).

This slice adopts the pattern, not the sale: `listing_draft` (API/MCP)
builds a local draft with intent `showcase`, `co_founder`, or
`handover_note`, a readiness checklist that names what is still
missing, a Markdown export, and an escaped HTML preview
(`render_preview_html`).

Hard limits, matching MARKETPLACE.md:

- No price, currency, commission, escrow, or public-visibility fields —
  they are rejected, not ignored. Posting or selling anywhere stays a
  human decision outside this app; nothing here posts, signs up, or
  spends.
- A metric labelled `provider_verified` must name the provider and an
  as-of date; anything else is labelled self-reported. Numbers are
  never invented or upgraded.
- Secret-looking strings are rejected from every field.

UNVERIFIED: real-device preview use; no external listing was created.
