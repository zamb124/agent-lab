"""Private execution material for one immutable application route. Never part of discovery."""

import base64
import json
from secrets import compare_digest, token_bytes
from typing import TYPE_CHECKING, Self

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from linnex_native import router_publication_aad, router_readiness_aad
from pydantic import SecretStr

from core.types import JsonObject

if TYPE_CHECKING:
    from core.ai.router_routes import RouterDeployment


class RoutePublisher:
    def __init__(self, secret: SecretStr, *, offer_key: SecretStr | None = None) -> None:
        encoded = secret.get_secret_value()
        raw = base64.b64decode(encoded, altchars=b"-_", validate=True)
        if len(raw) != 32 or base64.urlsafe_b64encode(raw).decode("ascii") != encoded:
            raise ValueError("Invalid Router publication key")
        if offer_key is not None:
            offer = offer_key.get_secret_value().encode()
            if compare_digest(offer, raw) or compare_digest(offer, encoded.encode()):
                raise ValueError("Router publication and offer keys must be distinct")
        self._cipher: AESGCM = AESGCM(raw)

    @classmethod
    def configured(
        cls, deployment: RouterDeployment | None, *, release: str | None,
        secret: SecretStr | None, identity_public_key: str | None,
    ) -> Self | None:
        """Check the complete publishing mode before any background job can issue a route."""
        if secret is not None and not release:
            raise ValueError("Router publication requires a pinned release")
        if deployment is not None and deployment.service_token is None:
            if secret is None or identity_public_key is not None:
                raise ValueError("Publisher-only mode requires publication without a control identity")
        elif release and (deployment is None or not identity_public_key):
            raise ValueError("Router catalog publication requires deployment and Identity")
        if secret is None or deployment is None:
            return None
        return cls(secret, offer_key=deployment.offer_secret())

    def seal(
        self, *, company: str, project: str, principal: str, release: str, model: str, method: str,
        target: str, revision: str, material: JsonObject,
    ) -> str:
        context = router_publication_aad(
            company=company, project=project, principal=principal, release=release,
            model=model, method=method, target=target, revision=revision,
        )
        return self._seal(context, material)

    def readiness_proof(self, release: str) -> str:
        return self._seal(router_readiness_aad(release), {"ready": True})

    def _seal(self, context: bytes, material: JsonObject) -> str:
        nonce = token_bytes(12)
        body = json.dumps(material, allow_nan=False, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(nonce + self._cipher.encrypt(nonce, body, context)).decode("ascii")
