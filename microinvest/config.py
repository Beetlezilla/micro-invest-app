"""Environment-driven settings and provider factories (Phase 1).

Providers:
  MICROINVEST_BANK     simulated | plaid | enablebanking | gocardless
  MICROINVEST_BROKER   simulated | liveprice | wealthkernel
                       (liveprice = real Yahoo Finance quotes, simulated fills)
  MICROINVEST_FUNDING  pull | wallet   (pull = seamless auto-debit, the product
                                        default; wallet = pre-funded test mode)

Enable Banking (free for your own accounts) credentials:
  ENABLEBANKING_APP_ID, ENABLEBANKING_KEY_PATH (path to the downloaded .pem)

GoCardless Bank Account Data credentials (closed to NEW signups since 2025;
kept for accounts that already have access):
  GOCARDLESS_SECRET_ID, GOCARDLESS_SECRET_KEY
"""

import os
from dataclasses import dataclass
from pathlib import Path

# Optional env file: secrets/.env at the project root (gitignored). Values
# already present in the real environment win over the file.
ENV_FILE = Path(__file__).resolve().parent.parent / "secrets" / ".env"


def _load_env_file(path: Path = ENV_FILE):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


@dataclass(frozen=True)
class Settings:
    db_url: str | None = None
    bank_provider: str = "simulated"
    broker_provider: str = "simulated"
    funding_mode: str = "pull"
    enablebanking_app_id: str | None = None
    enablebanking_key_path: str | None = None
    push_token: str | None = None  # shared secret for POST /ingest/push
    auth_enabled: bool = False  # MICROINVEST_AUTH=on -> password + TOTP MFA login
    session_secret: str | None = None
    db_encryption: bool = False  # MICROINVEST_DB_ENCRYPTION=on -> SQLCipher AES-256
    db_key_file: str | None = None  # DPAPI-wrapped key blob (default secrets/db.key)
    plaid_client_id: str | None = None
    plaid_secret: str | None = None
    plaid_env: str = "sandbox"
    link_redirect_url: str = "http://127.0.0.1:8000/links/callback"
    gocardless_secret_id: str | None = None
    gocardless_secret_key: str | None = None
    gocardless_redirect_url: str = "http://127.0.0.1:8000/docs"
    wealthkernel_api_key: str | None = None
    wealthkernel_portfolio_id: str | None = None
    ingest_minutes: int = 60
    fund_minutes: int = 1440
    execute_minutes: int = 1440

    @classmethod
    def from_env(cls) -> "Settings":
        _load_env_file()
        env = os.environ
        return cls(
            db_url=env.get("MICROINVEST_DB"),
            bank_provider=env.get("MICROINVEST_BANK", "simulated"),
            broker_provider=env.get("MICROINVEST_BROKER", "simulated"),
            funding_mode=env.get("MICROINVEST_FUNDING", "pull"),
            enablebanking_app_id=env.get("ENABLEBANKING_APP_ID"),
            enablebanking_key_path=env.get("ENABLEBANKING_KEY_PATH"),
            push_token=env.get("MICROINVEST_PUSH_TOKEN"),
            auth_enabled=env.get("MICROINVEST_AUTH", "off").lower() in ("on", "true", "1"),
            session_secret=env.get("MICROINVEST_SESSION_SECRET"),
            db_encryption=env.get("MICROINVEST_DB_ENCRYPTION", "off").lower()
            in ("on", "true", "1"),
            db_key_file=env.get("MICROINVEST_DB_KEY_FILE"),
            plaid_client_id=env.get("PLAID_CLIENT_ID"),
            plaid_secret=env.get("PLAID_SECRET"),
            plaid_env=env.get("PLAID_ENV", "sandbox"),
            link_redirect_url=env.get(
                "MICROINVEST_LINK_REDIRECT", "http://127.0.0.1:8000/links/callback"
            ),
            gocardless_secret_id=env.get("GOCARDLESS_SECRET_ID"),
            gocardless_secret_key=env.get("GOCARDLESS_SECRET_KEY"),
            gocardless_redirect_url=env.get(
                "GOCARDLESS_REDIRECT_URL", "http://127.0.0.1:8000/docs"
            ),
            wealthkernel_api_key=env.get("WEALTHKERNEL_API_KEY"),
            wealthkernel_portfolio_id=env.get("WEALTHKERNEL_PORTFOLIO_ID"),
            ingest_minutes=int(env.get("MICROINVEST_INGEST_MINUTES", "60")),
            fund_minutes=int(env.get("MICROINVEST_FUND_MINUTES", "1440")),
            execute_minutes=int(env.get("MICROINVEST_EXECUTE_MINUTES", "1440")),
        )


def db_encryption_key(settings: Settings) -> str | None:
    """Hex key for SQLCipher, unwrapped via Windows DPAPI (user-bound)."""
    if not settings.db_encryption:
        return None
    from .core.dpapi import load_or_create_key

    key_path = Path(settings.db_key_file) if settings.db_key_file else ENV_FILE.parent / "db.key"
    return load_or_create_key(key_path)


def build_bank(settings: Settings):
    if settings.bank_provider == "plaid":
        from .adapters.bank.plaid import PlaidBankFeed

        return PlaidBankFeed(
            client_id=settings.plaid_client_id,
            secret=settings.plaid_secret,
            environment=settings.plaid_env,
        )
    if settings.bank_provider == "enablebanking":
        from pathlib import Path

        from .adapters.bank.enablebanking import EnableBankingFeed

        key_pem = None
        if settings.enablebanking_key_path:
            key_pem = Path(settings.enablebanking_key_path).read_text(encoding="utf-8")
        return EnableBankingFeed(
            application_id=settings.enablebanking_app_id,
            private_key_pem=key_pem,
        )
    if settings.bank_provider == "gocardless":
        from .adapters.bank.gocardless import GoCardlessBankFeed

        return GoCardlessBankFeed(
            secret_id=settings.gocardless_secret_id,
            secret_key=settings.gocardless_secret_key,
        )
    from .adapters.bank.simulated import SimulatedBankFeed

    return SimulatedBankFeed()


def build_broker(settings: Settings):
    if settings.broker_provider == "liveprice":
        from .adapters.broker.liveprice import LivePricedBroker

        return LivePricedBroker()
    if settings.broker_provider == "wealthkernel":
        from .adapters.broker.wealthkernel import WealthKernelBroker

        return WealthKernelBroker(
            api_key=settings.wealthkernel_api_key,
            portfolio_id=settings.wealthkernel_portfolio_id,
        )
    from .adapters.broker.simulated import SimulatedBroker

    return SimulatedBroker()


def build_funding(settings: Settings):
    from .workers.funding import PullFunding, WalletFunding

    if settings.funding_mode == "wallet":
        return WalletFunding()
    # Seamless auto-pull: the user signs one payment mandate at onboarding, then
    # the engine batches each day's intents into a single automatic debit.
    # SimulatedPayments stands in for the real VRP provider (Phase 2).
    from .adapters.payments.simulated import SimulatedPayments

    return PullFunding(SimulatedPayments())
