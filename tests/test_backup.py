import pytest
from sqlalchemy import select

from microinvest.backup import export, restore
from microinvest.core import dpapi
from microinvest.db.database import init_db, make_engine, make_session_factory
from microinvest.db.models import User
from microinvest.db.seed import DEMO_EMAIL, seed_demo

KEY = "c" * 64
PASSPHRASE = "migration-passphrase-1"


@pytest.fixture
def project(tmp_path):
    """A miniature project root: encrypted db + secrets."""
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    (secrets / ".env").write_text("MICROINVEST_AUTH=on\n", encoding="utf-8")
    (secrets / "provider.pem").write_text("fake pem", encoding="utf-8")
    (secrets / "db.key").write_bytes(dpapi.protect(KEY.encode()))

    engine = make_engine(f"sqlite:///{tmp_path / 'microinvest.db'}", encryption_key=KEY)
    init_db(engine)
    with make_session_factory(engine)() as session:
        seed_demo(session)
        session.commit()
    engine.dispose()
    return tmp_path


def test_export_restore_round_trip(project, tmp_path):
    backup_file = tmp_path / "backup.mib"
    manifest = export(backup_file, PASSPHRASE, root=project)
    assert "microinvest.db" in manifest
    assert any("db.key" in item for item in manifest)
    assert "secrets/.env" in manifest
    assert "secrets/provider.pem" in manifest
    assert "secrets/db.key" not in manifest  # machine-bound blob excluded

    # simulate the new PC: wipe everything
    (project / "microinvest.db").unlink()
    (project / "secrets" / ".env").unlink()
    (project / "secrets" / "db.key").unlink()

    restore(backup_file, PASSPHRASE, root=project)

    # the re-bound key opens the restored database
    key = dpapi.unprotect((project / "secrets" / "db.key").read_bytes()).decode()
    assert key == KEY
    engine = make_engine(f"sqlite:///{project / 'microinvest.db'}", encryption_key=key)
    with make_session_factory(engine)() as session:
        assert session.scalar(select(User).where(User.email == DEMO_EMAIL)) is not None
    engine.dispose()
    assert (project / "secrets" / ".env").read_text(encoding="utf-8").startswith("MICROINVEST_AUTH")


def test_wrong_passphrase_rejected(project, tmp_path):
    backup_file = tmp_path / "backup.mib"
    export(backup_file, PASSPHRASE, root=project)
    with pytest.raises(ValueError, match="wrong passphrase"):
        restore(backup_file, "not-the-passphrase", root=project, force=True)


def test_backup_file_is_opaque(project, tmp_path):
    backup_file = tmp_path / "backup.mib"
    export(backup_file, PASSPHRASE, root=project)
    raw = backup_file.read_bytes()
    assert b"MICROINVEST_AUTH" not in raw  # env contents not readable
    assert KEY.encode() not in raw  # key not readable
    assert b"fake pem" not in raw


def test_restore_refuses_overwrite_without_force(project, tmp_path):
    backup_file = tmp_path / "backup.mib"
    export(backup_file, PASSPHRASE, root=project)
    with pytest.raises(FileExistsError):
        restore(backup_file, PASSPHRASE, root=project)
