"""Offline contract tests. No real credentials, workflow dispatch or cluster access."""

import base64
import json
import subprocess
import tempfile
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast
from unittest.mock import Mock

import pytest
import yaml

from core.ai.providers import LLM_PROVIDER_DEFAULT_BASE_URLS
from deploy.scripts import gitverse_deploy as dispatch
from deploy.scripts import gitverse_helm as runner
from deploy.scripts import platform_secrets as credentials
from deploy.scripts.platform_secrets import ALIASES, BINDINGS, INPUTS, PROVIDERS, merge
from deploy.scripts.rollout import phases, secret_revisions, workloads

CHART = Path("deploy/helm/agent-lab")
BASE = {"postgres-password": "unchanged-db", "auth-jwt-secret": "test-auth"}
CAILA = "LLM__CAILA__API_KEY"
SHA = "b" * 40


def test_workflow_explicit_allowlist_matches_chart_and_provider_catalog() -> None:
    runner.check_bindings()
    assert len({item["key"] for item in BINDINGS.values()}) == len(BINDINGS)
    assert len(INPUTS) == sum(bool(item["env"]) for item in BINDINGS.values())
    assert set(PROVIDERS) == set(LLM_PROVIDER_DEFAULT_BASE_URLS)
    assert not (ALIASES.keys() & INPUTS.keys())
    for name in PROVIDERS.values():
        assert name + "S" in INPUTS
    text = Path(".github/workflows/deploy.yml").read_text()
    assert "workflow_dispatch:" in text and "\n  push:" not in text
    assert "runs-on: linnex-mac" in text
    before_checkout = text.split("docker run", 1)[0]
    assert "    if:" not in before_checkout
    for key, value in (("SERVER_URL", "https://gitverse.ru"), ("REPOSITORY", "zambas/agent-lab"),
                       ("REF", "refs/heads/main"), ("EVENT_NAME", "workflow_dispatch")):
        assert f'test "$GITHUB_{key}" = {value} ||' in before_checkout
    assert 'test "$REQUESTED" = "$GITHUB_SHA" ||' in before_checkout
    assert "toJSON(secrets)" not in text and "SERVER_SSH_KEY" not in text
    assert "DEPLOY_VALUE_" not in text.split("Merge runtime secrets")[0]


def test_adding_a_provider_keeps_cluster_values_even_with_postgres_password() -> None:
    current = {**BASE, "llm-requesty-api-key": "kept", "llm-caila-api-key": "replace",
               "router-control-token": "c" * 32, "router-inference-token": "i" * 32}
    values = merge(current, {CAILA: "updated", "POSTGRES_PASSWORD": BASE["postgres-password"],
                             "LLM__REQUESTY__API_KEY": "", "UNRELATED_TOKEN": "private"})
    assert values["llmCailaApiKey"] == "updated"
    assert values["llmRequestyApiKey"] == "kept"
    assert values["routerControlToken"] != values["routerInferenceToken"]
    assert "private" not in values.values()
    assert set(values) == BINDINGS.keys()
    assert values == merge({BINDINGS[k]["key"]: v for k, v in values.items()}, {})


@pytest.mark.parametrize(("name", "value"), [
    (CAILA, " "), (CAILA, "YOUR_CAILA_API_KEY"), (CAILA, "invalid\nkey"),
    (CAILA + "S", "not-json"), (CAILA + "S", "[]"), (CAILA + "S", '["ok", ""]'),
    (CAILA + "S", '["YOUR_KEY"]'), (CAILA + "S", '{"bad": 1}'), (CAILA + "S", "[7]"),
    ("AUTH_VK_CLIENT_ID", "invalid"), ("AUTH_SBER_CLIENT_ID", "partial"),
    ("POSTGRES_PASSWORD", "changed"), ("AUTH_JWT_SECRET", "changed"),
    ("PUSH__FCM_CREDENTIALS_JSON", "[]"), ("PROXY__PROXIES", "not-json"),
])
def test_reject_unsafe_updates_without_echoing_values(name: str, value: str) -> None:
    with pytest.raises(SystemExit) as exc:
        _ = merge(BASE, {name: value})
    if len(value) > 2:
        assert value not in str(exc.value)


def test_aliases_are_unambiguous_and_service_keys_stay_separate() -> None:
    provided = {"LLM_OPENROUTER_API_KEY": "llm", "STT__CLOUD_RU__API_KEY": "speech",
                "PROXY__PROXIES": '["http://example.test"]', "AUTH_APPLE_PRIVATE_KEY": 'line1\n"line2"'}
    merged = merge(BASE, provided)
    assert merged["llmOpenrouterApiKey"] == "llm"
    assert merged["ragEmbeddingApiKey"] == merged["ttsCloudRuApiKey"] == ""
    assert merged["sttCloudRuApiKey"] == "speech"
    assert merged["proxyUrl"] == "http://example.test"
    assert merged["authApplePrivateKey"] == provided["AUTH_APPLE_PRIVATE_KEY"]
    with pytest.raises(SystemExit, match="Конфликт"):
        _ = merge(BASE, {**provided, "LLM__OPENROUTER__API_KEY": "different"})


def test_existing_secret_read_failure_never_becomes_bootstrap(monkeypatch: pytest.MonkeyPatch) -> None:
    mock = Mock(return_value=subprocess.CompletedProcess(["kubectl"], 1, stdout=b"", stderr=b"private"))
    monkeypatch.setattr(subprocess, "run", mock)
    with pytest.raises(SystemExit, match="прочитать"):
        _ = credentials.live_secret("platform")
    with pytest.raises(SystemExit, match="POSTGRES"):
        _ = merge(None, {CAILA: "new"})


def render(values: dict[str, str], versions: dict[str, str]) -> str:
    payload = {"platformSecrets": {"create": True, **values}, "platformSecretRevisions": versions}
    return subprocess.check_output(
        ["helm", "template", "agent-lab", str(CHART), "--is-upgrade", "-f", str(CHART / "values-prod.yaml"),
         "--set-string", "image.tag=abc1234", "-f", "-"], text=True, input=json.dumps(payload),
    )


def test_actual_helm_secret_and_exact_same_tag_restart_set() -> None:
    supplied = {name: "deployment-fixture-6138-" + provider for provider, name in PROVIDERS.items()}
    supplied.update({name + "S": json.dumps([key + "-2"]) for name, key in supplied.items()})
    env = {"DEPLOY_EXPECTED": ",".join(supplied), **{runner.PREFIX + k: v for k, v in supplied.items()}}
    original = merge(BASE, runner.collect(env))
    template = render(original, {})
    versions = secret_revisions(template, original)
    before = render(original, versions)
    assert all(value in before for value in versions.values())
    document = next(doc for doc in before.split("\n---") if "templates/01-platform-secrets.yaml" in doc)
    secret = cast(dict[str, dict[str, str]], yaml.safe_load(document))["stringData"]
    for variable, value in supplied.items():
        key = BINDINGS[INPUTS[variable]]["key"]
        assert secret[key] == value
        assert f"name: {variable}\n" in before
        assert f"key: {key}\n" in before
        assert value not in before.replace(document, "")
    updated = merge(secret, {CAILA: "new-caila"})
    revisions = secret_revisions(before, updated)
    after = render(updated, revisions)
    assert secret_revisions(after, updated) == revisions
    changed = [name for batch, _held in phases(workloads(before), workloads(after)) for name in batch]
    assert sorted(changed) == ["flows", "flows-worker", "frontend", "idle-worker"]
    assert list(phases(workloads(after), workloads(after))) == [((), {})]


def test_inventory_checks_pagination_and_unknown_model_bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    first = {"total_count": 4, "secrets": [{"name": name} for name in
             ("KUBECONFIG_B64", "CLOUD_RU_KEY_ID", "CLOUD_RU_KEY_SECRET")]}
    api = Mock(side_effect=[first, {"total_count": 4, "secrets": [{"name": CAILA}]}])
    monkeypatch.setattr(dispatch, "request", api)
    assert dispatch.inventory("fake") == {CAILA}
    api.side_effect = [first, {"total_count": 4, "secrets": [{"name": "LLM__NEW__API_KEY"}]}]
    with pytest.raises(SystemExit, match="LLM__NEW__API_KEY"):
        _ = dispatch.inventory("fake")
    api.side_effect = [first, first]
    with pytest.raises(SystemExit, match="полный список"):
        _ = dispatch.inventory("fake")


def test_offline_runner_blocks_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    api = Mock(side_effect=[{"commit": {"sha": SHA}}, {"runners": [{"name": "linnex-mac", "status": "offline"}]}])
    monkeypatch.setattr(dispatch, "request", api)
    with pytest.raises(SystemExit, match="недоступен"):
        _ = dispatch.preflight("fake", SHA)
    assert api.call_count == 2


def test_missing_or_unexpected_gitverse_values_stop_before_helm() -> None:
    with pytest.raises(SystemExit, match=CAILA):
        _ = runner.collect({"DEPLOY_EXPECTED": CAILA, runner.PREFIX + CAILA: ""})
    with pytest.raises(SystemExit, match="изменился"):
        _ = runner.collect({"DEPLOY_EXPECTED": CAILA, runner.PREFIX + CAILA: "key", runner.PREFIX + "HF_TOKEN": "other"})


def test_runner_uses_only_stdin_and_cleans_up(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env = {
        "GITHUB_SERVER_URL": "https://gitverse.ru", "GITHUB_REPOSITORY": "zambas/agent-lab",
        "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "workflow_dispatch", "DEPLOY_COMMIT": SHA,
        "GITHUB_SHA": SHA, "DEPLOY_EXPIRES": "1200", "DEPLOY_EXPECTED": CAILA,
        runner.PREFIX + CAILA: "sentinel-key", "KUBECONFIG_B64": base64.b64encode(b"fake").decode(),
        "DEPLOY_NAMESPACE_UID": "target", "ROLLOUT_DRAIN_WRITERS": "",
    }
    monkeypatch.setenv("KUBECONFIG", "test-only")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(time, "time", lambda: 1000)
    monkeypatch.setattr(tempfile, "TemporaryDirectory", Mock(return_value=TemporaryDirectory(dir=tmp_path)))
    monkeypatch.setattr(subprocess, "check_output", Mock(side_effect=[SHA, "target"]))
    command = Mock()
    monkeypatch.setattr(subprocess, "run", command)
    runner.run()
    command.assert_called_once()
    assert "sentinel-key" not in str(command.call_args.args)
    assert json.loads(cast(str, command.call_args.kwargs["input"]))[CAILA] == "sentinel-key"
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("outcome", ["success", "failure", "cancelled", "skipped"])
def test_dispatch_pins_sha_and_waits_for_exact_run(monkeypatch: pytest.MonkeyPatch, outcome: str) -> None:
    run = {"commit_sha": SHA, "event": "workflow_dispatch", "ref": "refs/heads/main", "id": 13}
    pending = [{**run, "status": "running"}]
    finished = [{**run, "status": outcome}, {**run, "status": "success", "commit_sha": "a" * 40, "id": 14}]
    monkeypatch.setattr(dispatch, "runs", Mock(side_effect=[[], pending, finished]))
    monkeypatch.setattr(time, "sleep", Mock())
    monkeypatch.setattr(subprocess, "check_output", Mock(return_value="platform-id"))
    api = Mock()
    monkeypatch.setattr(dispatch, "request", api)
    if outcome == "success":
        dispatch.deploy("test-token", SHA, {CAILA})
    else:
        with pytest.raises(SystemExit, match=outcome):
            dispatch.deploy("test-token", SHA, {CAILA})
    api.assert_called_once()
    request = cast(dict[str, str], api.call_args.args[2])
    assert request["commit"] == SHA and request["namespace_uid"] == "platform-id"
    assert request["expected"] == CAILA
    assert "test-token" not in request.values()


def test_no_launch_from_wrong_branch_or_expired_request(monkeypatch: pytest.MonkeyPatch) -> None:
    env = {"GITHUB_SERVER_URL": "https://gitverse.ru", "GITHUB_REPOSITORY": "zambas/agent-lab",
           "GITHUB_REF": "refs/heads/topic", "GITHUB_EVENT_NAME": "workflow_dispatch",
           "DEPLOY_COMMIT": SHA, "GITHUB_SHA": SHA, "DEPLOY_EXPIRES": "1000"}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    command = Mock()
    monkeypatch.setattr(subprocess, "run", command)
    with pytest.raises(SystemExit, match="main"):
        runner.run()
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    with pytest.raises(SystemExit, match="Время"):
        runner.run()
    command.assert_not_called()


def test_provider_inputs_are_selected_explicitly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(credentials, "ROOT", tmp_path)
    _ = (tmp_path / "conf.local.json").write_text(json.dumps({
        "llm": {"caila": {"api_key": "test-key"}, "openai": {"api_key": "test-other"}},
    }))
    assert credentials.router_inputs("caila") == {CAILA: "test-key"}
    with pytest.raises(SystemExit):
        _ = credentials.router_inputs("unknown")


def test_make_delivery_with_real_template_and_isolated_cluster(tmp_path: Path) -> None:
    """Replace only the network endpoints. The production recipe and Helm renderer run unchanged."""
    import shutil
    import sys

    tools = tmp_path / "bin"
    tools.mkdir()
    scripts = tmp_path / "deploy/scripts"
    scripts.mkdir(parents=True)
    signing = Path("core/secrets/signing.py")
    (tmp_path / signing.parent).mkdir(parents=True)
    _ = shutil.copyfile(signing, tmp_path / signing)
    for name in ("rollout.py", "platform_secrets.py", "router_signing.py"):
        _ = shutil.copyfile(Path("deploy/scripts") / name, scripts / name)
    for name in ("prepull-image", "openfga_load_pinned_ids", "helm_precheck_install_secret_conflict",
                 "openfga_bootstrap_cluster", "helm_cleanup_stale_ingress"):
        _ = (scripts / (name + ".sh")).write_text("exit 0\n")
    _ = shutil.copytree(CHART, tmp_path / CHART)
    source = Path("Makefile").read_text()
    recipe = source[source.index("ifeq ($(K8S_FROM_CI),1)"):source.index("# Опционально: LAN-копия")]
    _ = (tmp_path / "Makefile").write_text("require-image-tag:\n" + recipe)
    initial = merge(BASE, {})
    revisions = secret_revisions(render(initial, {}), initial)
    _ = (tmp_path / "old.yaml").write_text(render(initial, revisions))
    _ = (tmp_path / "old.json").write_text(json.dumps({k: base64.b64encode(v.encode()).decode() for k, v in BASE.items()}))
    for tool in ("kubectl", "helm"):
        path = tools / tool
        _ = path.write_text("""#!/usr/bin/env python3
import base64, json, os, sys
from pathlib import Path
assert not any("fixture-private-value" in arg for arg in sys.argv)
assert not any("fixture-private-value" in value for value in os.environ.values())
args = sys.argv[1:]
if "pvc/sandbox-programs" in args or "rollout" in args:
    pass
elif args[:3] == ["get", "secret", "platform-secrets"]:
    print(json.dumps({"data": json.loads(Path("old.json").read_text())}))
elif args[0] == "list":
    print(json.dumps([{"revision": Path("revision").read_text() if Path("revision").exists() else "1",
                       "status": "deployed"}]))
elif args[:2] == ["get", "manifest"]:
    print(Path("old.yaml").read_text())
elif args[0] == "template":
    os.execv(os.environ["RENDERER"], ["helm", *args])
elif args[0] == "upgrade":
    payload = json.load(sys.stdin)
    values = payload["platformSecrets"]
    assert values["llmCailaApiKey"] == "fixture-private-value"
    assert values["postgresPassword"] == "unchanged-db"
    assert payload["platformSecretRevisions"]["frontend"]
    if os.environ.get("STALE"):
        values["llmCailaApiKey"] = "previous-value"
    bindings = json.loads(Path("deploy/helm/agent-lab/files/platform-secrets.json").read_text())
    Path("old.json").write_text(json.dumps({
        item["key"]:base64.b64encode(values[field].encode()).decode() for field,item in bindings.items()}))
    rev = Path("revision")
    rev.write_text(str(int(rev.read_text() if rev.exists() else "1")+1))
else:
    sys.exit("Unexpected operation")
""")
        path.chmod(0o700)
    env = {"HOME": str(tmp_path), "PATH": f"{tools}:{Path(sys.executable).parent}:/usr/bin:/bin", "CHECK_PUBLIC": "0",
           "RENDERER": shutil.which("helm") or "", "PYTHON_GIL": "0"}
    for stale in ("", "1"):
        command = ["make", "k8s-deploy", "K8S_FROM_CI=1", "IMAGE_TAG=abc1234", f"HELM_CHART={CHART}",
                   "K8S_NAMESPACE=platform", "K8S_RELEASE=agent-lab", "HELM_WAIT_TIMEOUT=1m",
                   f"HELM_VALUES={CHART}/values.yaml", f"HELM_VALUES_PROD={CHART}/values-prod.yaml",
                   "INFERENCE_IMAGE=linnex.cr.cloud.ru/agent-lab-gpu:abc1234"]
        result = subprocess.run(command, env={**env, "STALE": stale}, cwd=tmp_path, text=True, capture_output=True,
                                input=json.dumps({CAILA: "fixture-private-value"}), timeout=90)
        assert "fixture-private-value" not in result.stdout + result.stderr
        if stale:
            assert result.returncode != 0 and "llm-caila-api-key" in result.stderr, result.stderr
        else:
            assert result.returncode == 0, result.stderr
