"""One-command demo of the seamless product experience.

Seeds a demo user (10% slider, £1 minimum, seamless auto-pull funding),
injects a day of simulated card spending, and runs one pipeline cycle:
purchases are detected, mapped to their listed parent company, the day's
investments are taken as ONE batched (simulated) payment, and fractional
positions appear. No wallet, no top-ups, no user interaction.

    python run_demo.py
"""

import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from sqlalchemy import select

from microinvest.adapters.bank.simulated import SimulatedBankFeed
from microinvest.adapters.broker.simulated import SimulatedBroker
from microinvest.adapters.payments.simulated import SimulatedPayments
from microinvest.core.batching import MICRO
from microinvest.core.ledger import CASH_RESERVED, EXTERNAL, INVESTED
from microinvest.core.money import fmt_pounds, to_pence
from microinvest.db.database import init_db, make_engine, make_session_factory
from microinvest.db.models import InvestmentIntent, Order, Transaction
from microinvest.db.queries import cash_balances, positions
from microinvest.db.seed import DEMO_LINK_REF, seed_demo, seed_mappings
from microinvest.workers.funding import PullFunding
from microinvest.workers.pipeline import mapping_set, run_cycle

DB_PATH = Path(__file__).parent / "demo.db"

PURCHASES = [
    ("AMAZON.CO.UK*ORDER 4029-11", "100.00"),
    ("GREGGS 0871 LEEDS", "3.50"),
    ("NETFLIX.COM", "15.99"),
    ("COSTA COFFEE 40112", "4.10"),
    ("PRIMARK 104 LEEDS", "23.00"),
    ("DOMINOS PIZZA LEEDS", "18.40"),
    ("THE LOCAL COFFEE CO", "2.80"),
    ("TEMU.COM LONDON", "42.00"),
]


def main():
    if DB_PATH.exists():
        DB_PATH.unlink()
    engine = make_engine(f"sqlite:///{DB_PATH}")
    init_db(engine)
    session_factory = make_session_factory(engine)

    bank = SimulatedBankFeed(seed=42)
    broker = SimulatedBroker()
    payments = SimulatedPayments()
    funding = PullFunding(payments)

    with session_factory() as session:
        user = seed_demo(session)
        seed_mappings(session)
        session.commit()

        print("Micro Invest — seamless demo")
        print("Rules: 10% slider · £1 minimum (round up) · auto-pull funding\n")

        print("Simulated card feed:")
        for descriptor, amount in PURCHASES:
            bank.inject(DEMO_LINK_REF, descriptor, to_pence(amount))
            print(f"  £{amount:>7}  {descriptor}")

        summary = run_cycle(session, bank=bank, funding=funding, broker=broker)
        print("\nOne background cycle:", summary.to_dict())

        print("\nDecisions (note the parent-company mappings):")
        rows = session.execute(
            select(Transaction, InvestmentIntent)
            .join(InvestmentIntent, InvestmentIntent.transaction_id == Transaction.id)
            .order_by(Transaction.settled_at, Transaction.id)
        ).all()
        for tx, intent in rows:
            merchant = f"{tx.merchant_display}" if tx.ticker else "unmapped"
            if intent.state == "skipped":
                outcome = f"skipped: {intent.skip_reason}"
            else:
                outcome = f"invest £{fmt_pounds(intent.amount_pence)} -> {intent.state}"
            print(f"  £{fmt_pounds(tx.amount_pence):>7}  {tx.raw_descriptor:<28} {merchant:<28} {outcome}")

        print("\nFunding (one batched pull, not per-purchase):")
        for user_ref, amount in payments.pulls:
            print(f"  pulled £{fmt_pounds(amount)} in a single (simulated) payment")

        print("\nOrders (batched per instrument):")
        for order in session.scalars(select(Order).order_by(Order.ticker)):
            qty = order.quantity_micro / MICRO
            print(
                f"  {order.ticker:<7} £{fmt_pounds(order.total_amount_pence):>6} "
                f"@ £{fmt_pounds(order.price_pence)}/share -> {qty:.6f} shares  [{order.broker_ref}]"
            )

        print("\nPortfolio:")
        mappings = mapping_set(session)
        total = 0
        for pos in positions(session, user.id):
            price = broker.latest_price_pence(pos["ticker"])
            value = pos["quantity_micro"] * price // MICRO
            total += value
            print(
                f"  {pos['ticker']:<7} {mappings.display_for_ticker(pos['ticker']):<28} "
                f"{pos['quantity_micro'] / MICRO:>10.6f} sh   cost £{fmt_pounds(pos['cost_pence']):>6}   "
                f"value £{fmt_pounds(value):>6}"
            )

        balances = cash_balances(session, user.id)
        print(
            f"\nLedger: external £{fmt_pounds(balances.get(EXTERNAL, 0))} · "
            f"reserved £{fmt_pounds(balances.get(CASH_RESERVED, 0))} · "
            f"invested £{fmt_pounds(balances.get(INVESTED, 0))}"
        )
        print(f"Total portfolio value: £{fmt_pounds(total)}")


if __name__ == "__main__":
    main()
