from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class RulesUpdate(BaseModel):
    invest_pct: Decimal | None = Field(None, ge=Decimal("0.5"), le=Decimal("50"))
    min_behaviour: Literal["round_up", "skip"] | None = None
    monthly_cap: Decimal | None = Field(None, ge=Decimal("1"))
    clear_monthly_cap: bool = False


class MerchantOverrideUpdate(BaseModel):
    enabled: bool = True
    invest_pct: Decimal | None = Field(None, ge=Decimal("0.5"), le=Decimal("50"))


class SimulatedPurchase(BaseModel):
    descriptor: str = Field(min_length=1, max_length=200)
    amount: Decimal = Field(gt=0)
    currency: str = "GBP"


class WalletTopup(BaseModel):
    amount: Decimal = Field(gt=0)


class RegisterBody(BaseModel):
    invite_code: str = Field(min_length=4, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=10, max_length=200)


class MappingCreate(BaseModel):
    pattern: str = Field(min_length=1, max_length=200)  # regex, case-insensitive
    display_name: str = Field(min_length=1, max_length=120)
    ticker: str = Field(min_length=1, max_length=12)
    merchant_key: str | None = None  # defaults to a slug of display_name
    confidence: float = Field(0.95, ge=0.0, le=1.0)


class MappingUpdate(BaseModel):
    enabled: bool


class GoCardlessLinkStart(BaseModel):
    institution_id: str = "SANDBOXFINANCE_SFIN0000"


class GoCardlessLinkComplete(BaseModel):
    requisition_id: str


class PushPurchase(BaseModel):
    """A purchase pushed from a phone automation (e.g. iOS Wallet trigger).
    `amount` is lenient: '4.10', '£4.10', 4.1 all accepted."""

    descriptor: str = Field(min_length=1, max_length=200)
    amount: str | float
    currency: str = "GBP"


class PlaidSandboxLink(BaseModel):
    institution_id: str = "ins_109508"  # Plaid's test bank


class EnableBankingLinkStart(BaseModel):
    bank_name: str = Field(min_length=1, max_length=120)  # exact name from /links/enablebanking/banks
    country: str = "GB"


def pct_to_bps(pct: Decimal) -> int:
    return int((pct * 100).to_integral_value())


def bps_to_pct(bps: int) -> float:
    return bps / 100
