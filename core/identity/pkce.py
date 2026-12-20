"""PKCE S256 для браузерного входа Desktop и публичных клиентов."""

import base64
import hashlib
import secrets


def pkce_challenge_s256(code_verifier: str) -> str:
    """base64url без паддинга от sha256 верификатора — канон RFC 7636."""
    if not code_verifier:
        raise ValueError("code_verifier must be non-empty")
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce_s256(*, code_verifier: str, code_challenge: str) -> bool:
    if not code_challenge:
        raise ValueError("code_challenge must be non-empty")
    return secrets.compare_digest(pkce_challenge_s256(code_verifier), code_challenge)
