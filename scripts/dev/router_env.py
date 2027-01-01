"""One environment boundary for development and test processes."""

import os
from uuid import uuid4

_ROUTER = {
    "ROUTER_PUBLICATION_KEY", "ROUTER_PUBLICATION_PREVIOUS_KEY",
    "ROUTER_IDENTITY_DSN", "ROUTER_IDENTITY_PRIVATE_KEY", "ROUTER_CATALOG_REVISION",
    "OPENFGA__API_URL", "OPENFGA__STORE_ID", "OPENFGA__AUTHORIZATION_MODEL_ID", "OPENFGA__API_TOKEN",
    "ROUTER_RECEIPT_DSN", "ROUTER_RECEIPT_PRIVATE_KEY", "ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY", "ROUTER_RECEIPT_PREVIOUS_PRIVATE_KEY",
    "ROUTER_LISTEN", "ROUTER_CONTROL_URL", "ROUTER_CONTROL_TOKEN", "ROUTER_INFERENCE_TOKEN",
    "ROUTER_INFERENCE_URL", "ROUTER_INTENT_PUBLIC_KEY", "ROUTER_WARMUP_PUBLIC_KEY",
    "ROUTER_PERMIT_PRIVATE_KEY", "ROUTER_PERMIT_PUBLIC_KEY", "RUST_LOG", "RUST_BACKTRACE",
}
_REPLICA = {"ROUTER_INFERENCE_TOKEN", "ROUTER_PERMIT_PUBLIC_KEY", "ROUTER_WARMUP_PRIVATE_KEY"}


def scope(service: str, env: dict[str, str]) -> dict[str, str]:
    """Filter the final child environment, including nested settings and launcher overrides."""
    if service == "router":
        return {key: value for key, value in env.items() if key in _ROUTER}
    for key in list(env):
        name = key.upper()
        if name.startswith("ROUTER_"):
            if service == "frontend" and (
                name in {"ROUTER_CONTROL", "ROUTER_IDENTITY_PUBLIC_KEY", "ROUTER_CATALOG_REVISION", "ROUTER_PUBLICATION_KEY"}
                or name.startswith("ROUTER_CONTROL__")
            ):
                continue
            if service == "inference" and name in _REPLICA:
                continue
            del env[key]
        elif service == "inference" and (
            name in {"AUTH", "SANDBOX_EXEC", "AUTH_JWT_SECRET", "EXECUTION_TOKEN_PRIVATE_KEY", "LLM"}
            or name.startswith(("SANDBOX_EXEC__", "AUTH__", "LLM__"))
        ):
            del env[key]
    return env


def prepare_identities() -> None:
    """One local launch shares a key generation. Each child receives only its own role."""
    from core.config import get_settings
    from core.secrets.signing import (
        derive_execution_token_keypair_from_secret,
        generate_keypair,
        keypair,
        private_key,
    )

    settings = get_settings()
    configured = settings.sandbox_exec.execution_token_private_key
    fallback = settings.auth.jwt_secret_key or settings.auth.secret_key
    if configured:
        _, public = keypair(private_key(configured))
    elif fallback and settings.server.env != "production":
        _, public = derive_execution_token_keypair_from_secret(fallback)
    else:
        secret, public = generate_keypair()
        os.environ["SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY"] = secret
        os.environ["SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY"] = public
    os.environ["ROUTER_INTENT_PUBLIC_KEY"] = public
    roles = ["PERMIT", "WARMUP"]
    if os.environ.get("ROUTER_IDENTITY_DSN"):
        roles.append("IDENTITY")
        _ = os.environ.setdefault("ROUTER_CATALOG_REVISION", uuid4().hex)
    for role in roles:
        name = f"ROUTER_{role}_PRIVATE_KEY"
        supplied = os.environ.get(name)
        secret, public = keypair(private_key(supplied)) if supplied else generate_keypair()
        os.environ[name] = secret
        os.environ[f"ROUTER_{role}_PUBLIC_KEY"] = public
