# Monetization later — Codunk study, Dec 17 2026

**Status: parked.** The user parked monetization until "we are ready to
monetize and have a business plan and a business/platform of our own"
(Dec 15). This study changes nothing: no SaaS, no signup, no spending,
no payment integration, no upsell in the free apps. It leaves a gate
(`kevoroom/monetization_gate.py`) so a future decision starts from
evidence, not a video.

## The video

65s animation (frames inspected; audio not transcribed, captions read):
rent due tomorrow -> ask ChatGPT for a simple SaaS idea people would
pay for -> detailed prompt -> codunk.com builds app, user accounts,
payments, "0 lines of code" -> 100 customers x $29 = $2,900 every month
-> focus on one idea and get people to pay. The same script circulates
in many creator variants ("48 hours to make $500", "$800 by Friday",
"comment MONEY"). Codunk's own Creator Program pays creators per view
(starting €1 per 1,000 views, affiliate commissions later) — these are
advertising, not customer results. Disclosure in any given video:
UNVERIFIED.

## Primary sources checked (Dec 17 2026, no account)

codunk.com/terms, docs.codunk.com/payments, codunk.com/creators,
codunk.com/cookies, docs/billing. Pricing-page credit allocations per
plan were not obtained: UNVERIFIED. Runtime quality UNVERIFIED (no
signup, by design).

## Verified vs the video

**True-ish:** prompt-to-app with hosting, customer accounts, database,
built-in payments/subscriptions (Whop), domains; you write no code and
copy no keys. Checkout, wallet, disputes dashboard exist in docs.

**Not shown in the video:**

- **It costs money first.** A plan is needed to build. Terms: Solo
  €29/mo, Builder €49, Pro €99, Max €199, all excluding VAT; credits
  for generations/edits, monthly credits do not roll over; top-ups
  €10-€500; add-ons (credits, domain, launch call). Subscriptions and
  top-ups are **non-refundable** once access starts (pre-Oct 28 2026
  7-day guarantee only for older buyers). Prices/fees changeable.
- **Fees on every sale.** Docs all-in: Solo 5.7% + $0.30, Builder
  4.7% + $0.30, Pro 3.7% + $0.30 (terms: platform 0-3% + ~2.7% + $0.30;
  Max rate not in docs table). Fees generally not returned on refunds.
  Each dispute: $15 fee. Payouts after a safety delay, with amounts
  held for refunds/disputes; payout fees may apply.
- **Rent tomorrow is impossible.** Selling needs 18+, identity
  verification (ID + selfie, held by Whop), customers who do not yet
  exist, and payout holds — after paying a non-refundable subscription.
- **You do not own the app.** Terms §11: prompts/content/end-user data
  are yours, but "the generated source code, infrastructure, and
  underlying technology remain the property of Yosuble AI LLC";
  non-exclusive, non-transferable licence while subscribed; **source
  export (ZIP/GitHub) and migration are not included in any plan.**
  Cancel and published projects may be unpublished and SaaS payments
  may stop. Domains bought through them are registered in your name —
  the one portable asset. Data/customer/subscription export: not
  promised in reviewed primary pages, UNVERIFIED.
  Their older blog pages (test.codunk.com, 2024-25 SEO) claim the
  opposite — "you own your code, export, never locked in, try free".
  The terms govern; the blog is stale or wrong. Lesson: read terms,
  never the blog.
- **Security is your problem, unreviewably.** AI output "as-is"; no
  guarantee against bugs, security vulnerabilities or IP conflicts;
  "you are solely responsible for reviewing, testing, and validating"
  — while code export/review is not offered. Similar outputs for
  different users, not exclusive. No uptime guarantee; liability
  capped at 12 months paid or $100. Suspension at sole discretion,
  with or without notice, can unpublish/delete a project including its
  data, refund customers, close the account without refund. Cookies:
  Supabase Auth, CSRF, Whop, Vercel, Microsoft Clarity after consent.
  Docs claim no secret sits in app code; customers re-enter with a
  6-digit email code. No SOC 2 / pen-test / SLA evidence found on
  primary pages reviewed: UNVERIFIED, not "insecure".
- **You are the seller.** Support, refunds, chargebacks, consumer and
  tax law, privacy policy, consent, data-controller duties: yours.
  Prohibited-business lists apply. One person may not run several
  accounts for offers/credits/payouts.

## Honest arithmetic (gate computes it; assumptions labelled)

$29 x 100 = **$2,900 gross**. Solo fees 5.7% + $0.30 x 100 = $195.30 ->
**$2,704.70** before: the €29+VAT platform bill (different currency —
the gate refuses invented exchange rates), credits/top-ups, third-party
API/AI bills the generated app incurs, domain, refunds (fees stay),
$15 disputes, support time, accounting/legal, acquisition cost, and
tax. Still a real number *if* 100 paying customers exist. That "if" is
the whole business:

- **Distribution:** at 2% qualified-visitor-to-paid conversion, 100
  customers need 5,000 qualified visitors; at 1%, 10,000. Views are
  not qualified visitors. Conversion unknown = UNVERIFIED, not assumed.
- **Churn:** at an assumed 10%/mo, 10 customers leave monthly just to
  stand still, lifetime ~10 months; at 20%, replace 20/mo. "Every
  month" assumes nobody leaves.
- **CAC vs LTV:** acquisition above net lifetime value means growth
  loses money faster. Paid-per-view creator funnels are CAC, disclosed
  or not.
- **Break-even is easy, customers are hard:** ~2 customers cover a
  Solo-shaped fixed cost on margin alone — before support, tax and
  acquisition. Cheap tools were never the bottleneck.
- **Idea quality:** an AI asked for "a simple SaaS people would pay
  for" returns the average of every listicle, to every viewer of the
  same video. Non-exclusive output, identical prompts, zero moat.

## Lessons harvested (32; 24 encoded, 5 note-only, 3 rejected)

Encoded in `monetization_gate.py` + 18 tests: parked-by-default with
all-conditions unpark; one idea at a time; named audience/problem;
current-workaround required; evidence tiers (AI idea/likes/survey =
hypothesis, waitlist = interest, costly commitment/paid = willingness);
gross never income; fees on gross, refunds, disputes, variable,
platform, support time, tax reserve or tax named owed; one currency,
no invented FX; churn replacement/lifetime/LTV/CAC; distribution
visitors-needed; break-even and never; lock-in facts with unknown
never passing; demo-claim flags (paid promotion, hidden costs, no
customers, days timeline); refusals (lock existing free, ads, dark
patterns, fake scarcity, guaranteed income, rent-tomorrow,
multi-account quota, undisclosed paid promotion, spam, fake reviews,
sell user data).

Note-only for a future plan: terms beat blog; non-refundable-first is a
funnel signal; creator RPM explains video volume; domain-in-your-name
is the portability minimum; "review code you cannot see" is a
responsibility trap to refuse in any vendor.

Rejected: building on Codunk (lock-in + parked), ChatGPT-idea-to-SaaS
as validation, $29x100 as an income claim.

**0 knowingly missed** within video frames/captions + primary pages
reviewed. Not reviewed: audio transcript, pricing-page credit counts,
signed-in product, Whop's own terms, DPA full text, refund-policy page
beyond terms summary. Those stay UNVERIFIED.

## Allocation

Shared core only, parked. AnF/AnFBooks/AnFSpanish: no slice — free,
ad-free, nothing locked, tip jar unchanged. If the user ever unparks:
business plan first, own platform (our repos already own code, data
and domain choices), validation with paying evidence, then design.
