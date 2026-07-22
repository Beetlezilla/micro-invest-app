# Micro Invest — Architecture & Feasibility Plan

*Drafted July 2026. Backend/API-first. UK market, GBP, FCA jurisdiction.*

## 1. Product summary

**Micro Invest** turns everyday spending into brand-linked investing. When a user buys
something from a publicly traded company (e.g. Amazon), a background process automatically
invests a user-controlled percentage of the purchase price into that company's stock.

Core mechanic:

- **Slider**: a global percentage (suggested range 1%–20%) applied to each qualifying
  purchase. At 10%, a £100 Amazon order triggers a £10 investment in AMZN.
- **£1 minimum** per investment. If the percentage of a purchase comes to less than £1,
  either round up to £1 (default, matches "minimum £1") or skip — user setting.
- **Caps**: optional monthly budget cap. (A per-purchase cap was in the original
  design but dropped by decision, July 2026 — the slider already scales with
  purchase size, and the monthly cap plus wallet balance bound total exposure.)
- **Overrides**: per-merchant on/off and per-merchant percentage (e.g. "never invest in
  fast food", "double my rate at Amazon").
- **Pause** switch that halts all investing instantly.

## 2. Feasibility: this model exists and works

| Company | Market | Model | Status |
|---|---|---|---|
| [Grifin](https://www.grifin.com/) | US | Exactly this: auto-invests $1–$99 per purchase into the brand you shopped at ("Adaptive Investing") | Active, raised VC, ~400 stocks / 3,500+ mapped businesses |
| [Wombat → NuWealth → QuilterInvest](https://www.finder.com/uk/wombat-review) | UK | Round-ups into funds (not brand-linked) | Pivoted/acquired — no longer brand-linked |
| [Bits of Stock](https://www.bitsofstock.com/) | US/EU | B2B: stock *rewards* (cashback in shares) via banks | Active, B2B only |

**Takeaway**: Grifin proves the consumer mechanic in the US. No UK-native "invest where
you shop" product currently exists — Wombat's pivot left the niche open. The UK
infrastructure to build it (Open Banking + embedded brokerage APIs) is mature.

Key Grifin design choices worth copying: fixed small amounts per purchase, per-merchant
disable, subsidiary mapping (3,500 businesses → 400 stocks), and *not* reversing
investments when purchases are refunded.

## 3. The three integration pillars

### 3.1 Purchase detection — Open Banking (AIS)

Amazon has no purchase API. The practical, scalable route is **Open Banking account
information (AIS)**: the user links their bank/card once, and Micro Invest sees
transactions land ("AMAZON.CO.UK £100").

| Provider | Notes |
|---|---|
| [Enable Banking](https://enablebanking.com/) | **Chosen (July 2026).** Free "Restricted Production" for accounts you link yourself, 2,700+ European banks incl. UK, official PSD2 APIs, self-serve signup. Adapter built. |
| [GoCardless Bank Account Data](https://developer.gocardless.com/bank-account-data/overview) | Was the original pick — **closed to new signups since 2025**. Adapter kept for grandfathered accounts. |
| [TrueLayer](https://www.openbankingtracker.com/open-banking-apis-uk) | Free tier is sandbox-only (no real data). Still the VRP payments candidate for Phase 2 funding. |
| Plaid | Strong data/enrichment, US-centric pricing |

Design notes:
- Act on **settled** transactions only (pending amounts change; 1–3 day delay is fine —
  this product is not latency-sensitive).
- Transactions carry provider IDs → use them as **idempotency keys** so a re-poll never
  double-invests.
- Consent must be re-confirmed periodically (the old 90-day bank-side reauth is now
  app-managed in the UK, but consent lifecycle handling is still required).
- Card-side alternatives (email receipt parsing, browser extension) are brittle and
  Amazon-specific; keep them out of scope. Open Banking covers *all* merchants at once.

### 3.2 Merchant → instrument mapping

A curated mapping table is a core proprietary asset (Grifin's covers 3,500 businesses):

- Raw descriptor → merchant: `"AMZNMktp GB"`, `"AMAZON PRIME"` → Amazon. Open Banking
  enrichment (merchant name, category) does much of this; keep a fallback regex/alias table.
- Merchant → instrument: Amazon → AMZN (ISIN US0231351067). Include subsidiaries:
  Whole Foods → AMZN, Instagram ads → META, Costa → KO? (no — Costa is Coca-Cola: KO. This
  is exactly why the table needs curation and a confidence score.)
- Marketplace nuance: a third-party product bought *on* Amazon still maps to AMZN
  (merchant of record). Document this in user-facing copy.
- **The ownership graph is the hard part and the moat.** Brands map to their
  *ultimate listed owner* — Costa → Coca-Cola (KO), Primark → AB Foods (ABF.L),
  Argos → Sainsbury's (SBRY.L), Instagram → Meta. This dataset needs:
  - *Effective dates*: ownership changes (Boots went private in 2025 — its mapping
    must flip to "skip" from that date). Mappings are curated data, not code.
  - *Franchise care*: Domino's UK is its own London-listed company (DOM.L),
    separate from US Domino's (DPZ) — the UK entity earns from a UK order.
  - *Dual listings*: pick one exchange per brand and stay consistent (Unilever
    ULVR.L vs UL).
  - *Disclosure UX*: always show the chain — "Costa (Coca-Cola)" — so users
    understand why they hold KO after buying a flat white.
- Unmappable merchants (private companies, local shops): **skip** by default, with an
  optional user setting to route those to a broad ETF instead.
- Wrong-ticker risk is a real complaint/compliance risk → mappings below a confidence
  threshold are skipped, never guessed.

### 3.3 Execution — embedded brokerage

Requirements: UK retail custody, **fractional shares** (mandatory at £1 orders), US + UK
equities, GBP→USD FX, API-first, and a regulatory umbrella.

| Provider | Notes |
|---|---|
| [WealthKernel](https://www.wealthkernel.com/platform/investing-api) | UK-based, FCA-regulated custodian: onboarding/KYC, GIA & ISA wrappers, fractional dealing, custody, and an [appointed-representative service](https://www.wealthkernel.com/services/appointed-representative) — one partner covers execution *and* the regulatory route. **Recommended.** |
| [Upvest](https://upvest.co/) | European custodian, BaFin + FCA supervised, native fractional support, well funded ($125M, Mar 2026). Stronger if EU expansion matters early. |
| DriveWealth / Alpaca | US-centric; better if the product were US-first. |

Design notes:
- **Batch orders**: per-trade costs make individual £1 orders uneconomic. Accumulate
  intents and submit aggregated orders daily (e.g. all users' AMZN buys as one order,
  allocated fractionally). Custodian omnibus models support this.
- US stocks trade in USD → FX conversion on every US order (typically 0.15–0.5% fee).
  Surface this in the ledger.
- Market hours: queue intents; execute next trading window.

## 4. Funding: where does the £10 come from?

The most consequential design decision. Three options:

1. **Per-purchase pull** (Grifin's model): each detected purchase triggers a payment from
   the user's bank. UK mechanism would be VRP (Variable Recurring Payments, ~5–30p flat
   per pull). On a £1 investment a 20p fee is 20% — **bad unit economics**.
2. **Weekly sweep (recommended)**: investment intents accrue in a ledger during the week;
   one VRP or Direct Debit pull funds the week's total; orders execute in the next batch.
   One payment fee amortised across many intents. Users see "pending → invested" states.
3. **Pre-funded wallet**: user tops up £50, investments drain it. Simplest to build
   (good interim step for the pilot) but weakens the "automatic" promise when the wallet
   runs dry.

**Decision (July 2026): the product is seamless auto-pull — option 2 with a daily
sweep.** No wallet in the user experience, no top-ups. At onboarding the user signs
one VRP mandate ("Micro Invest may pull up to £X/month") in the same flow as the
bank link; from then on everything is automatic: purchases accrue as intents during
the day and are funded by **one batched pull per day**, never per purchase (a 20p
fee on a £1 pull is 20% — batching amortises it to noise). The wallet mode built in
Phase 1 survives only as an internal test/fallback mode (`MICROINVEST_FUNDING=wallet`);
`PullFunding` is the default and models the mandate pull until the real VRP provider
(TrueLayer) lands in Phase 2.

Refunds policy: if the user returns the £100 order, the £10 investment **stands** (Grifin
does the same). Reversing trades is operationally awful; state this clearly in terms.

## 5. System architecture

```
                        ┌─────────────────────────────────────────────┐
                        │                Micro Invest API             │
                        │        (FastAPI: auth, rules, portfolio)    │
                        └───────┬─────────────────────────────────────┘
                                │
 Bank (Open Banking) ──webhook/poll──► Ingestion ──► Enrichment & Mapping
                                            │                │ merchant→instrument
                                            ▼                ▼
                                       transactions ──► Rules Engine ──► investment_intents
                                                          (slider %, £1 min,
                                                           caps, overrides)
                                                                │
                                            weekly ┌───────────┴───────────┐ daily
                                                   ▼                       ▼
                                            Funding Job              Order Batcher
                                            (VRP/DD pull             (aggregate per
                                             or wallet)               instrument)
                                                   │                       │
                                                   └────► Ledger ◄─────────┘
                                                       (double-entry)      │
                                                                           ▼
                                                                 Brokerage Adapter
                                                                 (WealthKernel | Simulated)
```

Every external system sits behind an **adapter interface** (`BankFeedProvider`,
`BrokerProvider`, `PaymentProvider`) with a simulated implementation, so the whole engine
runs and is testable with zero third-party accounts.

### Data model (Postgres)

- `users` — auth, KYC status
- `bank_links` — provider, consent ref, expiry, status
- `transactions` — provider_tx_id (unique), raw descriptor, enriched merchant, amount,
  currency, settled/pending, timestamps
- `merchants` / `instrument_mappings` — merchant → ISIN/ticker, confidence, source
- `rules` — per user: global %, min-£1 behaviour (round-up vs skip), per-tx cap,
  monthly cap, per-merchant overrides, paused flag
- `investment_intents` — the heart of the system. One per qualifying transaction:
  `proposed → approved → funded → ordered → filled | skipped | failed`, with the reason
  recorded at every terminal state. Idempotent on transaction ID.
- `funding_batches` — weekly pulls: total, payment ref, state
- `orders` — aggregated broker orders + per-user allocations
- `ledger_entries` — double-entry (cash pending, cash held, invested); the source of
  truth that reconciles bank pulls against broker fills
- `positions` — derived holdings per user per instrument

### API surface (v1)

```
POST /links                    start bank connection      GET  /transactions
GET  /rules  PUT /rules        the slider & caps          GET  /intents
GET  /portfolio                positions + P&L            POST /webhooks/{provider}
POST /rules/pause              kill switch
```

### Background workers

Ingestion poller, mapping/enrichment, rules evaluator, weekly funding job, daily order
batcher, reconciliation job (ledger vs broker vs bank — run daily, alert on drift).

## 6. Regulation (UK) — phased, not a blocker

- **Phase 0 (prototype, simulated money)**: no permissions needed. Build freely.
- **Phase 1 (personal pilot, own money)**: trading your own account needs no FCA
  authorisation.
- **Phase 2 (other people's money)**: "arranging deals in investments" and custody are
  [regulated activities](https://handbook.fca.org.uk/handbook/perg2/perg2s13). Standard
  startup route: become an **[appointed representative](https://handbook.fca.org.uk/handbook/sup12)**
  of an FCA-authorised principal — WealthKernel offers exactly this alongside custody,
  which is why they're the recommended partner. Client money never touches Micro Invest's
  books (custodian holds it), which keeps the permission footprint small.
- Also required at launch: financial-promotions sign-off (s21 FSMA) for all marketing,
  ICO registration, and AIS access under the Open Banking provider's licence (GoCardless/
  TrueLayer offer umbrella/agent models — no separate AISP registration needed early on).
- Note: the AR market has tightened (principals are pickier post-2022 rules) — start the
  WealthKernel conversation early in Phase 1.

## 7. Unit economics sanity check

At 10% slider and typical spending (~£800/mo card spend, ~60% mappable), a user invests
roughly £40–80/mo across ~20 intents. Costs per user/month, roughly: one VRP pull
(~20p), custody (bps — pennies at this AUM), batched dealing (shared), FX on US names
(~0.2% ≈ 10–15p), plus WealthKernel per-account platform fee (the big unknown — get a
quote; typically £ per account/month). Revenue options: monthly subscription (£1–2/mo,
Wombat-style), premium tiers, or interchange later. **The per-account platform fee
dictates viability — this is the number to pin down first in Phase 1.**

## 8. Tech stack & repo layout

Python 3.12 + **FastAPI** (matches your existing IG trading-bot experience), Postgres,
SQLAlchemy, Pydantic models shared across API and workers, APScheduler for jobs (upgrade
to Celery/Redis only when needed), pytest. Single repo:

```
micro-invest/
  api/            FastAPI routes
  core/           rules engine, ledger, batching — pure logic, no I/O
  adapters/       bank/, broker/, payments/  (each: base.py + simulated.py + real)
  workers/        pollers & jobs
  db/             models, migrations (alembic)
  tests/
```

## 9. Roadmap

| Phase | Scope | Exit criterion |
|---|---|---|
| **0 — Engine** ✅ built July 2026 | Core engine + simulated adapters + API + tests. Seed fake transaction feed, watch intents flow to simulated fills. | ✅ Demo: fake £100 Amazon purchase → £10 AMZN "position" appears via API |
| **1 — Real data, own money** 🔨 code built July 2026 | GoCardless adapter + link flow (needs free API credentials); DB-backed merchant mapping table, editable via API; wallet funding with deferred intents; hourly/daily scheduler (`python -m microinvest.workers.run`). Still to do: run against real spending, WealthKernel conversation + pricing quote (their sandbox needs a signed agreement — adapter is a stub until then) | Engine runs against your real spending for 2–4 weeks with correct intents |
| **2 — Real money pilot** (months) | WealthKernel live + AR agreement, KYC onboarding, weekly VRP sweep, closed beta | First real automated investment; then invite users |

## 10. Top risks

1. **Per-account platform fees** vs £1-scale orders — get WealthKernel's pricing early.
2. **Mapping quality** — wrong-ticker investments are a compliance/complaints risk;
   skip below confidence threshold.
3. **AR availability** — principals are selective; have Upvest as fallback.
4. **Consent churn** — users must re-confirm bank consent; handle lapses gracefully
   (pause investing, notify, one-tap relink).
5. **Differentiation** — Grifin could enter the UK; speed and UK tax wrappers (ISA
   eligibility via WealthKernel) are the moat.
