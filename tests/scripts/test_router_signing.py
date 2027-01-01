"""Release inputs are checked with synthetic identities, without a cluster or real credentials."""

import os
import subprocess
from pathlib import Path

import pytest

from core.secrets.signing import generate_keypair, keypair, private_key
from deploy.scripts.router_signing import prepare

ROOT = Path(__file__).resolve().parents[2]


def test_repeated_release_preserves_generations_and_explicit_rotation_changes_one() -> None:
    initial = prepare({"authJwtSecret": "test-only"}, {})
    existing = {k: v for k, v in initial.items() if isinstance(v, str)}
    second = prepare(existing, {})
    for role in ("routerPermit", "routerWarmup", "executionToken"):
        seed = existing[role + "PrivateKey"]
        assert keypair(private_key(seed))[1] == existing[role + "PublicKey"]
        assert second[role + "PrivateKey"] == seed
    assert initial["routerPermitBootstrap"] and initial["routerWarmupBootstrap"]
    assert not second["routerPermitBootstrap"] and not second["routerWarmupBootstrap"]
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


def test_helm_secrets_pipeline_derives_separate_public_keys(tmp_path: Path) -> None:
    import shutil

    env = {key: os.environ[key] for key in ("PATH", "HOME", "UV_PROJECT_ENVIRONMENT") if key in os.environ}
    jq = shutil.which("jq")
    assert jq
    wrapper = tmp_path / "jq"
    _ = wrapper.write_text(
        '#!/bin/sh\ncase "$*" in *test-only*) exit 12;; esac\nexec "$JQ_REAL" "$@"\n'
    )
    wrapper.chmod(0o700)
    env.update(
        AUTH_JWT_SECRET="test-only", POSTGRES_PASSWORD='test-only"\nline', UV_NO_SYNC="1",
        PATH=f"{tmp_path}:{env['PATH']}", JQ_REAL=jq,
        PROXY_PROXIES='["http://example.test:8090"]', ROUTER_CONTROL_TOKEN="test-only-control",
        LLM__OPENROUTER__API_KEY="test-only-real", LLM_OPENROUTER_API_KEY="test-only-fallback",
        LLM__BOTHUB__API_KEY="", LLM_BOTHUB_API_KEY="test-only-fallback",
    )
    rendered = subprocess.check_output(
        ["bash", "deploy/scripts/helm_platform_secrets_json.sh"], env=env, cwd=ROOT, timeout=30,
    )
    from pydantic import TypeAdapter

    payload = TypeAdapter(dict[str, object]).validate_json(rendered)
    assert payload["create"] is True
    assert payload["postgresPassword"] == env["POSTGRES_PASSWORD"]
    assert payload["routerControlToken"] == env["ROUTER_CONTROL_TOKEN"]
    assert payload["llmOpenrouterApiKey"] == "test-only-real"
    assert payload["llmBothubApiKey"] == "test-only-fallback"
    assert payload["proxyUrl"] == "http://example.test:8090"
    pairs: set[str] = set()
    for role in ("executionToken", "routerPermit", "routerWarmup"):
        secret = payload[role + "PrivateKey"]
        assert isinstance(secret, str)
        encoded = keypair(private_key(secret))[1]
        assert encoded == payload[role + "PublicKey"]
        pairs.add(encoded)
    assert len(pairs) == 3


def test_keep_mode_ignores_local_signing_keys(tmp_path: Path) -> None:
    import base64
    import json

    from pydantic import TypeAdapter

    env = {key: os.environ[key] for key in ("PATH", "HOME", "UV_PROJECT_ENVIRONMENT") if key in os.environ}
    env.update(PATH=f"{tmp_path}:{env['PATH']}", UV_NO_SYNC="1")
    fields = {"auth-jwt-secret": "test-auth", "postgres-password": "test-postgres"}
    expected: dict[str, str] = {}
    for helm, name in (("executionToken", "execution-token"), ("routerPermit", "router-permit"), ("routerWarmup", "router-warmup")):
        seed, public = generate_keypair()
        fields[f"{name}-private-key"] = expected[helm + "PrivateKey"] = seed
        fields[f"{name}-public-key"] = expected[helm + "PublicKey"] = public
        env[name.replace("-", "_").upper() + "_PRIVATE_KEY"] = generate_keypair()[0]
    fixture = {k: base64.b64encode(v.encode()).decode() for k, v in fields.items()}
    kubectl = tmp_path / "kubectl"
    _ = kubectl.write_text("#!/bin/sh\ncat <<'EOF'\n" + json.dumps({"data": fixture}) + "\nEOF\n")
    kubectl.chmod(0o700)
    rendered = subprocess.check_output(
        ["bash", "deploy/scripts/helm_platform_secrets_keep.sh"], env=env, cwd=ROOT, timeout=30,
    )
    payload = TypeAdapter(dict[str, object]).validate_json(rendered)
    assert expected.items() <= payload.items()
