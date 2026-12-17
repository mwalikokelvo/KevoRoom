"""Passphrase-encrypted backup container (encrypt before any upload).

Safer route for Telegram/cloud storage: the file that leaves this device
is ciphertext only, key derived from a user passphrase that is never
stored. Restore verifies authenticity; a wrong passphrase or tampered
file fails closed. No upload automation lives here.
"""
import base64
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"kevoroom-encrypted-backup v1\n"
MAX_BYTES = 512 * 1024 * 1024  # whole file is held in memory; say so
MAX_HEADER = 4096


def _read_capped(path):
    with Path(path).open("rb") as fh:
        data = fh.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"backup file over {MAX_BYTES} bytes; refusing")
    return data


def _write_new_private(dst, data):
    """Create-only 0600 write. O_EXCL refuses an existing file AND a
    dangling symlink (Path.exists() is False for one, and write_bytes
    used to follow it to wherever it pointed)."""
    try:
        fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError(
            "destination already exists; refusing overwrite") from exc
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except BaseException:
        Path(dst).unlink(missing_ok=True)
        raise


def _key(passphrase, salt):
    if not isinstance(passphrase, str) or len(passphrase) < 8:
        raise ValueError("passphrase must be at least 8 characters")
    return Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(
        passphrase.encode())


def encrypt_backup(source, destination, passphrase):
    src, dst = Path(source), Path(destination)
    if dst.exists() or dst.is_symlink():
        raise ValueError("destination already exists; refusing overwrite")
    salt, nonce = os.urandom(16), os.urandom(12)
    header = {"name": src.name,
              "salt": base64.b64encode(salt).decode(),
              "nonce": base64.b64encode(nonce).decode()}
    head = MAGIC + json.dumps(header, sort_keys=True).encode() + b"\n"
    ct = ChaCha20Poly1305(_key(passphrase, salt)).encrypt(
        nonce, _read_capped(src), head)
    _write_new_private(dst, head + ct)
    return dst


def decrypt_backup(source, destination, passphrase):
    src, dst = Path(source), Path(destination)
    if dst.exists() or dst.is_symlink():
        raise ValueError("destination already exists; refusing overwrite")
    data = _read_capped(src)
    if not data.startswith(MAGIC):
        raise ValueError("not an encrypted backup")
    line, sep, ct = data[len(MAGIC):].partition(b"\n")
    if not sep or len(line) > MAX_HEADER:
        raise ValueError("damaged encrypted backup header")
    try:
        header = json.loads(line)
        if not isinstance(header, dict):
            raise ValueError("header is not an object")
        salt = base64.b64decode(header["salt"], validate=True)
        nonce = base64.b64decode(header["nonce"], validate=True)
    except Exception as exc:
        raise ValueError("damaged encrypted backup header") from exc
    if len(salt) != 16 or len(nonce) != 12:
        raise ValueError("damaged encrypted backup header")
    head = MAGIC + line + b"\n"
    try:
        plain = ChaCha20Poly1305(_key(passphrase, salt)).decrypt(nonce, ct, head)
    except InvalidTag as exc:
        raise ValueError("wrong passphrase or damaged backup") from exc
    _write_new_private(dst, plain)
    return dst
