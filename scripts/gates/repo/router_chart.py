"""Проверка границ Router по фактическим манифестам трёх режимов Helm."""

import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import yaml

from core.types import JsonObject, require_json_array, require_json_object


def section(doc: JsonObject, *keys: str) -> JsonObject:
    for key in keys:
        doc = require_json_object(doc[key], key)
    return doc


def entries(doc: JsonObject, key: str) -> list[JsonObject]:
    return [require_json_object(item, key) for item in require_json_array(doc.get(key, []), key)]


def identifier(doc: JsonObject, key: str = "name") -> str:
    value = doc[key]
    if not isinstance(value, str) or not value:
        raise ValueError(f"Пустое имя в поле {key}")
    return value


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def index_manifests(documents: Iterable[object]) -> dict[tuple[str, str], JsonObject]:
    manifests: dict[tuple[str, str], JsonObject] = {}
    for raw in documents:
        if raw is None:
            continue
        doc = require_json_object(raw)
        kind = identifier(doc, "kind")
        if kind in {"Service", "Deployment", "PersistentVolumeClaim", "NetworkPolicy", "Ingress"}:
            key = kind, identifier(section(doc, "metadata"))
            require(key not in manifests, f"Повтор ресурса {key}")
            manifests[key] = section(doc, "spec")
    return manifests


def check_router_tokens(chart: Path) -> None:
    command = [
        "helm", "template", "router-check", str(chart),
        "--show-only", "templates/01-platform-secrets.yaml",
        "--set", "image.tag=lint,platformSecrets.create=true",
    ]

    def render(*values: str) -> tuple[str, str]:
        result = subprocess.check_output([*command, *values])
        data = section(require_json_object(yaml.safe_load(result)), "stringData")
        return identifier(data, "router-control-token"), identifier(data, "router-inference-token")

    control, inference = render()
    require(control != inference, "У двух каналов Router один токен")
    for token in (control, inference):
        require(len(token) >= 32 and token.isascii() and token.isalnum(), "Некорректный токен Router")
    supplied = ["--set-string", f"platformSecrets.routerControlToken={control}"]
    require(render(*supplied)[0] == control, "Потерян заданный токен управления")
    require(
        render(*supplied, "--set-string", f"platformSecrets.routerInferenceToken={inference}") == (control, inference),
        "Helm изменил токены Router при повторном выпуске",
    )
    for invalid in ("short", control):
        result = subprocess.run(
            [*command, *supplied, "--set-string", f"platformSecrets.routerInferenceToken={invalid}"],
            capture_output=True,
        )
        require(result.returncode != 0 and b"Router requires" in result.stderr, "Helm принял неверную пару токенов")


def check(chart: Path, accelerator: str | None) -> None:
    local = accelerator is not None
    print(f"Router · Inference {accelerator or 'off'}")
    placement: list[str] = []
    if accelerator == "cpu":
        placement = subprocess.check_output(
            ["bash", str(chart.parents[1] / "scripts/build_helm_node_sets.sh")],
            env={"APPS_NODE": "apps", "INFERENCE_NODE": "master",
                 "SERVICE_OVERRIDES": "router=gateway,inference=cpu-worker"},
            text=True,
        ).splitlines()
        for service, node in (("router", "gateway"), ("inference", "cpu-worker")):
            field = f"{service}.nodeName="
            require([p for p in placement if p.startswith(field)] == [field + node], f"Неверное размещение {service}")
    output = subprocess.check_output(
        [
            "helm",
            "template",
            "router-check",
            str(chart),
            "-f",
            str(chart / "values-prod.yaml"),
            "--set",
            "image.tag=lint",
            "--set",
            f"inference.enabled={str(local).lower()}",
            "--set",
            "inference.embeddingUseBf16=false",
            *placement,
        ],
    )
    manifests = index_manifests(yaml.safe_load_all(output))
    for key in (
        ("Deployment", "inference"),
        ("Service", "inference"),
        ("PersistentVolumeClaim", "inference-model-cache"),
        ("NetworkPolicy", "inference-router-only"),
    ):
        require((key in manifests) == local, f"Неверный состав ресурсов {key}")
    envs: dict[str, dict[str, object]] = {}
    holders: dict[str, set[str]] = {}
    for (kind, name), spec in manifests.items():
        if kind == "Ingress":
            backends = [
                section(path, "backend")
                for rule in entries(spec, "rules")
                for path in entries(section(rule, "http"), "paths")
            ]
            if "defaultBackend" in spec:
                backends.append(section(spec, "defaultBackend"))
            for backend in backends:
                require(
                    identifier(section(backend, "service")) != "inference",
                    f"Публичный маршрут Inference в {name}",
                )
        if kind != "Deployment":
            continue
        workload = section(spec, "template", "spec")
        for volume in entries(workload, "volumes") if "volumes" in workload else []:
            if "persistentVolumeClaim" in volume:
                claim = identifier(section(volume, "persistentVolumeClaim"), "claimName")
                if claim == "inference-model-cache":
                    require(name == "inference", f"Тома моделей есть у {name}")
        for container in entries(workload, "containers"):
            for entry in entries(container, "env"):
                field = identifier(entry)
                if "valueFrom" in entry:
                    source = section(entry, "valueFrom")
                    if "secretKeyRef" in source:
                        secret = identifier(section(source, "secretKeyRef"), "key")
                        holders.setdefault(secret, set()).add(name)
                if field == "ROUTER_INFERENCE_URL":
                    require(local and name == "router", f"Прямой адрес Inference в {name}")
                if name in {"router", "inference", "frontend", "flows"}:
                    values = envs.setdefault(name, {})
                    require(field not in values, f"Повтор {name}.{field}")
                    values[field] = entry.get("value")
    require(
        holders.get("router-control-token") == {"router", "frontend"}, "Нарушена граница допуска"
    )
    speech_keys = {"stt-cloud-ru-api-key", "tts-cloud-ru-api-key"}
    require({key for key in holders if key.startswith(("stt-", "tts-"))} == speech_keys, "Неверный набор ключей речи")
    for key in speech_keys | {"rag-embedding-api-key"}:
        require(holders.get(key) == {"frontend"}, f"Ключ {key} доступен вне допуска Router")
    for key in ("llm-caila-api-key", "llm-caila-api-keys"):
        require(
            holders.get(key) == {"frontend", "flows", "flows-worker", "idle-worker"},
            f"Неверный список получателей {key}",
        )
    owners: set[str] = {"router", "inference"} if local else set()
    require(holders.get("router-inference-token", set()) == owners, "Нарушена граница исполнения")
    require(manifests["Service", "router"]["type"] == "ClusterIP", "Router должен быть внутренним")
    for name in ("frontend", "flows"):
        require(
            envs[name]["SERVER__ROUTER_SERVICE_URL"] == "http://router:8030", f"Нет Router в {name}"
        )
    gateway = section(manifests["Deployment", "router"], "template", "spec")
    if accelerator == "cpu":
        require(section(gateway, "nodeSelector")["kubernetes.io/hostname"] == "gateway", "Router потерял назначенный узел")
    else:
        require("nodeSelector" not in gateway, "Router должен допускать автоматическое размещение")
    router = envs["router"]
    require(
        router["ROUTER_CONTROL_URL"] == "http://frontend:8002/frontend/api/internal/router",
        "Ошибка адреса допуска",
    )
    if not local:
        return
    require(router["ROUTER_INFERENCE_URL"] == "http://inference:8014", "Ошибка адреса исполнения")
    require(
        manifests["Service", "inference"]["type"] == "ClusterIP", "Inference должен быть внутренним"
    )
    replica = manifests["Deployment", "inference"]
    pod = section(replica, "template", "spec")
    require(
        replica["replicas"] == 1 and section(replica, "strategy")["type"] == "Recreate",
        "Нужен один владелец весов",
    )
    require(pod["automountServiceAccountToken"] is False, "У Inference есть токен Kubernetes")
    (container,) = entries(pod, "containers")
    require("command" not in container and "args" not in container, "Команда запуска Inference задаётся образом")
    require(bool(pod.get("tolerations")) == (accelerator == "cuda"), "Неверный допуск на узел GPU")
    if accelerator == "cpu":
        require(section(pod, "nodeSelector")["kubernetes.io/hostname"] == "cpu-worker", "Inference потерял узел CPU")
    env = envs["inference"]
    cache = manifests["PersistentVolumeClaim", "inference-model-cache"]
    require(cache["accessModes"] == ["ReadWriteOnce"], "Том моделей должен иметь одного владельца")
    (volume,) = [v for v in entries(pod, "volumes") if v.get("name") == "model-cache"]
    require(
        section(volume, "persistentVolumeClaim")["claimName"] == "inference-model-cache",
        "Том с весами должен сохраняться при перезапуске",
    )
    (mount,) = [m for m in entries(container, "volumeMounts") if m.get("name") == "model-cache"]
    require(
        env.get("HF_HOME") == mount["mountPath"] and not mount.get("readOnly"),
        "Установщик и движки должны использовать один доступный для записи кеш весов",
    )
    require(
        {name for name in env if name.startswith("INFERENCE__")} == {
            "INFERENCE__INFRA__BACKEND", "INFERENCE__INFRA__ACCELERATOR", "INFERENCE__INFRA__EMBEDDING_USE_BF16",
        },
        "Helm задаёт только параметры исполнения. Список моделей принадлежит каталогу",
    )
    require(env["INFERENCE__INFRA__BACKEND"] == "transformers", "Для рабочего контура нужны реальные веса")
    require(env["INFERENCE__INFRA__ACCELERATOR"] == accelerator, "Неверный ускоритель")
    for field in ("requests", "limits"):
        gpu = section(container, "resources", field).get("nvidia.com/gpu")
        require(gpu == ("1" if accelerator == "cuda" else None), "Неверная привязка GPU")
    require(env["GRANIAN_WORKERS"] == "1", "Веса загружаются в несколько процессов")
    require(env["INFERENCE__INFRA__EMBEDDING_USE_BF16"] == "false", "Настройка BF16 потеряна")
    forbidden = ("LLM__", "VOICE__", "RAG__", "PAYMENT", "MAIL__", "PUSH__", "S3__")
    require(
        not any(key.startswith(forbidden) for key in env) and not container.get("envFrom"),
        "Лишние настройки Inference",
    )
    policy = manifests["NetworkPolicy", "inference-router-only"]
    require(
        policy["podSelector"] == {"matchLabels": {"app": "inference"}},
        "Политика не охватывает Inference",
    )
    ingress = entries(policy, "ingress")
    rules: list[JsonObject] = [
        {
            "from": [{"podSelector": {"matchLabels": {"app": name}}}],
            "ports": [{"protocol": "TCP", "port": port}],
        }
        for name, port in (("router", 8014), ("prometheus", 9090))
    ]
    require(
        len(ingress) == len(rules) and all(rule in ingress for rule in rules),
        "Неверные разрешения Inference",
    )


if __name__ == "__main__":
    check_router_tokens(Path(sys.argv[1]))
    for device in ("cuda", "cpu", None):
        check(Path(sys.argv[1]), device)
