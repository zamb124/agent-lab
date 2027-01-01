"""Private execution material for one immutable application route. Never part of discovery."""

import base64
import json
from secrets import token_bytes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

from core.types import JsonObject


class RoutePublisher:
    def __init__(self, secret: SecretStr) -> None:
        raw = base64.b64decode(secret.get_secret_value(), altchars=b"-_", validate=True)
        if len(raw) != 32 or base64.urlsafe_b64encode(raw).decode("ascii") != secret.get_secret_value():
            raise ValueError("Invalid Router publication key")
        self._cipher: AESGCM = AESGCM(raw)

    def seal(
        self, *, company: str, project: str, principal: str, release: str, model: str, method: str,
        target: str, revision: str, material: JsonObject,
    ) -> str:
        # The same UTF-8 tuple is reconstructed from live authority and the selected binding in Rust.
        return self._seal([
            "router-publication-v1", company, project, principal, release, model, method, target, revision,
        ], material)

    def readiness_proof(self, release: str) -> str:
        return self._seal(["router-readiness-v1", release], {"ready": True})

    def _seal(self, scope: list[str], material: JsonObject) -> str:
        context = json.dumps(scope, ensure_ascii=False, separators=(",", ":")).encode()
        nonce = token_bytes(12)
        body = json.dumps(material, allow_nan=False, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(nonce + self._cipher.encrypt(nonce, body, context)).decode("ascii")
