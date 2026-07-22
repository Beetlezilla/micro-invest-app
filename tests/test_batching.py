from microinvest.core.batching import allocate, quantity_micro


def test_ten_pounds_of_amzn():
    # £10 at £175/share = 0.0571428... shares, rounded half-up in micro-shares
    assert quantity_micro(1000, 17500) == 57143


def test_whole_share():
    assert quantity_micro(17500, 17500) == 1_000_000


def test_allocations_preserve_amounts():
    intents = [("a", 1000), ("b", 250), ("c", 100)]
    allocations = allocate(17500, intents)
    assert [a.amount_pence for a in allocations] == [1000, 250, 100]
    assert all(a.quantity_micro > 0 for a in allocations)
    # order quantity is defined as the sum of its allocations — always consistent
    assert sum(a.quantity_micro for a in allocations) == quantity_micro(
        1000, 17500
    ) + quantity_micro(250, 17500) + quantity_micro(100, 17500)
