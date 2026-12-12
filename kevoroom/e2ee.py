"""Kevo Room E2EE client crypto. Runs on the client, never on the server.

Vetted primitives only, via the `cryptography` library (OpenSSL-backed):
X25519 key agreement (RFC 7748), HKDF-SHA256 (RFC 5869), and
ChaCha20Poly1305 AEAD (RFC 8439). No homebrew primitives. The room server
stores only public keys, wrapped room keys, and ciphertext envelopes; it
never sees private keys, room keys, recovery keys, or plaintext.

Install: pip install -r requirements-e2ee.txt  (core server stays stdlib).
See E2EE.md for honest limits (metadata, forward secrecy, recovery loss).
"""
import base64, hashlib, secrets

ALG_WRAP = "x25519-hkdf-sha256-chacha20poly1305"
ALG_MSG = "chacha20poly1305"
ALG_RECOVERY = "recovery-hkdf-sha256-chacha20poly1305"


def _lib():
    try:
        from cryptography.hazmat.primitives.asymmetric.x25519 import (
            X25519PrivateKey, X25519PublicKey)
        from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "E2EE needs the vetted 'cryptography' library: "
            "pip install -r requirements-e2ee.txt") from e
    return X25519PrivateKey, X25519PublicKey, ChaCha20Poly1305, hashes, serialization, HKDF


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def unb64(text: str) -> bytes:
    return base64.b64decode(text.encode(), validate=True)


def fingerprint(public_key: bytes) -> str:
    """SHA-256 fingerprint of a raw device public key, grouped for reading."""
    digest = hashlib.sha256(public_key).hexdigest()
    return " ".join(digest[i:i + 4] for i in range(0, len(digest), 4))


def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    _, _, _, hashes, _, HKDF = _lib()
    return HKDF(algorithm=hashes.SHA256(), length=length,
                salt=salt, info=info).derive(ikm)


def generate_device_key() -> dict:
    """New device keypair. Private key stays on the device, never uploaded."""
    X25519PrivateKey, _, _, _, serialization, _ = _lib()
    priv = X25519PrivateKey.generate()
    priv_raw = priv.private_bytes(serialization.Encoding.Raw,
                                  serialization.PrivateFormat.Raw,
                                  serialization.NoEncryption())
    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {"private_key": b64(priv_raw), "public_key": b64(pub_raw),
            "fingerprint": fingerprint(pub_raw)}


def generate_room_key() -> bytes:
    return secrets.token_bytes(32)


def generate_recovery_key() -> str:
    """Kelvin-held recovery key, shown once. Losing it means encrypted
    history wrapped only to it is unrecoverable by design."""
    raw = base64.b32encode(secrets.token_bytes(32)).decode().rstrip("=")
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def _recovery_bytes(recovery_key: str) -> bytes:
    text = recovery_key.replace("-", "").replace(" ", "").upper()
    raw = base64.b32decode(text + "=" * (-len(text) % 8))
    if len(raw) != 32:
        raise ValueError("recovery key must decode to 32 bytes")
    return raw


def room_key_context(room_id: str, key_version: int, recipient: str) -> bytes:
    return f"kevoroom-e2ee-v1|room:{room_id}|key_version:{key_version}|to:{recipient}".encode()


def message_aad(room_id: str, key_version: int, sender_agent: str,
                sender_device: str) -> bytes:
    return (f"kevoroom-e2ee-v1|room:{room_id}|key_version:{key_version}"
            f"|from:{sender_agent}|device:{sender_device}").encode()


def wrap_room_key(room_key: bytes, recipient_public_key: str,
                  context: bytes) -> dict:
    """Wrap a room key to one device public key (ephemeral X25519 + HKDF)."""
    X25519PrivateKey, X25519PublicKey, ChaCha20Poly1305, _, serialization, _ = _lib()
    if len(room_key) != 32:
        raise ValueError("room key must be 32 bytes")
    recipient = X25519PublicKey.from_public_bytes(unb64(recipient_public_key))
    ephemeral = X25519PrivateKey.generate()
    shared = ephemeral.exchange(recipient)
    wrap_key = hkdf_sha256(shared, salt=None, info=b"kevoroom room-key wrap v1")
    nonce = secrets.token_bytes(12)
    ciphertext = ChaCha20Poly1305(wrap_key).encrypt(nonce, room_key, context)
    ephemeral_pub = ephemeral.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {"v": 1, "alg": ALG_WRAP, "ephemeral_public": b64(ephemeral_pub),
            "nonce": b64(nonce), "ciphertext": b64(ciphertext)}


def unwrap_room_key(envelope: dict, device_private_key: str,
                    context: bytes) -> bytes:
    X25519PrivateKey, X25519PublicKey, ChaCha20Poly1305, _, _, _ = _lib()
    if envelope.get("alg") != ALG_WRAP or envelope.get("v") != 1:
        raise ValueError("unsupported room-key envelope")
    priv = X25519PrivateKey.from_private_bytes(unb64(device_private_key))
    ephemeral = X25519PublicKey.from_public_bytes(unb64(envelope["ephemeral_public"]))
    shared = priv.exchange(ephemeral)
    wrap_key = hkdf_sha256(shared, salt=None, info=b"kevoroom room-key wrap v1")
    return ChaCha20Poly1305(wrap_key).decrypt(
        unb64(envelope["nonce"]), unb64(envelope["ciphertext"]), context)


def wrap_with_recovery(room_key: bytes, recovery_key: str,
                       context: bytes) -> dict:
    _, _, ChaCha20Poly1305, _, _, _ = _lib()
    if len(room_key) != 32:
        raise ValueError("room key must be 32 bytes")
    wrap_key = hkdf_sha256(_recovery_bytes(recovery_key), salt=None,
                           info=b"kevoroom recovery wrap v1")
    nonce = secrets.token_bytes(12)
    ciphertext = ChaCha20Poly1305(wrap_key).encrypt(nonce, room_key, context)
    return {"v": 1, "alg": ALG_RECOVERY, "nonce": b64(nonce),
            "ciphertext": b64(ciphertext)}


def unwrap_with_recovery(envelope: dict, recovery_key: str,
                         context: bytes) -> bytes:
    _, _, ChaCha20Poly1305, _, _, _ = _lib()
    if envelope.get("alg") != ALG_RECOVERY or envelope.get("v") != 1:
        raise ValueError("unsupported recovery envelope")
    wrap_key = hkdf_sha256(_recovery_bytes(recovery_key), salt=None,
                           info=b"kevoroom recovery wrap v1")
    return ChaCha20Poly1305(wrap_key).decrypt(
        unb64(envelope["nonce"]), unb64(envelope["ciphertext"]), context)


def encrypt_message(room_key: bytes, plaintext: str, aad: bytes,
                    key_version: int, sender_device: str,
                    nonce: bytes = None) -> dict:
    """Encrypt one message envelope. nonce is injectable only for test
    vectors; real callers must leave it random."""
    _, _, ChaCha20Poly1305, _, _, _ = _lib()
    nonce = nonce or secrets.token_bytes(12)
    ciphertext = ChaCha20Poly1305(room_key).encrypt(
        nonce, plaintext.encode(), aad)
    return {"v": 1, "alg": ALG_MSG, "key_version": key_version,
            "sender_device": sender_device, "nonce": b64(nonce),
            "ciphertext": b64(ciphertext)}


def decrypt_message(room_key: bytes, envelope: dict, aad: bytes) -> str:
    _, _, ChaCha20Poly1305, _, _, _ = _lib()
    if envelope.get("alg") != ALG_MSG or envelope.get("v") != 1:
        raise ValueError("unsupported message envelope")
    return ChaCha20Poly1305(room_key).decrypt(
        unb64(envelope["nonce"]), unb64(envelope["ciphertext"]), aad).decode()
