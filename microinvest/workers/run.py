"""Run the Phase 1 background workers:

    python -m microinvest.workers.run

Reads configuration from the environment (see microinvest/config.py), runs
one full cycle immediately for feedback, then hands off to the scheduler.
"""

import logging
import time

from ..config import Settings, build_bank, build_broker, build_funding, db_encryption_key
from ..db.database import init_db, make_engine, make_session_factory
from ..db.seed import seed_demo, seed_mappings
from .pipeline import run_cycle
from .scheduler import build_scheduler

log = logging.getLogger("microinvest.run")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = Settings.from_env()
    engine = make_engine(settings.db_url, encryption_key=db_encryption_key(settings))
    init_db(engine)
    session_factory = make_session_factory(engine)
    with session_factory() as session:
        seed_demo(session)
        seed_mappings(session)
        session.commit()

    bank = build_bank(settings)
    broker = build_broker(settings)
    funding = build_funding(settings)

    with session_factory() as session:
        summary = run_cycle(session, bank=bank, funding=funding, broker=broker)
        log.info("initial cycle: %s", summary.to_dict())

    scheduler = build_scheduler(session_factory, bank, funding, broker, settings)
    scheduler.start()
    log.info(
        "workers running (bank=%s broker=%s funding=%s) - Ctrl+C to stop",
        settings.bank_provider, settings.broker_provider, settings.funding_mode,
    )
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        scheduler.shutdown()


if __name__ == "__main__":
    main()
