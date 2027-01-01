"""Dev launchers must start one Router with its control plane and private replica."""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from pydantic import TypeAdapter

from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from scripts.dev import run


def test_router_launch_group(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    launch = parse_json_object((run.project_root / ".vscode/launch.json").read_text())
    groups = map(require_json_object, require_json_array(launch["configurations"]))
    group, = [item for item in groups if item.get("args") == ["router-stack"]]
    strings = TypeAdapter(list[str])
    children = [
        strings.validate_python(require_json_object(item)["configurations"], strict=True)
        for item in require_json_array(launch["compounds"])
    ]
    compounds = [items for items in children if "Run: rag" in items]
    assert compounds and isinstance(group["name"], str)
    for members in compounds:
        assert members.count(group["name"]) == 1
        assert not set(members).intersection({"Run: router", "Run: frontend", "Run: inference"})

    def processes(path: Path) -> dict[str, JsonObject]:
        schema = TypeAdapter(dict[str, dict[str, JsonObject]])
        return schema.validate_python(yaml.safe_load(path.read_text()), strict=True)["procs"]

    monkeypatch.setattr(sys, "argv", ["run.py", *strings.validate_python(group["args"], strict=True)])
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.chdir(run.project_root)
    with (
        patch.dict(os.environ, {"ROUTER_IDENTITY_DSN": "local-test-reader"}, clear=True),
        patch("scripts.dev.openfga_env_bootstrap.require_dev_openfga_env"),
        patch.object(run, "_require_mprocs", return_value="mprocs"),
        patch.object(os, "execvp") as start,
    ):
        run.main()
        start.assert_called_once()
        _, flag, path = strings.validate_python(start.call_args.args[1], strict=True)
        assert flag == "-c"
        selected = processes(Path(path))
        assert selected.keys() == {"frontend", "router", "inference"}
        default = processes(run.project_root / "mprocs.yaml")
        assert selected == {name: default[name] for name in selected}
        for name, config in selected.items():
            assert isinstance(config["shell"], str) and config["shell"].endswith(f"scripts.dev.run {name}")
            assert config.get("autostart", True)
        router = run.build_env("router")
        control, replica = router["ROUTER_CONTROL_TOKEN"], router["ROUTER_INFERENCE_TOKEN"]
        assert control and replica and control != replica
        assert router["ROUTER_INFERENCE_URL"] == f"http://127.0.0.1:{run.SERVICES['inference']['port']}"
        assert run.build_env("frontend")["ROUTER_CONTROL__SERVICE_TOKEN"] == control
        assert router["ROUTER_CATALOG_REVISION"] == run.build_env("frontend")["ROUTER_CATALOG_REVISION"]
        assert len(router["ROUTER_CATALOG_REVISION"]) == 32
        worker = run.build_env("inference")
        assert worker["ROUTER_INFERENCE_TOKEN"] == replica
        assert worker["ROUTER_PERMIT_PUBLIC_KEY"] == router["ROUTER_PERMIT_PUBLIC_KEY"]
        assert "ROUTER_WARMUP_PRIVATE_KEY" in worker and "ROUTER_WARMUP_PRIVATE_KEY" not in router
        assert "ROUTER_PERMIT_PRIVATE_KEY" in router and "ROUTER_PERMIT_PRIVATE_KEY" not in worker
        assert "SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY" not in router
        assert "SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY" not in worker
        assert len({router[name] for name in (
            "ROUTER_INTENT_PUBLIC_KEY", "ROUTER_PERMIT_PUBLIC_KEY", "ROUTER_WARMUP_PUBLIC_KEY",
        )}) == 3


@pytest.mark.parametrize("name", ["frontend", "router", "inference", "voice", "rag_worker", "flows"])
def test_launch_scopes_model_credentials(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROUTER_CONTROL", '{"network":"local","inference_project":"inference"}')
    monkeypatch.setenv("ROUTER_CONTROL__SERVICE_TOKEN", "other")
    monkeypatch.setenv("ROUTER_CATALOG_REVISION", "immutable-release")
    monkeypatch.setenv("ROUTER_PUBLICATION_KEY", "active")
    monkeypatch.setenv("ROUTER_PUBLICATION_PREVIOUS_KEY", "decrypt-only")
    monkeypatch.setenv("ROUTER_CONTROL_TOKEN", "control")
    monkeypatch.setenv("ROUTER_INFERENCE_TOKEN", "replica")
    monkeypatch.setenv("ROUTER_INFERENCE_URL", "http://127.0.0.1:8014")
    monkeypatch.setenv("ROUTER_PERMIT_PRIVATE_KEY", "issuer")
    monkeypatch.setenv("ROUTER_WARMUP_PRIVATE_KEY", "replica-issuer")
    monkeypatch.setenv("SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY", "platform")
    monkeypatch.setenv("AUTH__JWT_SECRET_KEY", "jwt")
    monkeypatch.setenv("LLM__VENDOR__API_KEY", "caller")
    env = run.build_env(name)
    assert ("ROUTER_CATALOG_REVISION" in env) == (name in {"router", "frontend"})
    assert ("ROUTER_PUBLICATION_KEY" in env) == (name in {"router", "frontend"})
    assert ("ROUTER_PUBLICATION_PREVIOUS_KEY" in env) == (name == "router")
    assert ("ROUTER_PERMIT_PRIVATE_KEY" in env) == (name == "router")
    assert ("ROUTER_WARMUP_PRIVATE_KEY" in env) == (name == "inference")
    if name in {"router", "inference"}:
        assert "SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY" not in env
        assert "AUTH__JWT_SECRET_KEY" not in env and "LLM__VENDOR__API_KEY" not in env
    assert ("ROUTER_CONTROL" in env) == (name == "frontend")
    assert env.get("ROUTER_CONTROL__SERVICE_TOKEN") == ("control" if name == "frontend" else None)
    assert env.get("ROUTER_CONTROL_TOKEN") == ("control" if name == "router" else None)
    assert ("ROUTER_INFERENCE_URL" in env) == (name == "router")
    assert env.get("ROUTER_INFERENCE_TOKEN") == ("replica" if name in {"router", "inference"} else None)


@pytest.mark.parametrize("service", ["router", "inference", "frontend", "flows"])
def test_stack_filters_inherited_and_nested_credentials(service: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.testing.stack import build_process_env

    secret_fields = {
        "SANDBOX_EXEC", "AUTH", "SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY", "AUTH__JWT_SECRET_KEY",
        "LLM__VENDOR__API_KEY", "EXECUTION_TOKEN_PRIVATE_KEY", "AUTH_JWT_SECRET",
    }
    for key in secret_fields | {"ROUTER_CONTROL__SERVICE_TOKEN", "router_permit_private_key"}:
        monkeypatch.setenv(key, "synthetic")
    env = build_process_env({
        "ROUTER_PERMIT_PRIVATE_KEY": "permit", "ROUTER_WARMUP_PRIVATE_KEY": "warmup",
        "ROUTER_INFERENCE_TOKEN": "internal", "ROUTER_CONTROL_TOKEN": "control",
    }, service=service)
    if service in {"router", "inference"}:
        assert not secret_fields.intersection(env)
    assert ("ROUTER_PERMIT_PRIVATE_KEY" in env) == (service == "router")
    assert ("ROUTER_WARMUP_PRIVATE_KEY" in env) == (service == "inference")
    assert ("ROUTER_CONTROL_TOKEN" in env) == (service == "router")
    assert ("ROUTER_CONTROL__SERVICE_TOKEN" in env) == (service == "frontend")
    assert ("ROUTER_INFERENCE_TOKEN" in env) == (service in {"router", "inference"})
    assert "router_permit_private_key" not in env
