"""Dev launchers must start one Router with its control plane and private replica."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from scripts.dev import run


def test_router_launch_group(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    launch = json.loads((run.project_root / ".vscode/launch.json").read_text())
    group, = [item for item in launch["configurations"] if item.get("args") == ["router-stack"]]
    compounds = [c for c in launch["compounds"] if "Run: rag" in c["configurations"]]
    assert compounds
    for compound in compounds:
        children = compound["configurations"]
        assert children.count(group["name"]) == 1
        assert not set(children).intersection({"Run: router", "Run: frontend", "Run: inference"})

    monkeypatch.setattr(run.sys, "argv", ["run.py", *group["args"]])
    monkeypatch.setattr(run.tempfile, "tempdir", str(tmp_path))
    monkeypatch.chdir(run.project_root)
    with (
        patch.dict(os.environ, {}, clear=True),
        patch("scripts.dev.openfga_env_bootstrap.require_dev_openfga_env"),
        patch.object(run, "_require_mprocs", return_value="mprocs"),
        patch.object(run.os, "execvp") as start,
    ):
        run.main()
        start.assert_called_once()
        _, flag, path = start.call_args.args[1]
        assert flag == "-c"
        selected = yaml.safe_load(Path(path).read_text())["procs"]
        assert selected.keys() == {"frontend", "router", "inference"}
        default = yaml.safe_load((run.project_root / "mprocs.yaml").read_text())["procs"]
        assert selected == {name: default[name] for name in selected}
        for name, config in selected.items():
            assert config["shell"].endswith(f"scripts.dev.run {name}")
            assert config.get("autostart", True)
        router = run.build_env("router")
        control, replica = router["ROUTER_CONTROL_TOKEN"], router["ROUTER_INFERENCE_TOKEN"]
        assert control and replica and control != replica
        assert router["ROUTER_INFERENCE_URL"] == f"http://127.0.0.1:{run.SERVICES['inference']['port']}"
        assert run.build_env("frontend")["ROUTER_CONTROL__SERVICE_TOKEN"] == control
        assert run.build_env("inference")["ROUTER_INFERENCE_TOKEN"] == replica


@pytest.mark.parametrize("name", ["frontend", "router", "inference", "voice", "rag_worker", "flows"])
def test_launch_scopes_model_credentials(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROUTER_CONTROL", '{"network":"local","inference_project":"inference"}')
    monkeypatch.setenv("ROUTER_CONTROL__SERVICE_TOKEN", "other")
    monkeypatch.setenv("ROUTER_CONTROL_TOKEN", "control")
    monkeypatch.setenv("ROUTER_INFERENCE_TOKEN", "replica")
    monkeypatch.setenv("ROUTER_INFERENCE_URL", "http://127.0.0.1:8014")
    env = run.build_env(name)
    assert ("ROUTER_CONTROL" in env) == (name == "frontend")
    assert env.get("ROUTER_CONTROL__SERVICE_TOKEN") == ("control" if name == "frontend" else None)
    assert env.get("ROUTER_CONTROL_TOKEN") == ("control" if name == "router" else None)
    assert ("ROUTER_INFERENCE_URL" in env) == (name == "router")
    assert env.get("ROUTER_INFERENCE_TOKEN") == ("replica" if name in {"router", "inference"} else None)
