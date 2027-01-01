"""Prepare Ed25519 keys on stdin/stdout only. Never put signing keys in process arguments."""

import json
import os
import sys

from pydantic import TypeAdapter

from core.secrets.signing import (
    derive_execution_token_keypair_from_secret,
    generate_keypair,
    keypair,
    private_key,
)


def prepare(values: dict[str, str], environ: dict[str, str]) -> dict[str, str | bool]:
    """Preserve each installed generation. Bootstrap pairs are only used on an empty cluster."""
    result: dict[str, str | bool] = dict(values)
    supplied = environ.get("EXECUTION_TOKEN_PRIVATE_KEY") or values.get("executionTokenPrivateKey")
    if supplied:
        platform = keypair(private_key(supplied))
    else:
        platform = derive_execution_token_keypair_from_secret(values["authJwtSecret"])
    if not environ.get("EXECUTION_TOKEN_PRIVATE_KEY") and values.get("executionTokenPublicKey") not in (None, "", platform[1]):
        raise ValueError("Mismatched execution keys")
    result["executionTokenPrivateKey"], result["executionTokenPublicKey"] = platform
    used = {platform[1]}
    for role in ("Permit", "Warmup"):
        name = f"router{role}"
        override = environ.get(f"ROUTER_{role.upper()}_PRIVATE_KEY")
        seed = override or values.get(name + "PrivateKey")
        public = values.get(name + "PublicKey")
        if not override and bool(seed) != bool(public):
            raise ValueError(f"Incomplete Router {role} keys")
        pair = keypair(private_key(seed)) if seed else generate_keypair()
        if not override and public and public != pair[1]:
            raise ValueError(f"Mismatched Router {role} keys")
        if pair[1] in used:
            raise ValueError("Router signing identities must be distinct")
        used.add(pair[1])
        result[name + "PrivateKey"], result[name + "PublicKey"] = pair
        result[name + "Bootstrap"] = not seed
    return result


if __name__ == "__main__":
    # Validate just the signing inputs. Other Helm fields include booleans and lists.
    payload = TypeAdapter(dict[str, object]).validate_json(sys.stdin.buffer.read())
    names = {
        "authJwtSecret", "executionTokenPrivateKey", "executionTokenPublicKey",
        "routerPermitPrivateKey", "routerPermitPublicKey", "routerWarmupPrivateKey", "routerWarmupPublicKey",
    }
    settings = TypeAdapter(dict[str, str]).validate_python({k: v for k, v in payload.items() if k in names}, strict=True)
    payload.update(prepare(settings, dict(os.environ)))
    json.dump(payload, sys.stdout)
