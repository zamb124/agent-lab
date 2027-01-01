"""Ed25519 key encoding for deployment and service bootstrap. No settings imports."""

import base64
import hmac

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

_EXECUTION_CONTEXT = b"platform.capability.execution_token.ed25519.v1"


def encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode(encoded: str) -> bytes:
    raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    if len(raw) != 32 or encode(raw) != encoded.rstrip("="):
        raise ValueError("Ed25519 key must encode 32 raw bytes")
    return raw


def private_key(encoded: str) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(_decode(encoded.strip()))


def public_key(encoded: str) -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(_decode(encoded.strip()))


def keypair(key: Ed25519PrivateKey) -> tuple[str, str]:
    return encode(key.private_bytes_raw()), encode(key.public_key().public_bytes_raw())


def generate_keypair() -> tuple[str, str]:
    return keypair(Ed25519PrivateKey.generate())


def derive_execution_key(secret: str) -> Ed25519PrivateKey:
    normalized = secret.strip()
    if not normalized:
        raise ValueError("secret must be non-empty to derive execution token keypair")
    seed = hmac.digest(normalized.encode(), _EXECUTION_CONTEXT, "sha256")
    return Ed25519PrivateKey.from_private_bytes(seed)


def derive_execution_token_keypair_from_secret(secret: str) -> tuple[str, str]:
    return keypair(derive_execution_key(secret))
