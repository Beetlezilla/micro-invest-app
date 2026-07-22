"""The rules engine: pure logic, no I/O.

Given a settled purchase, the merchant mapping and the user's rule set, decide
whether to invest and how much. All amounts are integer pence.
"""

from dataclasses import dataclass, field
from enum import Enum

MIN_INVEST_PENCE = 100  # the £1 floor
CONFIDENCE_THRESHOLD = 0.8  # mappings below this are never acted on


class MinBehaviour(str, Enum):
    ROUND_UP = "round_up"  # sub-£1 results are rounded up to £1
    SKIP = "skip"  # sub-£1 results are skipped


class Action(str, Enum):
    INVEST = "invest"
    SKIP = "skip"


@dataclass(frozen=True)
class MerchantOverride:
    enabled: bool = True
    invest_pct_bps: int | None = None  # None -> use the global slider


@dataclass(frozen=True)
class RuleSet:
    invest_pct_bps: int = 1000  # basis points: 1000 = 10%
    min_behaviour: MinBehaviour = MinBehaviour.ROUND_UP
    monthly_cap_pence: int | None = None
    paused: bool = False
    merchant_overrides: dict[str, MerchantOverride] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    action: Action
    amount_pence: int = 0
    reason: str = ""


def evaluate(
    *,
    amount_pence: int,
    merchant_key: str | None,
    mapping_confidence: float | None,
    rules: RuleSet,
    month_invested_pence: int = 0,
) -> Decision:
    if rules.paused:
        return Decision(Action.SKIP, reason="paused")
    if amount_pence <= 0:
        return Decision(Action.SKIP, reason="not_a_purchase")
    if merchant_key is None:
        return Decision(Action.SKIP, reason="unmapped_merchant")
    if mapping_confidence is not None and mapping_confidence < CONFIDENCE_THRESHOLD:
        return Decision(Action.SKIP, reason="low_confidence_mapping")

    override = rules.merchant_overrides.get(merchant_key)
    if override is not None and not override.enabled:
        return Decision(Action.SKIP, reason="merchant_disabled")

    pct_bps = rules.invest_pct_bps
    if override is not None and override.invest_pct_bps is not None:
        pct_bps = override.invest_pct_bps

    amount = amount_pence * pct_bps // 10_000
    if amount < MIN_INVEST_PENCE:
        if rules.min_behaviour is MinBehaviour.SKIP:
            return Decision(Action.SKIP, reason="below_minimum")
        amount = MIN_INVEST_PENCE

    if rules.monthly_cap_pence is not None:
        remaining = rules.monthly_cap_pence - month_invested_pence
        if remaining < MIN_INVEST_PENCE:
            return Decision(Action.SKIP, reason="monthly_cap_reached")
        amount = min(amount, remaining)

    return Decision(Action.INVEST, amount_pence=amount, reason="ok")
