"""Phase 1 scheduler: ingest+evaluate hourly, fund and execute daily
(intervals configurable via MICROINVEST_*_MINUTES)."""

import logging

from apscheduler.schedulers.background import BackgroundScheduler

from ..config import Settings
from .pipeline import evaluate, execute, fund, ingest

log = logging.getLogger("microinvest.scheduler")


def build_scheduler(session_factory, bank, funding, broker, settings: Settings) -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="UTC")

    def in_session(fn):
        def job():
            with session_factory() as session:
                fn(session)
                session.commit()

        return job

    def job_ingest_evaluate(session):
        ingested = ingest(session, bank)
        created, skipped = evaluate(session)
        log.info("ingest: %d transactions, %d intents (+%d skipped)", ingested, created, skipped)

    def job_fund(session):
        batches, funded_pence, deferred = fund(session, funding)
        log.info("fund: %d batches, %dp reserved, %d deferred", batches, funded_pence, deferred)

    def job_execute(session):
        orders, filled = execute(session, broker)
        log.info("execute: %d orders, %d intents filled", orders, filled)

    scheduler.add_job(
        in_session(job_ingest_evaluate), "interval",
        minutes=settings.ingest_minutes, id="ingest_evaluate",
    )
    scheduler.add_job(
        in_session(job_fund), "interval", minutes=settings.fund_minutes, id="fund"
    )
    scheduler.add_job(
        in_session(job_execute), "interval", minutes=settings.execute_minutes, id="execute"
    )
    return scheduler
