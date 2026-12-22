"""Router has a single service identity in platform configuration and both dev launch modes."""

from pathlib import Path

import yaml

from core.config.models import ServerConfig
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
