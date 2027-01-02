"""Проверка границ Router по фактическим манифестам трёх режимов Helm."""

import json
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import yaml

from core.types import JsonObject, require_json_array, require_json_object
from deploy.scripts.router_signing import prepare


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

    bootstrap = prepare({"authJwtSecret": "chart-test-only"}, {})
    payload = json.dumps({"platformSecrets": bootstrap}).encode()
    command.extend(("--values", "-"))

    def tokens(documents: Iterable[object]) -> tuple[str, str]:
        parsed, = documents
        data = section(require_json_object(parsed), "stringData")
        return identifier(data, "router-control-token"), identifier(data, "router-inference-token")

    def render(*values: str) -> tuple[str, str]:
        result = subprocess.check_output([*command, *values], input=payload)
        return tokens(yaml.safe_load_all(result))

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
            capture_output=True, input=payload,
        )
        require(result.returncode != 0 and b"Router requires" in result.stderr, "Helm принял неверную пару токенов")


def check(
    chart: Path, accelerator: str | None, *, dedicated: bool = False, turns: str = "shared", models: str = "shared",
    grants: str = "", retired: bool = False,
) -> None:
    local = accelerator is not None
    delivery = accelerator == "cpu" or dedicated or turns != "shared" or models != "shared"
    print(f"Router · Inference {accelerator or 'off'} · dedicatedApplications={dedicated} · turns={turns} · local={models}")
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
            *(["--set", "router.receiptSecretName=delivery-db,router.identitySecretName=identity-db",
               "--set", "router.publicationSecretName=publication",
               "--set", "openfga.storeId=store,openfga.authorizationModelId=model"] if delivery else []),
            "--set", f"router.dedicatedApplications={str(dedicated).lower()},router.turns={turns},router.local={models}",
            "--set", f"router.retireShared={str(retired).lower()}",
            "--set-string", f"router.grantsSecretName={grants}",
            *placement,
        ],
    )
    manifests = index_manifests(yaml.safe_load_all(output))
    for key in (
        ("Deployment", "inference"),
        ("Service", "inference"),
        ("Service", "router-warmup"),
        ("PersistentVolumeClaim", "inference-model-cache"),
        ("NetworkPolicy", "inference-router-only"),
    ):
        require((key in manifests) == local, f"Неверный состав ресурсов {key}")
    primary = "router-applications" if retired else "router"
    require((("Deployment", "router") in manifests) != retired, "Неверное состояние общего Router")
    require(section(manifests["Service", "router"], "selector") == {"app": primary}, "Нет получателя для router")
    probes: dict[str, str] = {} if retired else {"router": "/ready"}
    for reader, enabled in (("router-applications", dedicated), ("router-turns", turns != "shared"), ("router-local", models != "shared")):
        for kind in ("Service", "Deployment"):
            require(((kind, reader) in manifests) == enabled, f"Неверный состав {kind} {reader}")
        if enabled:
            probes[reader] = "/ready/" + reader.removeprefix("router-")
    readers = set(probes)
    inference_readers: set[str] = readers & {"router", "router-local"} if local else set()
    envs: dict[str, dict[str, object]] = {}
    holders: dict[str, set[str]] = {}
    grant_fields: dict[str, str] = {}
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
                    identifier(section(backend, "service")) not in {"inference", "router-warmup", "router-turns", "router-local"},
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
            if name in readers:
                probe = section(container, "readinessProbe", "httpGet")
                require(probe.get("path") == probes[name],
                        "Готовность опубликованных подключений не должна зависеть от Frontend")
            for entry in entries(container, "env"):
                field = identifier(entry)
                if "valueFrom" in entry:
                    source = section(entry, "valueFrom")
                    if "secretKeyRef" in source:
                        secret = identifier(section(source, "secretKeyRef"), "key")
                        holders.setdefault(secret, set()).add(name)
                        if grants and identifier(section(source, "secretKeyRef")) == grants:
                            require(name == "frontend" and not section(source, "secretKeyRef").get("optional"),
                                    "Списки разрешений нужны только издателю и должны быть полными")
                            grant_fields[field] = secret
                if field == "SERVER__ROUTER_SERVICE_URL" and name != "inference":
                    require(entry.get("value") == "http://router:8030", f"Обход готовности Router в {name}")
                if field == "ROUTER_INFERENCE_URL":
                    require(name in inference_readers, f"Прямой адрес Inference в {name}")
                if name in readers | {"inference", "frontend", "flows"}:
                    values = envs.setdefault(name, {})
                    require(field not in values, f"Повтор {name}.{field}")
                    values[field] = entry.get("value")
    require(
        holders.get("router-control-token", set()) == (set() if retired else {"router", "frontend"})
        and holders.get("router-offer-key", set()) == ({"frontend"} if retired else set()),
        "Нарушена граница допуска",
    )
    require(grant_fields == ({
        "ROUTER_CONTROL__ROUTES": "routes", "ROUTER_CONTROL__FLOW_POOLS": "flow-pools",
        "ROUTER_CONTROL__PUBLIC_FLOWS": "public-flows",
    } if grants else {}), "Неверная публикация разрешений Router")
    speech_keys = {"stt-cloud-ru-api-key", "tts-cloud-ru-api-key"}
    require({key for key in holders if key.startswith(("stt-", "tts-"))} == speech_keys, "Неверный набор ключей речи")
    for key in speech_keys | {"rag-embedding-api-key"}:
        require(holders.get(key) == {"frontend"}, f"Ключ {key} доступен вне допуска Router")
    for key in ("llm-caila-api-key", "llm-caila-api-keys"):
        require(
            holders.get(key) == {"frontend", "flows", "flows-worker", "idle-worker"},
            f"Неверный список получателей {key}",
        )
    owners: set[str] = inference_readers | {"inference"} if local else set()
    require(holders.get("router-inference-token", set()) == owners, "Нарушена граница исполнения")
    for key, allowed in (
        ("router-permit-private-key", inference_readers), ("router-permit-public-key", owners),
        ("router-warmup-private-key", {"inference"}), ("router-warmup-public-key", inference_readers),
    ):
        require(holders.get(key, set()) == (allowed if local else set()), f"Нарушена изоляция {key}")
    require(holders.get("execution-token-public-key", set()) & readers == readers - {"router-applications"},
            "Неверная область проверки внутренних подписей Router")
    for key in ("execution-token-private-key", "auth-jwt-secret", "secrets-encryption-key"):
        require(not holders.get(key, set()).intersection(readers | {"inference"}), f"Избыточные права {key}")
    for name in ("frontend", "flows"):
        require(envs[name].get("SERVER__ROUTER_LOCAL_URL") == (
            "http://router-local:8030" if models == "dedicated" else None
        ), f"Неверное переключение локальных моделей в {name}")
        require(envs[name].get("SERVER__ROUTER_TURNS_URL") == (
            "http://router-turns:8030" if turns == "dedicated" else None
        ), f"Неверное переключение подписанных запросов в {name}")
        require(
            envs[name]["SERVER__ROUTER_SERVICE_URL"] == "http://router:8030", f"Нет Router в {name}"
        )
    gateway = section(manifests["Deployment", primary], "template", "spec")
    if accelerator == "cpu":
        require(section(gateway, "nodeSelector")["kubernetes.io/hostname"] == "gateway", "Router потерял назначенный узел")
    else:
        require("nodeSelector" not in gateway, "Router должен допускать автоматическое размещение")
    router = envs[primary]
    for key, owners_for_key in (
        ("router-publication-key", (readers - {"router-local"}) | {"frontend"}),
        ("router-publication-previous-key", readers - {"router-local"}),
    ):
        require(holders.get(key, set()) == (owners_for_key if delivery else set()), f"Ошибка изоляции {key}")
    revision = router.get("ROUTER_CATALOG_REVISION")
    require(bool(revision) == delivery and revision == envs["frontend"].get("ROUTER_CATALOG_REVISION"),
            "Публикация каталога и Router должны использовать одну ревизию")
    for owner, values in envs.items():
        require(owner in readers | {"frontend"} or "ROUTER_CATALOG_REVISION" not in values,
                f"Лишний доступ к ревизии каталога у {owner}")
    for key, holder in (
        ("router-identity-dsn", "router"), ("router-identity-private-key", "router"),
        ("router-identity-public-key", "frontend"),
    ):
        expected = readers if key == "router-identity-dsn" else set[str]() if retired else {holder}
        require(holders.get(key, set()) == (expected if delivery else set()), f"Ошибка изоляции {key}")
    if delivery:
        for field in ("OPENFGA__STORE_ID", "OPENFGA__AUTHORIZATION_MODEL_ID", "OPENFGA__API_URL"):
            require(bool(router.get(field)) and router[field] == envs["frontend"][field], f"Ошибка привязки {field}")
    require(("ROUTER_RECEIPT_DSN" in router) == delivery, "Ошибка настройки доставки квитанций")
    for key in ("router-receipt-dsn", "router-receipt-private-key", "router-receipt-previous-public-key",
                "router-receipt-previous-private-key"):
        require(holders.get(key, set()) == (readers if delivery else set()),
                "Ошибка изоляции доступа к квитанциям")
    if not retired:
        require(router["ROUTER_CONTROL_URL"] == "http://frontend:8002/frontend/api/internal/router",
                "Ошибка адреса допуска")
    for reader in readers:
        service = manifests["Service", reader]
        require(service["type"] == "ClusterIP" and not service.get("publishNotReadyAddresses")
                and section(service, "selector") == {"app": reader}, f"Небезопасный адрес {reader}")
        spec = manifests["Deployment", reader]
        annotations = section(spec, "template", "metadata", "annotations")
        require(annotations.get("prometheus.io/scrape") == "true" and annotations.get("prometheus.io/port") == "8030",
                f"Нет метрик у {reader}")
        require(section(spec, "template", "metadata", "labels").get("app") == reader,
                f"Селектор не соответствует {reader}")
    for reader in readers - {"router"}:
        isolated = envs[reader]
        require(manifests["Deployment", reader]["replicas"] == 2, f"Нужно две реплики {reader}")
        require(("ROUTER_INTENT_PUBLIC_KEY" in isolated) == (reader != "router-applications"),
                f"Неверная область подписанных запросов у {reader}")
        for field in ("ROUTER_CATALOG_REVISION", "OPENFGA__STORE_ID", "OPENFGA__AUTHORIZATION_MODEL_ID", "OPENFGA__API_URL"):
            require(isolated[field] == router[field], f"Разные настройки реплик {field}")
        require(("ROUTER_INFERENCE_URL" in isolated) == (reader in inference_readers),
                f"Неверный доступ к реплике у {reader}")
        if reader in inference_readers:
            require(isolated["ROUTER_INFERENCE_URL"] == "http://inference:8014", "Ошибка адреса локальных моделей")
            require("ROUTER_PUBLICATION_KEY" not in isolated and "ROUTER_PUBLICATION_PREVIOUS_KEY" not in isolated,
                    "Локальному пулу не нужны ключи внешних провайдеров")
        for field in ("ROUTER_CONTROL_URL", "ROUTER_CONTROL_TOKEN", "ROUTER_IDENTITY_PRIVATE_KEY"):
            require(field not in isolated, f"Ненужный доступ в автономном режиме {field}")
    if not local:
        return
    warmup = manifests["Service", "router-warmup"]
    executor = "router-local" if retired else "router"
    require(warmup == {**manifests["Service", executor], "publishNotReadyAddresses": True}, "Неверная маршрутизация прогрева")
    require(envs["inference"]["SERVER__ROUTER_SERVICE_URL"] == "http://router-warmup:8030",
            "Прогрев зависит от готовности Frontend")
    require(envs[executor]["ROUTER_INFERENCE_URL"] == "http://inference:8014", "Ошибка адреса исполнения")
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
        for name, port in [*((name, 8014) for name in inference_readers), ("prometheus", 9090)]
    ]
    require(
        len(ingress) == len(rules) and all(rule in ingress for rule in rules),
        "Неверные разрешения Inference",
    )


if __name__ == "__main__":
    check_router_tokens(Path(sys.argv[1]))
    for device in ("cuda", "cpu", None):
        check(Path(sys.argv[1]), device)
    check(Path(sys.argv[1]), None, dedicated=True)
    check(Path(sys.argv[1]), "cpu", dedicated=True, turns="dedicated")
    check(Path(sys.argv[1]), "cpu", dedicated=True, turns="dedicated", models="dedicated", grants="grants-v2")
    check(Path(sys.argv[1]), "cpu", dedicated=True, turns="standby", models="dedicated")
    check(Path(sys.argv[1]), "cpu", dedicated=True, turns="dedicated", models="dedicated", grants="grants-v2", retired=True)
    check(Path(sys.argv[1]), None, dedicated=True, turns="dedicated", grants="grants-v2", retired=True)
    check(Path(sys.argv[1]), "cuda", models="standby")
    check(Path(sys.argv[1]), None, turns="standby")
    check(Path(sys.argv[1]), None, turns="dedicated")
    for invalid_config in (
        "router.dedicatedApplications=true,inference.enabled=false",
        "router.publicationSecretName=sealed",
        "router.turns=standby",
        "router.turns=dedicated",
        "router.turns=unknown",
        "router.local=unknown",
        "router.local=dedicated",
        "router.local=standby,inference.enabled=false,router.publicationSecretName=sealed,router.identitySecretName=i,router.receiptSecretName=r,openfga.storeId=s,openfga.authorizationModelId=m",
        "router.applicationOnly=true",
        "router.retireShared=true",
        "router.retireShared=true,router.turns=standby,router.dedicatedApplications=true,inference.enabled=false,router.publicationSecretName=sealed,router.identitySecretName=i,router.receiptSecretName=r,openfga.storeId=s,openfga.authorizationModelId=m",
    ):
        rendered = subprocess.run(
            ["helm", "template", "invalid", sys.argv[1], "--set", f"image.tag=lint,{invalid_config}"],
            capture_output=True,
        )
        require(rendered.returncode != 0, "Helm принял неполную конфигурацию Router")
