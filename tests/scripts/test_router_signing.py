"""Release inputs are checked with synthetic identities, without a cluster or real credentials."""

import pytest

from core.secrets.signing import generate_keypair, keypair, private_key
from deploy.scripts.router_signing import prepare


def test_repeated_release_preserves_generations_and_explicit_rotation_changes_one() -> None:
    initial = prepare({"authJwtSecret": "test-only"}, {})
    existing = {k: v for k, v in initial.items() if isinstance(v, str)}
    second = prepare(existing, {})
    for role in ("routerPermit", "routerWarmup", "executionToken"):
        seed = existing[role + "PrivateKey"]
        assert keypair(private_key(seed))[1] == existing[role + "PublicKey"]
        assert second[role + "PrivateKey"] == seed
    override, public = generate_keypair()
    changed = prepare(existing, {"ROUTER_PERMIT_PRIVATE_KEY": override})
    assert changed["routerPermitPublicKey"] == public
    assert changed["routerWarmupPublicKey"] == second["routerWarmupPublicKey"]
    assert changed["executionTokenPublicKey"] == second["executionTokenPublicKey"]
    for field in ("executionTokenPrivateKey", "routerPermitPrivateKey"):
        with pytest.raises(ValueError, match="distinct"):
            _ = prepare(existing, {"ROUTER_WARMUP_PRIVATE_KEY": existing[field]})
    for field in ("routerWarmupPrivateKey", "routerPermitPublicKey"):
        with pytest.raises(ValueError, match="Incomplete"):
            _ = prepare({k: v for k, v in existing.items() if k != field}, {})
        with pytest.raises(ValueError):
            _ = prepare({**existing, field: "invalid"}, {})
    with pytest.raises(ValueError, match="Mismatched"):
        _ = prepare({**existing, "routerPermitPublicKey": public}, {})


def test_helm_secrets_pipeline_derives_separate_public_keys() -> None:
    from deploy.scripts.platform_secrets import BINDINGS, merge

    values = merge(None, {"AUTH_JWT_SECRET": "test-only", "POSTGRES_PASSWORD": 'test-only"\nline'})
    public: set[str] = set()
    for role in ("executionToken", "routerPermit", "routerWarmup"):
        seed = values[role + "PrivateKey"]
        public.add(values[role + "PublicKey"])
        assert keypair(private_key(seed))[1] == values[role + "PublicKey"]
    assert len(public) == 3
    live = {BINDINGS[k]["key"]: v for k, v in values.items()}
    assert merge(live, {}) == values
    for field in ("router-warmup-private-key", "router-permit-public-key"):
        with pytest.raises(SystemExit):
            _ = merge({k: v for k, v in live.items() if k != field}, {})
