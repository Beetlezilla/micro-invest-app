import pytest

from microinvest.core.money import fmt_pounds, to_pence


def test_to_pence():
    assert to_pence("100") == 10000
    assert to_pence("99.99") == 9999
    assert to_pence("1.00") == 100
    assert to_pence(0.5) == 50


def test_to_pence_rejects_sub_penny():
    with pytest.raises(ValueError):
        to_pence("1.005")


def test_to_pence_rejects_garbage():
    with pytest.raises(ValueError):
        to_pence("ten pounds")


def test_fmt_pounds():
    assert fmt_pounds(10000) == "100.00"
    assert fmt_pounds(1050) == "10.50"
    assert fmt_pounds(5) == "0.05"
    assert fmt_pounds(-35) == "-0.35"
