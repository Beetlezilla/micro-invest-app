"""Enable Banking (Open Banking AIS) adapter — the Phase 1 transaction feed.

Chosen July 2026 after GoCardless closed Bank Account Data to new signups.
Enable Banking's free "Restricted Production" tier gives real data for
accounts you link yourself — exactly the Phase 1 use case.

Setup:
  1. Sign up at https://enablebanking.com -> Control Panel -> register an
     application. Download the RSA private key (.pem) it gives you and note
     the application ID.
  2. Set ENABLEBANKING_APP_ID, ENABLEBANKING_KEY_PATH (path to the .pem),
     and MICROINVEST_BANK=enablebanking.
  3. POST /links/enablebanking with your bank's name -> open the returned
     url -> authorise -> the redirect lands on GET /links/callback which
     completes the link automatically.

Auth: every request carries a short-lived JWT signed RS256 with your private
key (kid = application ID). Amount direction comes from credit_debit_indicator
(DBIT = money out = spend, positive for the engine; CRDT = money in, negative,
which the rules engine skips as not_a_purchase).
"""

import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import jwt as pyjwt

from .base import BankFeedProvider, BankTransaction

API_BASE = "https://api.enablebanking.com"
TOKEN_TTL_SECONDS = 3600
ACCESS_DAYS = 90  # PSD2 consent window


class EnableBankingError(Exception):
    pass


def _parse_when(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


class EnableBankingFeed(BankFeedProvider):
    provider_name = "enablebanking"

    def __init__(
        self,
        application_id: str | None,
        private_key_pem: str | None,
        base_url: str = API_BASE,
        transport: httpx.BaseTransport | None = None,
    ):
        if not application_id or not private_key_pem:
            raise EnableBankingError(
                "Enable Banking credentials missing - set ENABLEBANKING_APP_ID and "
                "ENABLEBANKING_KEY_PATH (register at https://enablebanking.com)"
            )
        self._application_id = application_id
        self._private_key_pem = private_key_pem
        self._http = httpx.Client(base_url=base_url, timeout=30.0, transport=transport)
        self._token: str | None = None
        self._token_expires_at = 0.0

    def _headers(self) -> dict:
        now = time.time()
        if self._token is None or now > self._token_expires_at - 60:
            payload = {
                "iss": "enablebanking.com",
                "aud": "api.enablebanking.com",
                "iat": int(now),
                "exp": int(now) + TOKEN_TTL_SECONDS,
            }
            self._token = pyjwt.encode(
                payload,
                self._private_key_pem,
                algorithm="RS256",
                headers={"kid": self._application_id},
            )
            self._token_expires_at = now + TOKEN_TTL_SECONDS
        return {"Authorization": f"Bearer {self._token}"}

    def _get(self, path: str, params: dict | None = None) -> dict:
        response = self._http.get(path, params=params, headers=self._headers())
        response.raise_for_status()
        return response.json()

    def _post(self, path: str, payload: dict) -> dict:
        response = self._http.post(path, json=payload, headers=self._headers())
        response.raise_for_status()
        return response.json()

    def list_banks(self, country: str = "GB") -> list[dict]:
        """Available banks (ASPSPs) — the exact `name` is needed for start_auth."""
        data = self._get("/aspsps", params={"country": country})
        return [
            {"name": a.get("name"), "country": a.get("country")}
            for a in data.get("aspsps", [])
        ]

    def start_auth(
        self,
        redirect_url: str,
        bank_name: str,
        country: str = "GB",
        psu_type: str = "personal",
    ) -> dict:
        valid_until = datetime.now(timezone.utc) + timedelta(days=ACCESS_DAYS)
        data = self._post(
            "/auth",
            {
                "aspsp": {"name": bank_name, "country": country},
                "access": {"valid_until": valid_until.strftime("%Y-%m-%dT%H:%M:%SZ")},
                "state": uuid.uuid4().hex,
                "redirect_url": redirect_url,
                "psu_type": psu_type,
            },
        )
        return {"url": data["url"], "authorization_id": data.get("authorization_id")}

    def create_session(self, code: str) -> dict:
        """Exchange the code from the redirect for a session. The session id
        becomes BankLink.link_ref."""
        data = self._post("/sessions", {"code": code})
        accounts = data.get("accounts", [])
        # accounts may be objects ({uid: ...}) on creation or plain uid strings
        uids = [a["uid"] if isinstance(a, dict) else a for a in accounts]
        return {"session_id": data["session_id"], "account_uids": uids}

    def fetch_settled_transactions(self, link_ref: str) -> list[BankTransaction]:
        session_data = self._get(f"/sessions/{link_ref}")
        accounts = session_data.get("accounts", [])
        uids = [a["uid"] if isinstance(a, dict) else a for a in accounts]
        out: list[BankTransaction] = []
        for account_uid in uids:
            continuation_key = None
            while True:
                params = {"transaction_status": "BOOK"}
                if continuation_key:
                    params["continuation_key"] = continuation_key
                data = self._get(f"/accounts/{account_uid}/transactions", params=params)
                for tx in data.get("transactions", []):
                    parsed = self._to_bank_transaction(tx)
                    if parsed is not None:
                        out.append(parsed)
                continuation_key = data.get("continuation_key")
                if not continuation_key:
                    break
        return out

    @staticmethod
    def _to_bank_transaction(tx: dict) -> BankTransaction | None:
        if tx.get("status") and tx["status"] != "BOOK":
            return None  # pending amounts change; settled only
        provider_tx_id = tx.get("entry_reference") or tx.get("transaction_id")
        if not provider_tx_id:
            return None  # no stable id -> cannot dedupe safely, drop it

        amount = Decimal(tx["transaction_amount"]["amount"])
        indicator = tx.get("credit_debit_indicator")
        if indicator is not None:
            pence = int((abs(amount) * 100).to_integral_value())
            if indicator == "CRDT":  # money in -> engine skips as not_a_purchase
                pence = -pence
        else:  # no indicator: assume bank-perspective signed amount (spend negative)
            pence = int((-amount * 100).to_integral_value())

        creditor = tx.get("creditor") or {}
        remittance = tx.get("remittance_information") or []
        descriptor = (
            creditor.get("name")
            or (" ".join(remittance).strip() if remittance else "")
            or "UNKNOWN"
        ).strip()
        when = tx.get("booking_date") or tx.get("transaction_date") or tx.get("value_date")
        return BankTransaction(
            provider_tx_id=str(provider_tx_id),
            raw_descriptor=descriptor,
            amount_pence=pence,
            currency=tx["transaction_amount"]["currency"],
            settled_at=_parse_when(when),
        )
