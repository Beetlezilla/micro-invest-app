"""Windows DPAPI key wrapping (no admin rights or extra packages needed).

The database encryption key is generated once, then stored on disk only as a
DPAPI-protected blob bound to the operator's Windows account: it can only be
unwrapped by code running as that logged-in user on this machine. This keeps
the at-rest key out of plaintext without requiring BitLocker.
"""

import ctypes
import ctypes.wintypes as wintypes
import secrets
from pathlib import Path


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _to_blob(data: bytes) -> _DATA_BLOB:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def _from_blob(blob: _DATA_BLOB) -> bytes:
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob.pbData)


def protect(data: bytes) -> bytes:
    blob_in = _to_blob(data)
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError("CryptProtectData failed")
    return _from_blob(blob_out)


def unprotect(data: bytes) -> bytes:
    blob_in = _to_blob(data)
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise OSError("CryptUnprotectData failed - wrong user or machine")
    return _from_blob(blob_out)


def load_or_create_key(path: Path) -> str:
    """Return the hex database key, creating and DPAPI-wrapping it on first use."""
    path = Path(path)
    if path.exists():
        return unprotect(path.read_bytes()).decode()
    key = secrets.token_hex(32)  # 256 bits of entropy
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(protect(key.encode()))
    return key
