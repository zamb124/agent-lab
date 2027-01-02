"""Router has a single service identity in platform configuration and both dev launch modes."""

import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from apps.frontend.config import FrontendSettings
from core.config.models import ServerConfig
from core.search.public import PUBLIC_SEARCH_FLOW_ID, PUBLIC_SEARCH_SESSION_ISSUER
from scripts.dev.run import SERVICES, render_mprocs_yaml


def test_router_service_address() -> None:
    assert ServerConfig().get_service_url("router") == "http://localhost:8030"
    url = "https://router.internal"
    assert ServerConfig(router_service_url=url).get_service_url("router") == url
    assert SERVICES["router"]["port"] == "8030"


def test_mprocs_router() -> None:
    fixed = Path(__file__).resolve().parents[2] / "mprocs.yaml"
    generated = render_mprocs_yaml(["router"])
    assert (
        yaml.safe_load(fixed.read_text())["procs"]["router"]
        == yaml.safe_load(generated)["procs"]["router"]
    )


def test_publisher_loads_exact_delegates_from_chart_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROUTER_CONTROL", json.dumps({"network": "test", "inference_project": "inference"}))
    monkeypatch.setenv("ROUTER_CONTROL__SERVICE_TOKEN", "a" * 64)
    monkeypatch.setenv("ROUTER_CONTROL__ROUTES", "[]")
    owner = {"company_id": "system", "user_id": "executor", "project_id": "inference", "flow_id": PUBLIC_SEARCH_FLOW_ID}
    monkeypatch.setenv("ROUTER_CONTROL__FLOW_POOLS", json.dumps([{**owner, "egress": "direct"}]))
    delegate = {**owner, "embed_id": "search-demo", "branch_id": "main", "issuer": PUBLIC_SEARCH_SESSION_ISSUER,
                "payment": "free", "local_search_rerank": True}
    monkeypatch.setenv("ROUTER_CONTROL__PUBLIC_FLOWS", json.dumps([delegate]))
    deployment = FrontendSettings().router_control
    assert deployment and deployment.network == "test" and not deployment.routes
    grant = deployment.public_flow("search-demo", PUBLIC_SEARCH_SESSION_ISSUER)
    assert grant and deployment.allows_local_rerank(grant)
    assert not deployment.public_flow("other", PUBLIC_SEARCH_SESSION_ISSUER)
    assert not deployment.public_flow("search-demo", "other")
    monkeypatch.setenv("ROUTER_CONTROL__PUBLIC_FLOWS", json.dumps([{**delegate, "issuer": "other"}]))
    with pytest.raises(ValidationError, match="Local rerank requires"):
        _ = FrontendSettings()
    monkeypatch.setenv("ROUTER_CONTROL__PUBLIC_FLOWS", json.dumps([delegate]))
    monkeypatch.setenv("ROUTER_CONTROL__FLOW_POOLS", "[]")
    with pytest.raises(ValidationError, match="public workflow principal"):
        _ = FrontendSettings()
