"""GoCardless Bank Account Data (Open Banking AIS) adapter — the real Phase 1
transaction feed.

Setup:
  1. Free account at https://bankaccountdata.gocardless.com -> user secrets.
  2. Set GOCARDLESS_SECRET_ID / GOCARDLESS_SECRET_KEY, MICROINVEST_BANK=gocardless.
  3. POST /links/gocardless (sandbox institution by default), open the returned
     link, authorise the bank, then POST /links/gocardless/complete.

The requisition id is stored as BankLink.link_ref; fetch_settled_transactions
walks requisition -> accounts -> booked transactions. Amounts are from the
bank's perspective (spend is negative); the engine wants positive = spend, so
the sign is inverted here. Credits stay negative and the rules engine skips
them as not_a_purchase.
"""

from datetime import datetime, timezone
from decimal import Decimal

import httpx

from .base import BankFeedProvider, BankTransaction

API_BASE = "https://bankaccountdata.gocardless.com"
SANDBOX_INSTITUTION = "SANDBOXFINANCE_SFIN0000"


class GoCardlessError(Exception):
    pass


def _parse_when(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


class GoCardlessBankFeed(BankFeedProvider):
    provider_name = "gocardless"

    def __init__(
        self,
        secret_id: str | None,
        secret_key: str | None,
        base_url: str = API_BASE,
        transport: httpx.BaseTransport | None = None,
    ):
        if not secret_id or not secret_key:
            raise GoCardlessError(
                "GoCardless credentials missing - set GOCARDLESS_SECRET_ID and "
                "GOCARDLESS_SECRET_KEY (free tier: https://bankaccountdata.gocardless.com)"
            )
        self._secret_id = secret_id
        self._secret_key = secret_key
        self._http = httpx.Client(base_url=base_url, timeout=30.0, transport=transport)
        self._token: str | None = None

    def _headers(self) -> dict:
        if self._token is None:
            response = self._http.post(
                "/api/v2/token/new/",
                json={"secret_id": self._secret_id, "secret_key": self._secret_key},
            )
            response.raise_for_status()
            self._token = response.json()["access"]
        return {"Authorization": f"Bearer {self._token}"}

    def _get(self, path: str) -> dict:
        response = self._http.get(path, headers=self._headers())
        if response.status_code == 401:  # access token expired -> refresh once
            self._token = None
            response = self._http.get(path, headers=self._headers())
        response.raise_for_status()
        return response.json()

    def create_requisition(
        self,
        redirect_url: str,
        institution_id: str = SANDBOX_INSTITUTION,
        reference: str | None = None,
    ) -> dict:
        """Start a bank link. Returns {'requisition_id', 'link'} — the user
        opens `link` to authorise, then the requisition id becomes the
        BankLink.link_ref."""
        payload = {"redirect": redirect_url, "institution_id": institution_id}
        if reference:
            payload["reference"] = reference
        response = self._http.post(
            "/api/v2/requisitions/", json=payload, headers=self._headers()
        )
        response.raise_for_status()
        data = response.json()
        return {"requisition_id": data["id"], "link": data["link"]}

    def fetch_settled_transactions(self, link_ref: str) -> list[BankTransaction]:
        requisition = self._get(f"/api/v2/requisitions/{link_ref}/")
        out: list[BankTransaction] = []
        for account_id in requisition.get("accounts", []):
            data = self._get(f"/api/v2/accounts/{account_id}/transactions/")
            for tx in data.get("transactions", {}).get("booked", []):
                parsed = self._to_bank_transaction(tx)
                if parsed is not None:
                    out.append(parsed)
        return out

    @staticmethod
    def _to_bank_transaction(tx: dict) -> BankTransaction | None:
        provider_tx_id = tx.get("internalTransactionId") or tx.get("transactionId")
        if not provider_tx_id:
            return None  # no stable id -> cannot dedupe safely, drop it
        amount = Decimal(tx["transactionAmount"]["amount"])
        descriptor = (
            tx.get("creditorName")
            or tx.get("remittanceInformationUnstructured")
            or tx.get("debtorName")
            or "UNKNOWN"
        ).strip()
        when = tx.get("bookingDateTime") or tx.get("bookingDate")
        return BankTransaction(
            provider_tx_id=str(provider_tx_id),
            raw_descriptor=descriptor,
            amount_pence=int((-amount * 100).to_integral_value()),
            currency=tx["transactionAmount"]["currency"],
            settled_at=_parse_when(when),
        )
