"""The publisher keeps working after the last control credential is removed."""

import base64
import json
import subprocess
from uuid import uuid4

import pytest
import yaml
from pydantic import SecretStr, ValidationError
from starlette.requests import Request

from apps.frontend.config import FrontendSettings
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_publication import RoutePublisher
from core.api.router_control import RouterControlHttp
from core.api.router_protocol import ROUTER_CONTROL_ACTIONS
from core.authz import AuthzService
from deploy.scripts.rollout import ROUTER_READERS, phases, workloads
from scripts.gates.repo.router_chart import index_manifests, section
from tests.fixtures.router_gateway import control as control


def _render(*, retire: bool, held: dict[str, str] | None = None, standby: bool = False) -> str:
    mode = "standby" if standby else "dedicated"
    values = {
        "inference": {"enabled": True}, "image": {"tag": "cutover"},
        "router": {
            "publicationSecretName": "publication", "identitySecretName": "identity", "receiptSecretName": "receipts",
            "grantsSecretName": "grant-set-1", "dedicatedApplications": True, "turns": mode, "local": mode,
            "retireShared": retire,
        },
        "openfga": {"storeId": "store", "authorizationModelId": "model"},
        "rolloutHold": held or {},
    }
    return subprocess.check_output([
        "helm", "template", "agent-lab", "deploy/helm/agent-lab", "--is-upgrade",
        "-f", "deploy/helm/agent-lab/values-prod.yaml", "-f", "-",
    ], input=json.dumps(values), text=True)


def test_removing_and_restoring_the_last_control_reader() -> None:
    standby = workloads(_render(retire=False, standby=True))
    dedicated = workloads(_render(retire=False))
    retired = workloads(_render(retire=True))
    assert "router" not in retired and ROUTER_READERS <= retired.keys()
    with pytest.raises(ValueError, match="dedicated Router"):
        _ = list(phases(standby, retired))
    with pytest.raises(ValueError, match="readers before retirement"):
        _ = list(phases({name: w for name, w in dedicated.items() if name != "router-turns"}, retired))
    rollout = list(phases(dedicated, retired))
    assert rollout and all("router" not in batch for batch, _ in rollout)
    restored = list(phases(retired, dedicated))
    assert restored[0][0] == ("frontend",) and restored[0][1]["router"] == ""
    assert "router" in restored[1][0]
    first = index_manifests(yaml.safe_load_all(_render(retire=False, held=restored[0][1])))
    assert ("Deployment", "router") not in first
    for service, owner in (("router", "router-applications"), ("router-warmup", "router-local")):
        assert section(first["Service", service], "selector") == {"app": owner}
        assert ("Deployment", owner) in first


async def test_offer_key_never_admits_control_requests(
    monkeypatch: pytest.MonkeyPatch, control: RouterControl, authz_service: AuthzService,
) -> None:
    key = uuid4().hex
    monkeypatch.delenv("ROUTER_CONTROL__SERVICE_TOKEN", raising=False)
    monkeypatch.setenv("ROUTER_CONTROL", json.dumps({"network": "test", "inference_project": "inference"}))
    monkeypatch.setenv("ROUTER_CONTROL__OFFER_KEY", key)
    settings = FrontendSettings()
    config = settings.router_control
    assert config and config.service_token is None and config.offer_secret().get_secret_value() == key
    publisher = RoutePublisher(SecretStr(base64.urlsafe_b64encode(bytes(32)).decode("ascii")))
    access = RouterApplicationAccess(
        authz_service, control, config, settings.llm, settings.proxy,
        catalog_revision=uuid4().hex, publisher=publisher,
    )
    assert await access.publish_local()
    api = RouterControlHttp(access)
    for action in ROUTER_CONTROL_ACTIONS:
        request = Request({"type": "http", "headers": [(b"x-linnex-service", key.encode())]})
        assert (await api.handle(request, action)).status_code == 404
    monkeypatch.setenv("ROUTER_CONTROL__SERVICE_TOKEN", uuid4().hex)
    with pytest.raises(ValidationError, match="Publisher-only"):
        _ = FrontendSettings()
