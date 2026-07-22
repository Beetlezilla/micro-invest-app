import pytest
from sqlalchemy import select

from microinvest.db.database import init_db, make_engine, make_session_factory
from microinvest.db.models import User
from microinvest.db.seed import DEMO_EMAIL, seed_demo


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "encrypted.db"


def _open(db_path, key):
    engine = make_engine(f"sqlite:///{db_path}", encryption_key=key)
    init_db(engine)
    return engine


def test_encrypted_db_round_trip(db_path):
    engine = _open(db_path, "a" * 64)
    factory = make_session_factory(engine)
    with factory() as session:
        seed_demo(session)
        session.commit()
    engine.dispose()

    # reopen with the right key -> data is there
    engine = _open(db_path, "a" * 64)
    with make_session_factory(engine)() as session:
        user = session.scalar(select(User).where(User.email == DEMO_EMAIL))
        assert user is not None
    engine.dispose()


def test_raw_file_contains_no_plaintext(db_path):
    engine = _open(db_path, "a" * 64)
    with make_session_factory(engine)() as session:
        seed_demo(session)
        session.commit()
    engine.dispose()

    raw = db_path.read_bytes()
    assert b"SQLite format 3" not in raw  # standard sqlite header gone
    assert DEMO_EMAIL.encode() not in raw  # no plaintext PII


def test_wrong_key_cannot_open(db_path):
    engine = _open(db_path, "a" * 64)
    with make_session_factory(engine)() as session:
        seed_demo(session)
        session.commit()
    engine.dispose()

    with pytest.raises(Exception):
        bad = make_engine(f"sqlite:///{db_path}", encryption_key="b" * 64)
        with bad.connect() as conn:
            conn.exec_driver_sql("SELECT * FROM users")


def test_non_hex_key_rejected(db_path):
    with pytest.raises(ValueError):
        make_engine(f"sqlite:///{db_path}", encryption_key="bad'key--")
