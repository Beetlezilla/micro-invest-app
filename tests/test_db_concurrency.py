"""Concurrency hardening for the shared encrypted SQLite file.

The API server and the background-worker process (`microinvest.workers.run`)
open the SAME microinvest.db. Regression guards for the crash observed on
2026-07-20: a second process opening the encrypted DB while the API was live
took the server down with `sqlcipher3.dbapi2.ProgrammingError: Cannot operate
on a closed database`.

Root cause: the empty "sqlite://" URL made SQLAlchemy assume an in-memory
database and pick SingletonThreadPool (one connection per thread, closed out
from under live threads) for a file-backed DB — which corrupts the raw
SQLCipher connection under the multithreaded API.
"""

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from microinvest.config import Settings
from microinvest.db.database import make_engine, make_session_factory, init_db

KEY = "d" * 64

sqlcipher3 = pytest.importorskip("sqlcipher3")


@pytest.fixture
def encrypted_db(tmp_path):
    return tmp_path / "microinvest.db"


def test_file_engine_uses_a_real_pool_not_singleton_thread(encrypted_db):
    """The whole bug: a file-backed encrypted DB must NOT get SingletonThreadPool."""
    engine = make_engine(f"sqlite:///{encrypted_db}", encryption_key=KEY)
    assert engine.pool.__class__.__name__ == "QueuePool"
    engine.dispose()


def test_file_engine_enables_wal_and_busy_timeout(encrypted_db):
    engine = make_engine(f"sqlite:///{encrypted_db}", encryption_key=KEY)
    init_db(engine)
    raw = engine.raw_connection()
    try:
        cur = raw.driver_connection.cursor()
        assert cur.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert cur.execute("PRAGMA busy_timeout").fetchone()[0] >= 1000
    finally:
        raw.close()
        engine.dispose()


def test_plaintext_file_engine_also_hardened(tmp_path):
    """Same protections apply without encryption (workers still share the file)."""
    engine = make_engine(f"sqlite:///{tmp_path / 'plain.db'}")
    init_db(engine)
    assert engine.pool.__class__.__name__ == "QueuePool"
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar().lower() == "wal"
    engine.dispose()


def test_api_survives_a_second_process_writing_the_same_db(encrypted_db):
    """API request + an external connection writing the file concurrently — the
    exact production shape (API + workers). The server must stay up."""
    from microinvest.api.main import create_app

    url = f"sqlite:///{encrypted_db}"
    engine = make_engine(url, encryption_key=KEY)
    app = create_app(engine=engine, settings=Settings(db_url=url))
    client = TestClient(app)

    stop = threading.Event()
    writer_errors: list[Exception] = []

    def external_writer():
        # Stands in for the workers process holding its own SQLCipher connection.
        conn = sqlcipher3.connect(str(encrypted_db), check_same_thread=False)
        conn.execute(f"PRAGMA key = '{KEY}'")
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            while not stop.is_set():
                conn.execute("BEGIN IMMEDIATE")  # take the write lock
                conn.execute("UPDATE users SET name = name")
                conn.commit()
        except Exception as exc:  # pragma: no cover - only on regression
            writer_errors.append(exc)
        finally:
            conn.close()

    writer = threading.Thread(target=external_writer, daemon=True)
    writer.start()
    try:
        for _ in range(25):
            assert client.get("/me").status_code == 200  # read + commit
            r = client.post("/wallet/topup", json={"amount": "1.00"})  # write + commit
            assert r.status_code == 200, r.text
    finally:
        stop.set()
        writer.join(timeout=15)

    assert not writer_errors, writer_errors
    # And the DB is still usable after all the contention.
    with make_session_factory(engine)() as session:
        assert session.execute(text("SELECT 1")).scalar() == 1
    engine.dispose()
