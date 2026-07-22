import os

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import QueuePool, StaticPool

# The API server and the background-worker process (microinvest.workers.run)
# open the SAME SQLite file. These PRAGMAs make that concurrency safe:
#   busy_timeout — wait for a lock held by the other process/connection instead
#                  of instantly raising "database is locked".
#   WAL          — readers and a single writer proceed concurrently, so an API
#                  read no longer blocks a worker write (and vice versa).
_BUSY_TIMEOUT_MS = 10_000


class Base(DeclarativeBase):
    pass


def _apply_sqlite_pragmas(dbapi_conn, *, wal: bool) -> None:
    """Set the concurrency PRAGMAs on a freshly opened DBAPI connection.

    For SQLCipher connections this MUST run only after ``PRAGMA key`` — the key
    has to be established before any statement touches the database file.
    """
    cur = dbapi_conn.cursor()
    try:
        cur.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        if wal:
            cur.execute("PRAGMA journal_mode = WAL")
    finally:
        cur.close()


def make_engine(url: str | None = None, encryption_key: str | None = None):
    url = url or os.environ.get("MICROINVEST_DB", "sqlite:///microinvest.db")
    is_sqlite = url.startswith("sqlite")
    memory = is_sqlite and ":memory:" in url

    if is_sqlite and encryption_key:
        # AES-256 encrypted database via SQLCipher; key must be hex (safe to inline)
        import sqlcipher3

        if not encryption_key.isalnum():
            raise ValueError("encryption key must be alphanumeric (hex expected)")
        path = ":memory:" if memory else url.split("///", 1)[1]

        def creator():
            conn = sqlcipher3.connect(path, check_same_thread=False)
            conn.execute(f"PRAGMA key = '{encryption_key}'")  # must be the first statement
            _apply_sqlite_pragmas(conn, wal=not memory)
            return conn

        if memory:
            # A single shared connection holds the whole in-memory database.
            return create_engine("sqlite://", creator=creator, poolclass=StaticPool)
        # File-backed encrypted DB. The empty "sqlite://" URL would otherwise make
        # the dialect assume an in-memory database and pick SingletonThreadPool,
        # which closes connections out from under live threads — under the
        # multithreaded API (and workers sharing the file) that corrupts/segfaults
        # the raw SQLCipher connection ("Cannot operate on a closed database").
        # Force a real connection pool with per-checkout liveness checks instead.
        return create_engine(
            "sqlite://", creator=creator, poolclass=QueuePool, pool_pre_ping=True
        )

    kwargs = {}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
        if memory:
            kwargs["poolclass"] = StaticPool
        else:
            kwargs["pool_pre_ping"] = True
    engine = create_engine(url, **kwargs)
    if is_sqlite and not memory:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _record):
            _apply_sqlite_pragmas(dbapi_conn, wal=True)

    return engine


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def init_db(engine):
    from . import models  # noqa: F401  — register tables with Base.metadata

    Base.metadata.create_all(engine)
    # Lightweight additive migration for pre-existing SQLite files (create_all
    # doesn't add columns to existing tables).
    if engine.url.get_backend_name() == "sqlite":
        with engine.begin() as conn:
            columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(users)")}
            for name, ddl in (
                ("password_hash", "ALTER TABLE users ADD COLUMN password_hash VARCHAR(200)"),
                ("totp_secret", "ALTER TABLE users ADD COLUMN totp_secret VARCHAR(64)"),
                ("push_token", "ALTER TABLE users ADD COLUMN push_token VARCHAR(64)"),
                ("is_admin", "ALTER TABLE users ADD COLUMN is_admin BOOLEAN DEFAULT 0"),
            ):
                if name not in columns:
                    conn.exec_driver_sql(ddl)
