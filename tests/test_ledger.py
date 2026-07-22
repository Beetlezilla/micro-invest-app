import pytest

from microinvest.core.ledger import (
    CASH_RESERVED,
    EXTERNAL,
    INVESTED,
    Posting,
    balance,
    funding_posting,
    investment_posting,
)


def test_postings_balance_to_zero():
    for posting in (funding_posting(1000), investment_posting(1000)):
        assert sum(delta for _, delta in posting.lines) == 0


def test_unbalanced_posting_rejected():
    with pytest.raises(ValueError):
        Posting(((EXTERNAL, -100), (CASH_RESERVED, 99)))


def test_fund_then_invest_flow():
    lines = list(funding_posting(1359).lines) + list(investment_posting(1359).lines)
    assert balance(lines, EXTERNAL) == -1359
    assert balance(lines, CASH_RESERVED) == 0
    assert balance(lines, INVESTED) == 1359


def test_zero_amount_rejected():
    with pytest.raises(ValueError):
        funding_posting(0)
