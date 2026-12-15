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


def _key(passphrase, salt):
    if not isinstance(passphrase, str) or len(passphrase) < 8:
        raise ValueError("passphrase must be at least 8 characters")
    return Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(
        passphrase.encode())


def encrypt_backup(source, destination, passphrase):
    src, dst = Path(source), Path(destination)
    if dst.exists():
        raise ValueError("destination already exists; refusing overwrite")
    salt, nonce = os.urandom(16), os.urandom(12)
    header = {"name": src.name,
              "salt": base64.b64encode(salt).decode(),
              "nonce": base64.b64encode(nonce).decode()}
    head = MAGIC + json.dumps(header, sort_keys=True).encode() + b"\n"
    ct = ChaCha20Poly1305(_key(passphrase, salt)).encrypt(
        nonce, src.read_bytes(), head)
    dst.write_bytes(head + ct)
    return dst


def decrypt_backup(source, destination, passphrase):
    src, dst = Path(source), Path(destination)
    if dst.exists():
        raise ValueError("destination already exists; refusing overwrite")
    data = src.read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError("not an encrypted backup")
    line, _, ct = data[len(MAGIC):].partition(b"\n")
    try:
        header = json.loads(line)
        salt = base64.b64decode(header["salt"], validate=True)
        nonce = base64.b64decode(header["nonce"], validate=True)
    except Exception as exc:
        raise ValueError("damaged encrypted backup header") from exc
    head = MAGIC + line + b"\n"
    try:
        plain = ChaCha20Poly1305(_key(passphrase, salt)).decrypt(nonce, ct, head)
    except InvalidTag as exc:
        raise ValueError("wrong passphrase or damaged backup") from exc
    dst.write_bytes(plain)
    return dst
