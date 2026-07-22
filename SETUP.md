# Micro Invest — setup guide

How to run your own instance of this engine, with your own credentials and your
own data. **The default path needs zero credentials** — see
[Quick start](#3-quick-start-zero-credentials) — so you can clone the repo and
watch the whole pipeline run in about two minutes.

---

## 1. What this is

Micro Invest is a "loyalty investing" engine. It ingests card transactions,
maps each merchant to the listed company that owns the brand (Costa →
Coca-Cola, Primark → AB Foods), and invests a slider-controlled percentage of
each purchase into that company's stock.

The pipeline is:

```
bank feed -> ingest -> brand->listed-parent mapping -> rules engine -> intents
             (idempotent)   (DB table)                 (slider %, £1 min, monthly cap)
intents -> auto-pull funding (one batched daily pull) -> order batcher (one order
per ticker, fractional allocation back per intent) -> double-entry ledger -> portfolio
```

Transactions reach the engine two ways: an Open Banking poll (Enable Banking,
GoCardless or Plaid), or an instant push from an iPhone Shortcut to
`POST /ingest/push`.

### Disclaimer — read this before running anything

- **This is not financial advice**, and nothing in this repository is a
  recommendation to buy or sell any security.
- **This project is not FCA authorised**, and neither is its author. In the UK,
  arranging or executing investments, or holding client money, is a regulated
  activity. Running this engine against your own simulated portfolio is a
  personal software project. Operating it for anyone else's money would very
  likely require FCA authorisation (or acting as an appointed representative of
  an authorised firm). Do not do that without taking your own legal advice.
- **No real money is ever invested.** The only broker adapters that work are
  `simulated` (fake prices) and `liveprice` (real Yahoo Finance quotes, still
  simulated fills). The `wealthkernel` adapter is a deliberate skeleton — it
  raises `WealthKernelNotConfigured` / `NotImplementedError` and buys nothing.
  Funding is simulated too: `SimulatedPayments` stands in for a real
  variable-recurring-payment provider, so no debit ever leaves a bank account.
- **If you connect a real bank, you are handling real financial data.** Merchant
  names, amounts and dates for every card transaction land in a database on your
  machine. Under UK GDPR you become the data controller for that data — for your
  own data if it is your account, and for other people's if you ever let anyone
  else use your instance. See [SECURITY.md](SECURITY.md) and
  [DATA_RETENTION_POLICY.md](DATA_RETENTION_POLICY.md), which are templates you
  are expected to adapt, not statements about your deployment.
- **If you expose your instance to the internet**, read
  [section 7](#7-optional-remote-access-from-your-phone) first. The ingest
  endpoint is protected by a single bearer token and nothing else.

---

## 2. Platform support

| Feature | Windows | macOS | Linux |
|---|---|---|---|
| Core engine, rules, ledger, batching | yes | yes | yes |
| FastAPI API + dashboard | yes | yes | yes |
| `run_demo.py` | yes | yes | yes |
| Test suite | yes (101 tests) | mostly — see [section 9](#9-running-the-tests) | mostly — see [section 9](#9-running-the-tests) |
| Bank/broker/payment adapters | yes | yes | yes |
| **Encrypted database (`MICROINVEST_DB_ENCRYPTION=on`)** | yes | **no** | **no** |
| **Backup tool (`python -m microinvest.backup`)** | yes | **no** | **no** |

**Why the two Windows-only features.** The SQLCipher database key is wrapped
with the **Windows Data Protection API**. `microinvest/core/dpapi.py` calls
`ctypes.windll.crypt32.CryptProtectData` / `CryptUnprotectData` directly, which
only exists on Windows; the module cannot even be imported elsewhere.
`config.db_encryption_key()` always routes through it, and `microinvest/backup.py`
imports it at the top of both `export()` and `restore()`. There is no
environment variable for supplying a raw key, so:

- On **Windows**, `MICROINVEST_DB_ENCRYPTION=on` gives you an AES-256 SQLCipher
  database whose key is bound to your Windows user account on that machine.
- On **macOS/Linux**, leave `MICROINVEST_DB_ENCRYPTION` off and run an
  unencrypted SQLite file (protect it with full-disk encryption or filesystem
  permissions), or wire up your own key management by calling
  `make_engine(url, encryption_key=...)` yourself. The SQLCipher layer in
  `microinvest/db/database.py` is portable; only the key wrapping is not.
- The backup/restore tool is Windows-only for the same reason, and additionally
  imports `sqlcipher3` unconditionally — even when backing up a plaintext
  database. On other platforms, back up by copying `microinvest.db` and the
  `secrets/` directory yourself.

**About `sqlcipher3-wheels`.** It is listed in `requirements.txt`, but the
package is imported lazily and is only needed for encrypted-database mode and
the backup tool. If no wheel exists for your platform and you do not need
encryption, you can delete that line from `requirements.txt` before installing —
the engine, the API, the demo and the workers all run without it. Only
`tests/test_encrypted_db.py` and `tests/test_backup.py` will fail.

---

## 3. Quick start (zero credentials)

Nothing below needs an API key, an account, or a bank. The defaults are
`MICROINVEST_BANK=simulated`, `MICROINVEST_BROKER=simulated` and simulated
payments, so a fresh clone runs end to end.

**Windows (PowerShell):**

```powershell
git clone https://github.com/Beetlezilla/micro-invest-engine.git
cd micro-invest-engine

py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

.venv\Scripts\python.exe run_demo.py
```

**macOS / Linux:**

```bash
git clone https://github.com/Beetlezilla/micro-invest-engine.git
cd micro-invest-engine

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

.venv/bin/python run_demo.py
```

### What you should see

`run_demo.py` creates a throwaway `demo.db`, injects eight fake card purchases,
and runs one full pipeline cycle. The output ends with something like:

```
One background cycle: {'ingested': 8, 'intents_created': 6, 'intents_skipped': 2,
 'funding_batches': 1, 'funded': '17.73', 'orders': 6, 'intents_filled': 6}

Decisions (note the parent-company mappings):
  £ 100.00  AMAZON.CO.UK*ORDER 4029-11   Amazon                    invest £10.00 -> filled
  £   4.10  COSTA COFFEE 40112           Costa (Coca-Cola)         invest £1.00 -> filled
  £  23.00  PRIMARK 104 LEEDS            Primark (AB Foods)        invest £2.30 -> filled
  £   2.80  THE LOCAL COFFEE CO          unmapped                  skipped: unmapped_merchant
  £  42.00  TEMU.COM LONDON              Temu (PDD Holdings)       skipped: low_confidence_mapping
...
Total portfolio value: £17.71
```

The two skips are the point as much as the fills: every rejected purchase
records *why*.

### The API, also with zero credentials

```powershell
# Windows
.venv\Scripts\python.exe -m uvicorn "microinvest.api.main:create_app" --factory --host 127.0.0.1 --port 8000
```

```bash
# macOS / Linux
.venv/bin/python -m uvicorn "microinvest.api.main:create_app" --factory --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000/docs> for the OpenAPI UI, or
<http://127.0.0.1:8000/app> for the dashboard. Drive it with:

```bash
# a £100 Amazon purchase appears in the simulated bank feed
curl -X POST http://127.0.0.1:8000/simulate/purchase \
  -H "Content-Type: application/json" \
  -d '{"descriptor": "AMAZON.CO.UK*ORDER", "amount": "100.00"}'

# run the pipeline: ingest -> rules -> fund -> batch -> execute
curl -X POST http://127.0.0.1:8000/run-cycle

# see the resulting position
curl http://127.0.0.1:8000/portfolio

# move the slider to 5%
curl -X PUT http://127.0.0.1:8000/rules \
  -H "Content-Type: application/json" -d '{"invest_pct": 5}'
```

With `MICROINVEST_AUTH` unset (the default), the API runs as a single seeded
owner account with no login. Turn auth on before letting anything else reach it.

To run the background scheduler instead of poking `/run-cycle` by hand:

```bash
.venv/bin/python -m microinvest.workers.run     # Windows: .venv\Scripts\python.exe -m ...
```

---

## 4. Prerequisites

| Thing | Version | Notes |
|---|---|---|
| Python | **3.10 or newer**; developed and tested on **3.13** | The code uses `X \| None` annotations evaluated at runtime, so 3.9 will not work. CI-equivalent run: 101 tests pass on 3.13. |
| git | any recent version | For cloning. |
| A C compiler | not required | All dependencies install from wheels. |

Python dependencies (`requirements.txt`): FastAPI, uvicorn, SQLAlchemy 2,
APScheduler, httpx, PyJWT, cryptography, sqlcipher3-wheels, pytest. All are free
and open source. There are no paid dependencies.

---

## 5. Configuration reference

Configuration comes from environment variables. On startup,
`microinvest/config.py` also reads an optional file at **`secrets/.env`**
(`KEY=value` per line, `#` comments allowed). Real environment variables win
over the file.

`secrets/` is gitignored, so the template lives in the repo root as
**`env.example.txt`**. Copy it into place and edit:

```powershell
# Windows
mkdir secrets -Force
copy env.example.txt secrets\.env
```

```bash
# macOS / Linux
mkdir -p secrets
cp env.example.txt secrets/.env
```

**Leaving every value blank (or having no `secrets/.env` at all) gives you a
fully simulated instance.** Every variable below is optional in the sense that
the app starts without it; the "Required?" column says when a variable becomes
mandatory.

### Core

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `MICROINVEST_DB` | No | `sqlite:///microinvest.db` | SQLAlchemy database URL. Any SQLAlchemy-supported backend; SQLite is the tested one. `sqlite:///:memory:` works for throwaway runs. |
| `MICROINVEST_BANK` | No | `simulated` | Transaction source: `simulated`, `enablebanking`, `gocardless`, or `plaid`. Any unrecognised value falls back to `simulated`. |
| `MICROINVEST_BROKER` | No | `simulated` | Execution/pricing: `simulated` (fake price table), `liveprice` (real Yahoo Finance quotes, simulated fills, no API key needed), or `wealthkernel` (skeleton — raises on use). Unrecognised values fall back to `simulated`. |
| `MICROINVEST_FUNDING` | No | `pull` | `pull` = the product default: the day's intents are taken as one batched simulated auto-debit. `wallet` = pre-funded test mode where you top up a balance via `POST /wallet/topup`. |
| `MICROINVEST_INGEST_MINUTES` | No | `60` | Scheduler interval for ingest + rules evaluation (`python -m microinvest.workers.run`). |
| `MICROINVEST_FUND_MINUTES` | No | `1440` | Scheduler interval for the funding step. |
| `MICROINVEST_EXECUTE_MINUTES` | No | `1440` | Scheduler interval for order execution. |

### Authentication

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `MICROINVEST_AUTH` | No | `off` | `on` / `true` / `1` enables password + TOTP login, the invite-code registration flow, and the session-cookie gate on every route except `/`, `/login*`, `/logout`, `/register`, `/ingest/push` and `/links/callback`. **Off means no login at all** — everything runs as the seeded owner account. |
| `MICROINVEST_SESSION_SECRET` | No, but set it if `MICROINVEST_AUTH=on` | a random value generated per process | HMAC key for signing session cookies. If you leave it unset, every restart invalidates all sessions and logs everyone out. Use a long random hex string. |

Passwords are stored as PBKDF2-HMAC-SHA256 with 200,000 iterations. TOTP is
RFC 6238, standard library only — no external auth service, no account to sign
up for. Accounts after the first are created by single-use invite code
(`POST /admin/invites`).

### Database encryption (Windows only)

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `MICROINVEST_DB_ENCRYPTION` | No | `off` | `on` / `true` / `1` opens the SQLite file through SQLCipher (AES-256). The key is generated on first use and stored only as a Windows DPAPI blob bound to your Windows user on that machine. **Do not enable this on macOS or Linux — it will fail at import.** |
| `MICROINVEST_DB_KEY_FILE` | No | `secrets/db.key` | Where the DPAPI-wrapped key blob lives. Copying this file to another machine or another Windows account will not work; use the backup tool ([section 8](#8-backup-and-moving-to-another-machine)). |

### Bank provider — Enable Banking

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `ENABLEBANKING_APP_ID` | **Yes, if `MICROINVEST_BANK=enablebanking`** | none | Your Enable Banking application ID. Used as the JWT `kid`. Missing → `EnableBankingError` at startup. |
| `ENABLEBANKING_KEY_PATH` | **Yes, if `MICROINVEST_BANK=enablebanking`** | none | Path to the RSA private key `.pem` you downloaded from their control panel. Read at startup; a bad path raises immediately. |
| `MICROINVEST_LINK_REDIRECT` | No | `http://127.0.0.1:8000/links/callback` | The redirect URL sent to the bank. Must match a URL registered with Enable Banking and must be reachable by the browser you authorise in. |

### Bank provider — GoCardless Bank Account Data

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `GOCARDLESS_SECRET_ID` | **Yes, if `MICROINVEST_BANK=gocardless`** | none | Missing → `GoCardlessError` at startup. |
| `GOCARDLESS_SECRET_KEY` | **Yes, if `MICROINVEST_BANK=gocardless`** | none | Same. |
| `GOCARDLESS_REDIRECT_URL` | No | `http://127.0.0.1:8000/docs` | Where the bank returns the user after authorising a requisition. |

### Bank provider — Plaid

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `PLAID_CLIENT_ID` | **Yes, if `MICROINVEST_BANK=plaid`** | none | Missing → `PlaidError` at startup. |
| `PLAID_SECRET` | **Yes, if `MICROINVEST_BANK=plaid`** | none | Use the secret matching your chosen environment. |
| `PLAID_ENV` | No | `sandbox` | `sandbox` or `production`. Anything else is used verbatim as the API base URL. `POST /links/plaid/sandbox` only works when this is `sandbox`. |

### Broker — WealthKernel (skeleton)

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `WEALTHKERNEL_API_KEY` | Only if `MICROINVEST_BROKER=wealthkernel` | none | The adapter is unimplemented. With both variables set it raises `NotImplementedError`; without them, `WealthKernelNotConfigured`. Leave the broker on `simulated` or `liveprice`. |
| `WEALTHKERNEL_PORTFOLIO_ID` | Same | none | Same. |

### Push ingest (iPhone Shortcut)

| Variable | Required? | Default | What it does |
|---|---|---|---|
| `MICROINVEST_PUSH_TOKEN` | No | none | A global shared secret accepted in the `X-Push-Token` header on `POST /ingest/push`, mapped to the owner account. If it is unset **and** no user has a per-user push token, `/ingest/push` returns `503 push ingestion not configured`. Registered users get their own token automatically (shown once at registration), which is the better mechanism. Treat this like a password: generate it randomly, e.g. `python -c "import secrets;print(secrets.token_hex(16))"`. |

---

## 6. Optional: connecting a real bank

You do not need this to evaluate the project. Only do it if you want your own
real transactions flowing in — and re-read the disclaimer first.

Three Open Banking / aggregation providers are implemented. **Each needs your
own developer account; the repository ships no credentials and the author's
accounts are not usable by anyone else.**

| Provider | Cost | Sandbox? | Signup status | Notes |
|---|---|---|---|---|
| **Enable Banking** (`enablebanking`) | Free "Restricted Production" tier for accounts you link yourself | Yes | Self-serve at <https://enablebanking.com> | The current recommended route. Register an application in their control panel, download the RSA private key (`.pem`), note the application ID. Covers UK and EEA banks. |
| **GoCardless Bank Account Data** (`gocardless`) | Free tier historically | Yes (`SANDBOXFINANCE_SFIN0000`) | **Closed to new signups since 2025.** | The adapter is kept for grandfathered accounts. If you do not already have access, you cannot get it. |
| **Plaid** (`plaid`) | Sandbox free; production is paid and gated behind Plaid's approval | Yes — fake banks, instant keys | Self-serve at <https://dashboard.plaid.com> for sandbox | Good for testing the ingest path without a real bank. `POST /links/plaid/sandbox` links a fake institution without the Link UI. |

Example, Enable Banking:

1. Register an application, download the `.pem`, note the app ID.
2. Put the `.pem` somewhere outside version control — `secrets/` is gitignored —
   and set in `secrets/.env`:
   ```
   MICROINVEST_BANK=enablebanking
   ENABLEBANKING_APP_ID=YOUR-APPLICATION-ID
   ENABLEBANKING_KEY_PATH=secrets/YOUR-KEY.pem
   ```
3. Start the API, then `GET /links/enablebanking/banks?country=GB` to find your
   bank's exact name.
4. `POST /links/enablebanking {"bank_name": "..."}` → open the returned `url`,
   authorise → the bank redirects to `/links/callback`, which finishes the link.
5. Run the workers so ingestion happens on a schedule:
   `python -m microinvest.workers.run`

**Consent expires.** PSD2 access is granted for a limited window — the adapter
requests the maximum 90 days (`ACCESS_DAYS = 90`). When it lapses, ingestion
simply stops returning transactions and you must repeat the authorisation flow.
Budget for re-consenting roughly every three months; there is no way around it.

Credits and refunds are handled: money-in transactions arrive negative and the
rules engine skips them as `not_a_purchase`, so a refund never triggers an
investment and never reverses one.

---

## 7. Optional: remote access from your phone

The push-ingest flow (an iOS Shortcut firing on every Apple Pay transaction)
needs your machine to be reachable from the phone. The reference deployment
uses [Tailscale](https://tailscale.com) — free for personal use — with a
deliberate split:

- the **dashboard** stays on the private tailnet only, and
- **only** `/ingest/push` is exposed to the public internet, because iOS
  Shortcuts automations do not reliably have the VPN up at the moment a card is
  tapped.

Assuming the API is listening on `127.0.0.1:8000`:

```bash
# 1. Dashboard, private to your tailnet, on port 8443.
#    Reachable at https://<your-machine>.<your-tailnet>.ts.net:8443/app
tailscale serve --bg --https=8443 http://127.0.0.1:8000

# 2. Ingest endpoint ONLY, public on port 443.
#    Reachable at https://<your-machine>.<your-tailnet>.ts.net/ingest/push
tailscale funnel --bg --https=443 --set-path=/ingest/push http://127.0.0.1:8000/ingest/push

# check exactly what is exposed, and to whom
tailscale serve status
```

Substitute your own MagicDNS name (`tailscale status` shows it). Funnel must be
enabled for your tailnet in the Tailscale admin console first, and Funnel only
permits ports 443, 8443 and 10000. To tear the public route down again:

```bash
tailscale funnel --https=443 --set-path=/ingest/push off
```

### Warnings, plainly

- **`tailscale funnel` publishes that route to the entire internet.** Anyone who
  learns or guesses your `.ts.net` hostname can send requests to it. `tailscale
  serve` does not — it is tailnet-only.
- Once funnelled, **the push token is the only thing protecting ingest.**
  `POST /ingest/push` is explicitly excluded from the auth middleware because it
  carries its own bearer check. Generate the token randomly, never commit it,
  and rotate it if it is ever shared or pasted anywhere.
- Expose `/ingest/push` and nothing else. Do not funnel the whole app: `/app`,
  `/admin/*` and `/docs` must not be publicly reachable.
- **Never publish your own hostname or tailnet name in a public repository.**
  It identifies a live machine on your home network. Use placeholders like
  `<your-machine>.<your-tailnet>.ts.net`, as this repo does throughout.
- Both commands run in the background and persist across reboots (`--bg`), so
  re-audit them periodically with `tailscale serve status`.

### If you do not want Tailscale

Nothing in the engine depends on it.

- **Local only:** keep uvicorn on `--host 127.0.0.1` and use the machine's own
  browser. The demo, the API, the dashboard and the tests all work this way.
- **Same Wi-Fi:** bind to your LAN (`--host 0.0.0.0`) and reach it at
  `http://<your-lan-ip>:8000`. This is plain HTTP with no login unless you set
  `MICROINVEST_AUTH=on` — only acceptable on a network you trust.
- **SSH tunnel:** `ssh -L 8000:127.0.0.1:8000 you@your-host` from another
  machine you control.
- **Your own reverse proxy:** terminate TLS with Caddy/nginx and a real
  certificate, and put the same restriction in place — publish `/ingest/push`
  only, keep everything else behind your VPN or an IP allowlist.
- **No phone at all:** drive the engine from a bank poll
  (`python -m microinvest.workers.run`) or from `/simulate/purchase`.

`TESTER_SETUP.md` is the onboarding sheet the reference deployment hands to
testers, with the hostname redacted. Treat it as a template.

---

## 8. Backup and moving to another machine

**Windows only** — the tool DPAPI-unwraps the database key, and DPAPI does not
exist on macOS or Linux. It also imports `sqlcipher3` unconditionally, even when
the database is unencrypted.

Because the database key is bound to *your Windows account on this machine*, a
plain file copy of `microinvest.db` + `secrets/db.key` is unrecoverable
elsewhere. Use the `.mib` backup format instead:

```powershell
# On the old PC. You will be prompted for a passphrase (minimum 8 characters).
.venv\Scripts\python.exe -m microinvest.backup export microinvest-backup.mib
```

The `.mib` file is a single passphrase-encrypted archive (PBKDF2-HMAC-SHA256,
600,000 iterations → Fernet/AES) containing:

- a consistent point-in-time snapshot of `microinvest.db`, taken with SQLCipher's
  online backup API so it is safe to run while the server is up;
- the raw database key, re-wrapped under your passphrase (the machine-bound
  DPAPI blob itself is deliberately excluded — it is useless elsewhere);
- everything else in `secrets/` — **including `.env` and any provider `.pem`
  files**. Treat the `.mib` as if it were those secrets, because it is.

Nothing in it is readable without the passphrase. If you lose the passphrase the
backup is gone; there is no recovery path.

```powershell
# On the new PC: copy the project folder (without .venv), reinstall, then:
.venv\Scripts\python.exe -m microinvest.backup restore microinvest-backup.mib
```

Restore re-wraps the database key with the **new** machine's DPAPI, so the
database opens as your Windows user there. It refuses to run if `microinvest.db`
already exists — pass `--force` to overwrite deliberately.

Also remember to redo the machine-specific parts by hand: reinstall Tailscale
under the same account, re-run the `serve`/`funnel` commands from
[section 7](#7-optional-remote-access-from-your-phone), and recreate whatever
auto-start mechanism you use. The iPhone Shortcut URL only changes if the new
machine gets a different Tailscale name.

On **macOS/Linux**, back up by copying `microinvest.db` (stop the server first,
or use `sqlite3 microinvest.db ".backup out.db"`) together with the `secrets/`
directory, and encrypt the result yourself.

---

## 9. Running the tests

```powershell
# Windows
.venv\Scripts\python.exe -m pytest -q
```

```bash
# macOS / Linux
.venv/bin/python -m pytest -q
```

On Windows: **101 tests, roughly 8 seconds**, no network access and no
credentials required — every adapter test drives a stubbed `httpx` transport.

**On macOS/Linux, `tests/test_backup.py` will fail to collect.** It imports
`microinvest.core.dpapi` at module scope and there is no platform skip marker,
so the Windows-only module blows up on import. Deselect it:

```bash
python -m pytest -q --ignore=tests/test_backup.py
```

`tests/test_encrypted_db.py` additionally needs `sqlcipher3` installed; it is
platform-independent otherwise (it passes an explicit key and never touches
DPAPI). Everything else runs unchanged on any platform.

Coverage includes the
money/ledger invariants, rules-engine decisions, order batching, idempotent
ingest, DB concurrency under WAL, multi-user isolation, auth (password, TOTP,
sessions, rate limiting), push ingest, backup round-trip, the encrypted-database
round-trip, and each bank adapter's request/response parsing.

Useful subsets:

```bash
python -m pytest tests/test_rules.py -v          # rules engine only
python -m pytest -k "auth or push" -q            # auth + ingest
```
