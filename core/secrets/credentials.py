"""Brand-scoped credentials for mail, service accounts and existing company providers."""

from core.platform_brand.resolver import require_brand_resolver
from core.secrets.codec import SecretCodec


def _brand_key() -> str | None:
    auth = require_brand_resolver().auth
    for raw in (auth.jwt_secret_key, auth.secret_key):
        if raw and raw.strip():
            return raw
    return None


_credentials = SecretCodec(_brand_key)
encrypt_secret = _credentials.encrypt
decrypt_secret = _credentials.decrypt
mask_encrypted_secret = _credentials.mask

__all__ = ["decrypt_secret", "encrypt_secret", "mask_encrypted_secret"]
