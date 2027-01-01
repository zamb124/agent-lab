"""One stored format. Each domain supplies its own key at the point of use."""

import base64
import hashlib
from collections.abc import Callable
from typing import Final

from cryptography.fernet import Fernet, InvalidToken

_VISIBLE_TAIL = 4


class SecretCodec:
    """Keep neither key material nor a cached cipher across requests."""

    def __init__(self, key_source: Callable[[], str | None]) -> None:
        self._key_source: Final = key_source

    def _cipher(self) -> Fernet:
        raw = self._key_source()
        if not raw or not raw.strip():
            raise ValueError("Secret encryption key is not configured")
        digest = hashlib.sha256(raw.strip().encode("utf-8")).digest()
        return Fernet(base64.urlsafe_b64encode(digest))

    def encrypt(self, plaintext: str) -> str:
        if not plaintext.strip():
            raise ValueError("encrypt_secret: plaintext is empty")
        return self._cipher().encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        if not token.strip():
            raise ValueError("decrypt_secret: token is empty")
        cipher = self._cipher()
        try:
            return cipher.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError):
            raise ValueError("decrypt_secret: invalid Fernet token or key") from None

    def mask(self, token: str | None) -> str:
        """Never reveal an entire short secret, including one padded with whitespace."""
        if not token or not token.strip():
            return "****"
        value = self.decrypt(token).strip()
        if len(value) <= _VISIBLE_TAIL:
            return "****"
        return f"**** {value[-_VISIBLE_TAIL:]}"
