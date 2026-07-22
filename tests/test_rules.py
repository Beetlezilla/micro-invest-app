from microinvest.core.rules import (
    Action,
    MerchantOverride,
    MinBehaviour,
    RuleSet,
    evaluate,
)


def decide(amount_pence, rules=None, merchant_key="amazon", confidence=0.98, mtd=0):
    return evaluate(
        amount_pence=amount_pence,
        merchant_key=merchant_key,
        mapping_confidence=confidence,
        rules=rules or RuleSet(),
        month_invested_pence=mtd,
    )


def test_ten_percent_of_100_pounds_is_10_pounds():
    decision = decide(10000)  # £100 at the default 10% slider
    assert decision.action is Action.INVEST
    assert decision.amount_pence == 1000  # £10


def test_slider_changes_amount():
    decision = decide(10000, RuleSet(invest_pct_bps=500))  # 5%
    assert decision.amount_pence == 500


def test_sub_minimum_rounds_up_to_one_pound():
    decision = decide(350)  # £3.50 at 10% = 35p -> rounds up
    assert decision.action is Action.INVEST
    assert decision.amount_pence == 100


def test_sub_minimum_skips_when_configured():
    rules = RuleSet(min_behaviour=MinBehaviour.SKIP)
    decision = decide(350, rules)
    assert decision.action is Action.SKIP
    assert decision.reason == "below_minimum"


def test_no_purchase_cap():
    decision = decide(100000)  # £1000 at 10% = £100, uncapped by design
    assert decision.amount_pence == 10000


def test_monthly_cap_clips():
    rules = RuleSet(monthly_cap_pence=5000)
    decision = decide(10000, rules, mtd=4500)  # £5 remaining, wants £10
    assert decision.amount_pence == 500


def test_monthly_cap_reached_skips():
    rules = RuleSet(monthly_cap_pence=5000)
    decision = decide(10000, rules, mtd=4950)  # 50p remaining < £1 minimum
    assert decision.action is Action.SKIP
    assert decision.reason == "monthly_cap_reached"


def test_paused_skips_everything():
    decision = decide(10000, RuleSet(paused=True))
    assert decision.action is Action.SKIP
    assert decision.reason == "paused"


def test_unmapped_merchant_skips():
    decision = decide(10000, merchant_key=None, confidence=None)
    assert decision.action is Action.SKIP
    assert decision.reason == "unmapped_merchant"


def test_low_confidence_mapping_skips():
    decision = decide(10000, confidence=0.5)
    assert decision.action is Action.SKIP
    assert decision.reason == "low_confidence_mapping"


def test_refund_skips():
    decision = decide(-10000)
    assert decision.action is Action.SKIP
    assert decision.reason == "not_a_purchase"


def test_merchant_disabled_override():
    rules = RuleSet(merchant_overrides={"amazon": MerchantOverride(enabled=False)})
    decision = decide(10000, rules)
    assert decision.action is Action.SKIP
    assert decision.reason == "merchant_disabled"


def test_merchant_pct_override():
    rules = RuleSet(merchant_overrides={"amazon": MerchantOverride(invest_pct_bps=2000)})
    decision = decide(10000, rules)  # 20% override beats the 10% global
    assert decision.amount_pence == 2000
