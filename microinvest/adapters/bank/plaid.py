"""Plaid bank feed adapter (UK coverage; sandbox free, production gated).

Environments: sandbox (fake banks, instant keys) and production (requires
Plaid's approval — apply in their dashboard). The BankLink.link_ref for this
provider is the Plaid access_token.

Amount convention: Plaid reports money LEAVING the account as positive —
the same convention as the engine, so no sign inversion. Deposits arrive
negative and the rules engine skips them as not_a_purchase.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal

import httpx

from .base import BankFeedProvider, BankTransaction

PLAID_ENVS = {
    "sandbox": "https://sandbox.plaid.com",
    "production": "https://production.plaid.com",
}
TRANSACTION_WINDOW_DAYS = 30
SANDBOX_INSTITUTION = "ins_109508"  # "First Platypus Bank" test institution


class PlaidError(Exception):
    def __init__(self, message: str, error_code: str = ""):
        super().__init__(message)
        self.error_code = error_code


class PlaidBankFeed(BankFeedProvider):
    provider_name = "plaid"

    def __init__(
        self,
        client_id: str | None,
        secret: str | None,
        environment: str = "sandbox",
        transport: httpx.BaseTransport | None = None,
    ):
        if not client_id or not secret:
            raise PlaidError(
                "Plaid credentials missing - set PLAID_CLIENT_ID and PLAID_SECRET "
                "(dashboard.plaid.com -> Developers -> Keys)"
            )
        base_url = PLAID_ENVS.get(environment, environment)
        self._http = httpx.Client(base_url=base_url, timeout=30.0, transport=transport)
        self._auth = {"client_id": client_id, "secret": secret}
        self.environment = environment

    def _post(self, path: str, payload: dict) -> dict:
        response = self._http.post(path, json={**self._auth, **payload})
        data = response.json()
        if response.status_code >= 400:
            raise PlaidError(
                data.get("error_message", f"HTTP {response.status_code}"),
                error_code=data.get("error_code", ""),
            )
        return data

    # --- linking -------------------------------------------------------------

    def create_sandbox_access_token(self, institution_id: str = SANDBOX_INSTITUTION) -> str:
        """Sandbox-only shortcut: mint an access token without the Link UI."""
        public = self._post(
            "/sandbox/public_token/create",
            {"institution_id": institution_id, "initial_products": ["transactions"]},
        )["public_token"]
        return self.exchange_public_token(public)

    def create_link_token(self, user_ref: str) -> str:
        """Production flow: feeds the Plaid Link widget."""
        return self._post(
            "/link/token/create",
            {
                "user": {"client_user_id": user_ref},
                "client_name": "Micro Invest",
                "products": ["transactions"],
                "country_codes": ["GB"],
                "language": "en",
            },
        )["link_token"]

    def exchange_public_token(self, public_token: str) -> str:
        return self._post("/item/public_token/exchange", {"public_token": public_token})[
            "access_token"
        ]

    # --- transactions ----------------------------------------------------------

    def fetch_settled_transactions(self, link_ref: str) -> list[BankTransaction]:
        start = (date.today() - timedelta(days=TRANSACTION_WINDOW_DAYS)).isoformat()
        end = date.today().isoformat()
        out: list[BankTransaction] = []
        offset = 0
        while True:
            data = self._post(
                "/transactions/get",
                {
                    "access_token": link_ref,
                    "start_date": start,
                    "end_date": end,
                    "options": {"count": 250, "offset": offset},
                },
            )
            batch = data.get("transactions", [])
            for tx in batch:
                parsed = self._to_bank_transaction(tx)
                if parsed is not None:
                    out.append(parsed)
            offset += len(batch)
            if not batch or offset >= data.get("total_transactions", 0):
                break
        return out

    @staticmethod
    def _to_bank_transaction(tx: dict) -> BankTransaction | None:
        if tx.get("pending"):
            return None  # settled only; the pending version has a different id
        provider_tx_id = tx.get("transaction_id")
        if not provider_tx_id:
            return None
        amount_pence = int((Decimal(str(tx["amount"])) * 100).to_integral_value())
        descriptor = (tx.get("merchant_name") or tx.get("name") or "UNKNOWN").strip()
        settled_at = datetime.fromisoformat(tx["date"])
        return BankTransaction(
            provider_tx_id=str(provider_tx_id),
            raw_descriptor=descriptor,
            amount_pence=amount_pence,
            currency=tx.get("iso_currency_code") or "GBP",
            settled_at=settled_at,
        )
