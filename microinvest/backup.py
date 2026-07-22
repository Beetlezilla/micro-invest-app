"""Portable encrypted backup / restore — survives moving to a new PC.

The database key is DPAPI-wrapped, bound to this Windows account on this
machine, so a raw file copy is unrecoverable elsewhere. Export re-wraps
everything under a passphrase you choose:

    python -m microinvest.backup export  microinvest-backup.mib
    python -m microinvest.backup restore microinvest-backup.mib

The backup bundles the SQLCipher-encrypted database, the secrets folder
(.env, provider keys), and the raw database key — all inside a single
passphrase-encrypted archive (PBKDF2-SHA256 600k iterations -> Fernet).
Restore writes everything back and re-binds the database key to the NEW
machine's DPAPI. Nothing in the backup is readable without the passphrase.
"""

import argparse
import base64
import getpass
import io
import sys
import zipfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"MIB1"
PBKDF2_ITERATIONS = 600_000
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _fernet(passphrase: str, salt: bytes) -> Fernet:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(), length=32, salt=salt, iterations=PBKDF2_ITERATIONS
    )
    return Fernet(base64.urlsafe_b64encode(kdf.derive(passphrase.encode())))


def _snapshot_db(db_path: Path, key: str | None) -> bytes:
    """Consistent point-in-time copy, safe even while the server is running."""
    import sqlcipher3

    if key is None:  # plaintext database
        return db_path.read_bytes()
    src = sqlcipher3.connect(str(db_path))
    src.execute(f"PRAGMA key = '{key}'")
    snap_path = db_path.with_suffix(".backup-snapshot")
    if snap_path.exists():
        snap_path.unlink()
    dst = sqlcipher3.connect(str(snap_path))
    dst.execute(f"PRAGMA key = '{key}'")
    src.backup(dst)
    dst.close()
    src.close()
    data = snap_path.read_bytes()
    snap_path.unlink()
    return data


def export(out_path: Path, passphrase: str, root: Path = PROJECT_ROOT) -> list[str]:
    from .core import dpapi

    db_path = root / "microinvest.db"
    key_file = root / "secrets" / "db.key"
    key = dpapi.unprotect(key_file.read_bytes()).decode() if key_file.exists() else None

    manifest: list[str] = []
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        if db_path.exists():
            archive.writestr("microinvest.db", _snapshot_db(db_path, key))
            manifest.append("microinvest.db")
        if key is not None:
            archive.writestr("db.key.raw", key)  # protected by the passphrase layer
            manifest.append("db.key (re-wrapped)")
        secrets_dir = root / "secrets"
        if secrets_dir.exists():
            for item in sorted(secrets_dir.iterdir()):
                if item.name == "db.key" or not item.is_file():
                    continue  # DPAPI blob is machine-bound and useless elsewhere
                archive.writestr(f"secrets/{item.name}", item.read_bytes())
                manifest.append(f"secrets/{item.name}")

    salt = base64.urlsafe_b64decode(base64.urlsafe_b64encode(__import__("os").urandom(16)))
    token = _fernet(passphrase, salt).encrypt(buffer.getvalue())
    out_path.write_bytes(MAGIC + salt + token)
    return manifest


def restore(in_path: Path, passphrase: str, root: Path = PROJECT_ROOT, force: bool = False) -> list[str]:
    from .core import dpapi

    blob = in_path.read_bytes()
    if blob[:4] != MAGIC:
        raise ValueError("not a Micro Invest backup file")
    salt, token = blob[4:20], blob[20:]
    try:
        payload = _fernet(passphrase, salt).decrypt(token)
    except InvalidToken:
        raise ValueError("wrong passphrase (or corrupted backup)") from None

    db_path = root / "microinvest.db"
    if db_path.exists() and not force:
        raise FileExistsError(
            f"{db_path} already exists - use --force to overwrite it with the backup"
        )

    restored: list[str] = []
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for name in archive.namelist():
            data = archive.read(name)
            if name == "db.key.raw":
                key_file = root / "secrets" / "db.key"
                key_file.parent.mkdir(parents=True, exist_ok=True)
                key_file.write_bytes(dpapi.protect(data))  # bind to THIS machine
                restored.append("secrets/db.key (re-bound to this PC)")
            else:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                restored.append(name)
    return restored


def main():
    parser = argparse.ArgumentParser(description="Micro Invest encrypted backup")
    parser.add_argument("action", choices=["export", "restore"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--passphrase", help="omit to be prompted securely")
    parser.add_argument("--force", action="store_true", help="restore over an existing database")
    args = parser.parse_args()

    passphrase = args.passphrase or getpass.getpass("Backup passphrase: ")
    if len(passphrase) < 8:
        sys.exit("passphrase must be at least 8 characters")

    if args.action == "export":
        if not args.passphrase:
            confirm = getpass.getpass("Confirm passphrase: ")
            if confirm != passphrase:
                sys.exit("passphrases do not match")
        items = export(args.file, passphrase)
        print(f"backup written to {args.file} containing:")
    else:
        items = restore(args.file, passphrase, force=args.force)
        print("restored:")
    for item in items:
        print("  -", item)


if __name__ == "__main__":
    main()
