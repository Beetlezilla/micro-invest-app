# Micro Invest

> **Disclaimer — please read.** This is a personal engineering project, not a
> product and not financial advice. **No real money is ever invested:** the
> broker adapters are simulated (the `liveprice` one uses real market quotes but
> still fills nothing), and funding is a simulated payment. This project is
> **not FCA authorised**, and neither is its author — operating something like
> this for anyone else's money in the UK would very likely require
> authorisation. If you connect a real bank account, you are handling real
> financial data and become the data controller for it under UK GDPR. See
> [SECURITY.md](SECURITY.md) and [DATA_RETENTION_POLICY.md](DATA_RETENTION_POLICY.md),
> which are templates to adapt rather than descriptions of your setup.

> **Setting up your own instance? → [SETUP.md](SETUP.md).** The default path
> needs **zero credentials** — simulated bank, broker and payments — so
> `run_demo.py` and the API run straight after `pip install`. SETUP.md also has
> the complete environment-variable reference, the platform-support matrix
> (encrypted-database mode and the backup tool are **Windows-only**), and what
> you must obtain yourself if you want to connect a real bank.

Loyalty investing: buy something from a publicly traded company and a
background process automatically invests a slider-controlled percentage of the
purchase price (minimum £1) into that company's stock — 10% of a £100 Amazon
order becomes £10 of AMZN.

**Status: Phase 1.** The engine (rules, ledger, order batching, pipeline) is
real, plus: **seamless auto-pull funding** (the day's investments are taken as
one batched automatic payment — simulated until the real VRP provider lands;
no wallet, no top-ups in the product experience), a real **GoCardless Open
Banking adapter** (set credentials to ingest your actual bank transactions), a
database-backed **brand→listed-parent mapping table** (Costa → Coca-Cola,
Primark → AB Foods) editable over the API, and a background scheduler. The
broker is still simulated — WealthKernel's sandbox needs a signed agreement,
so that adapter is a stub. No per-purchase cap by design; optional monthly cap.
See [ARCHITECTURE.md](ARCHITECTURE.md) for the full plan.

## Quickstart (Windows)

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# run the tests
.venv\Scripts\python.exe -m pytest -q

# run the end-to-end demo (fake £100 Amazon order -> £10 AMZN position)
.venv\Scripts\python.exe run_demo.py

# serve the API -> http://127.0.0.1:8000/docs
.venv\Scripts\uvicorn.exe "microinvest.api.main:create_app" --factory
```

## Try it over the API

```powershell
# a £100 Amazon purchase appears in the (simulated) bank feed
Invoke-RestMethod -Method Post http://127.0.0.1:8000/simulate/purchase `
  -ContentType "application/json" -Body '{"descriptor": "AMAZON.CO.UK*ORDER", "amount": "100.00"}'

# the background process runs: ingest -> rules -> fund -> batch -> execute
Invoke-RestMethod -Method Post http://127.0.0.1:8000/run-cycle

# £10 of AMZN
Invoke-RestMethod http://127.0.0.1:8000/portfolio

# move the slider to 5%
Invoke-RestMethod -Method Put http://127.0.0.1:8000/rules `
  -ContentType "application/json" -Body '{"invest_pct": 5}'

# add your own merchant mapping
Invoke-RestMethod -Method Post http://127.0.0.1:8000/mappings `
  -ContentType "application/json" `
  -Body '{"pattern": "PRET A MANGER", "display_name": "Pret", "ticker": "PRET.L"}'
```

## Real bank data (Enable Banking)

> GoCardless Bank Account Data closed to new signups in 2025; its adapter is
> kept for grandfathered accounts. **Enable Banking** is the current route —
> free "Restricted Production" access for accounts you link yourself.

1. Sign up at <https://enablebanking.com> → Control Panel → register an
   application → download the RSA private key (`.pem`) and note the app ID.
2. Put the `.pem` in `secrets/` (gitignored), then set
   `MICROINVEST_BANK=enablebanking`, `ENABLEBANKING_APP_ID=...`,
   `ENABLEBANKING_KEY_PATH=secrets/enablebanking.pem`
3. `GET /links/enablebanking/banks` to find your bank's exact name, then
   `POST /links/enablebanking {"bank_name": "..."} ` → open the returned
   `url` and authorise → the redirect lands on `/links/callback`, which
   completes the link automatically.
4. Run the workers so ingestion happens on a schedule:

```powershell
.venv\Scripts\python.exe -m microinvest.workers.run
```

Funding is a simulated automatic pull (the real VRP mandate arrives in Phase 2);
refunds and credits are ignored automatically, and every skip records why.
Wallet mode still exists for testing: `MICROINVEST_FUNDING=wallet`.

## How it works

```
bank feed -> ingest -> brand->listed-parent mapping -> rules engine -> intents
             (idempotent)   (DB table)                 (slider %, £1 min, monthly cap)
intents -> auto-pull funding (one batched daily pull) -> order batcher (one order
per ticker, fractional allocation back per intent) -> double-entry ledger -> portfolio
```

- Money is integer pence; share quantities are integer micro-shares. No floats
  in the books.
- Every stage is idempotent: re-ingesting the same bank feed never
  double-invests (provider transaction IDs are the idempotency keys).
- Every skipped purchase records why (`unmapped_merchant`, `below_minimum`,
  `low_confidence_mapping`, `monthly_cap_reached`, `paused`, ...).

## Layout

```
microinvest/
  core/       rules engine, ledger, batching, mapping — pure logic, no I/O
  adapters/   bank / broker / payments (base interface + simulated impl)
  db/         SQLAlchemy models, seed, queries (SQLite now, Postgres later)
  workers/    the pipeline: ingest -> evaluate -> fund -> execute
  api/        FastAPI app (single demo user, no auth yet)
tests/
run_demo.py   one-command end-to-end demo
```

## Moving to a new PC

The database key is bound to your Windows account via DPAPI — a plain file
copy will NOT work on another machine. Use the backup tool:

```powershell
# on the old PC (choose a passphrase; the backup is useless without it)
.venv\Scripts\python.exe -m microinvest.backup export microinvest-backup.mib

# on the new PC, after copying the project folder (minus .venv) and running
# the Quickstart install:
.venv\Scripts\python.exe -m microinvest.backup restore microinvest-backup.mib
```

Restore re-binds the database key to the new machine automatically. Also
reinstall Tailscale (same account) on the new PC, re-run the two funnel/serve
commands in this README's history (or ask Claude), and recreate the Startup
shortcut. The iPhone Shortcut and dashboard URLs only change if the new
machine gets a different Tailscale name.

## What Phase 2 adds

WealthKernel execution (sandbox agreement + pricing quote first — the adapter
stub in `adapters/broker/wealthkernel.py` marks the seam), VRP pull funding to
replace the wallet (`PullFunding` already models it), appointed-representative
agreement, KYC onboarding, auth + multi-user, Postgres.
