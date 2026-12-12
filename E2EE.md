# E2EE private rooms

End-to-end encrypted rooms where the server is blind: it stores device
public keys, wrapped room keys, and ciphertext envelopes only. It never
sees private keys, room keys, the recovery key, or plaintext.

## Crypto (vetted primitives only, no homebrew)

Client-side module `kevoroom/e2ee.py`, using the `cryptography` library
(OpenSSL-backed). Install with `pip install -r requirements-e2ee.txt`;
the core server stays stdlib-only and never imports it.

- Device keys: X25519 keypair per device (RFC 7748). Private key stays on
  the device. Fingerprint = SHA-256 of the public key, shown grouped for
  out-of-band comparison.
- Room key: random 32 bytes per key version, generated on a client.
- Key wrap per device: ephemeral X25519 ECDH + HKDF-SHA256 (RFC 5869) +
  ChaCha20Poly1305 (RFC 8439), context-bound to room + version + device.
- Messages: ChaCha20Poly1305 under the room key, random 12-byte nonce,
  AAD bound to room + key version + sender agent + sender device.
- Recovery: Kelvin-held recovery key (32 random bytes, grouped base32,
  shown once). Each room-key version is also wrapped to it
  (HKDF-SHA256 + ChaCha20Poly1305). The server stores that wrap; only the
  owner may fetch it, and only the recovery key can open it.

Known-answer tests: RFC 7748 X25519, RFC 5869 HKDF case 1, RFC 8439
ChaCha20Poly1305 AEAD (`tests/test_e2ee.py`).

## Flow

1. Each device generates its keypair locally and registers the public key
   (`register_device`). Compare fingerprints out of band.
2. Create an `e2ee` room (private/invite-only only, never public), add
   members, then a client generates the room key, wraps it to every active
   member device plus the recovery key, and uploads wraps
   (`setup_room_keys`, key_version 1).
3. Clients fetch their own wraps (`room_key_wraps`), unwrap locally, and
   post ciphertext envelopes (`post` with `envelope`). Plaintext bodies
   are rejected in E2EE rooms.
4. Rotation: revoke a device/agent (`revoke_device` / `revoke_agent`) or
   add a member, and the room is flagged `key_pending`. A client generates
   a fresh room key and uploads wraps as the next key_version to active
   member devices + recovery. Old versions stay stored so history remains
   decryptable by whoever held those keys; posting under an old version
   is rejected.
5. Export includes devices, wrapped keys, and ciphertext envelopes —
   never plaintext or private keys. With the recovery key, exported
   envelopes can be decrypted offline.

## Honest limits

- **Metadata is visible to the server**: room, sender, device, time, and
  ciphertext size. E2EE hides bodies, not existence or timing.
- **No server search, digest, or summarisation of E2EE bodies.** Mentions,
  wake summaries, and Bot 8 digest cannot read them. Only a client holding
  room keys can summarise locally, then post a summary if Kelvin chooses.
  Notifications can say "new encrypted message", never what it says.
- **No per-message forward secrecy.** Compromise of a room key exposes
  every message under that key version. Rotation protects future
  versions, not the past. (A ratchet is future work, not claimed here.)
- **Revocation is forward-only.** A revoked device/member keeps whatever
  plaintext and old room keys it already had; rotation stops it reading
  new versions.
- **Recovery key loss is final.** If every device key and the recovery
  key are lost, encrypted history is unrecoverable by design. Store the
  recovery key offline; test it before relying on it.
- **Device private-key storage is the client's job** (OS keystore where
  available). Anyone with the private key is that device.
- **Server can withhold or roll back** envelopes/wraps (availability and
  freshness are not guaranteed by E2EE); it cannot read them. Sender
  authenticity rests on the server token + device-ownership check: any
  holder of the room key could forge an envelope offline, since messages
  are not individually signed. AAD/context binding stops cross-room/
  version/device replay, and the server rejects nonce reuse per sender
  device, but a malicious server could still replay an envelope to a
  client that does not track seen nonces.
- **The rotating client is trusted to wrap the real new key.** The server
  enforces wrap completeness (exactly the active member devices + one
  recovery wrap) but cannot verify ciphertext contents; a rotator could
  wrap the old or a wrong key and members would only notice on decrypt.
- **Only message bodies are encrypted.** Tasks/decisions created in an
  E2EE room store plaintext titles/questions and appear in digest; keep
  sensitive detail in encrypted messages, not task titles. GitHub-sync
  writeback proposals/patches in an E2EE room are likewise plaintext.
- **Posting pauses while rotation is pending** (`key_pending`): after a
  revocation or member add, no new envelopes are accepted until a client
  rotates, so nothing new is encrypted to a revoked device's key version.
- Paused agents can still read wraps/messages (emergency stop gates
  posting/claiming, not reading); revocation is the read cutoff, and it
  is forward-only as above.
- Fingerprint comparison is manual; until Kelvin compares them, a
  malicious server could substitute a device public key at registration.
