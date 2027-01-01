"""Company variables use the dedicated Secrets key, independent of login credentials."""

from core.config import get_settings
from core.secrets.codec import SecretCodec

_variables = SecretCodec(lambda: get_settings().secrets.encryption_key)
encrypt_secret = _variables.encrypt
decrypt_secret = _variables.decrypt

__all__ = ["decrypt_secret", "encrypt_secret"]
