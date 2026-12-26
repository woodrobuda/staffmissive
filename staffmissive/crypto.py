"""Field-level encryption for sensitive free text (message bodies, subjects, survey answers).

Keys: STAFFMISSIVE_ENCRYPTION_KEYS is a comma-separated list of Fernet keys, newest first.
Encryption always uses the first key; decryption tries every key (MultiFernet), so rotation is:
  1. prepend a new key, deploy;  2. run `python -m staffmissive.rotate` to re-encrypt;
  3. remove the old key, deploy.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

log = logging.getLogger(__name__)


class FieldCipher:
    def __init__(self, keys: list[str], fingerprint_key: str) -> None:
        if not keys:
            raise ValueError("At least one encryption key is required")
        self._fernet = MultiFernet([Fernet(k.encode()) for k in keys])
        if not fingerprint_key:
            raise ValueError("Fingerprint key is required")
        self._fp_key = fingerprint_key.encode()

    @classmethod
    def ephemeral(cls) -> FieldCipher:
        log.warning("Using an EPHEMERAL encryption key; data will be unreadable after restart (dev only)")
        return cls([Fernet.generate_key().decode()], Fernet.generate_key().decode())

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode("utf-8"))

    def decrypt(self, token: bytes) -> str:
        try:
            return self._fernet.decrypt(token).decode("utf-8")
        except InvalidToken as exc:  # wrong/removed key or tampering
            raise ValueError("Unable to decrypt field") from exc

    def rotate(self, token: bytes) -> bytes:
        return self._fernet.rotate(token)

    def fingerprint(self, canonical: str) -> str:
        """Keyed HMAC so low-entropy values (e.g. survey answers) cannot be brute-forced from the hash."""
        return hmac.new(self._fp_key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()
