"""Проверки изоляции Chromium во всех режимах исходящего трафика."""

import argparse
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import yaml

from core.types import JsonObject, parse_json_object, require_json_array
from deploy.scripts.rollout import SURGE_CPU_M, SURGE_MEMORY_MI, workloads
from scripts.gates.repo.router_chart import entries, identifier, index_manifests, require, section


def _argv(container: JsonObject, field: str) -> list[str]:
    result: list[str] = []
    for arg in require_json_array(container[field], field):
        if not isinstance(arg, str):
            raise ValueError(f"Некорректный аргумент Chromium в {field}")
        result.append(arg)
    return result


def _smoke(container: JsonObject) -> None:
    """Запустить команду из Helm в закрытой сети и прочитать CDP из другого контейнера."""
    def docker(*args: str) -> str:
        return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()

    network = "chromium-test-" + uuid4().hex
    name = network + "-server"
    image = identifier(container, "image")
    entrypoint, *command = _argv(container, "command")
    flags = _argv(container, "args")
    common = [
        "run", "--rm", "--pull=never", "--network", network, "--user", "65534:65534",
        "--cap-drop=ALL", "--read-only", "--security-opt=no-new-privileges",
        "--tmpfs", "/tmp:rw,size=1g", "-e", "HOME=/tmp",
    ]
    _ = docker("network", "create", "--internal", network)
    try:
        _ = docker(*common, "--name", name, "-d", "--entrypoint", entrypoint, image, *command, *flags)
        host = docker("inspect", "-f", "{{range.NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name)
        probe = (
            r'{ printf "GET /json/version HTTP/1.1\r\nHost: %s:9222\r\n\r\n" "$1"; sleep 1; }'
            ' | socat -t2 -T3 - TCP4:"$1":9222,connect-timeout=2'
        )
        for _attempt in range(5):
            time.sleep(1)
            result = subprocess.run(
                ["docker", *common, "--entrypoint", "/bin/bash", image, "-ec", probe, "--", host],
                text=True, capture_output=True, timeout=15,
            )
            if result.returncode == 0 and result.stdout.startswith("HTTP/1.1 200"):
                version = parse_json_object(result.stdout.split("\n\n", 1)[1])
                require(identifier(version, "webSocketDebuggerUrl").startswith(f"ws://{host}:9222/"), "Неверный адрес CDP")
                break
        else:
            raise SystemExit("CDP не ответил из соседнего контейнера")
        launched = docker("exec", name, "cat", "/proc/1/cmdline").split("\0")
        require(all(arg in launched for arg in flags[2:]), "При запуске Chromium потеряны аргументы Helm")
    finally:
        _ = subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)
        _ = docker("network", "rm", network)


def check(chart: Path, mode: str, *servers: str, invalid: bool = False, smoke: bool = False) -> None:
    print(f"Chromium · {mode} · {'отказ' if invalid else 'разрешение'}")
    config = chart / "files/app-conf.json"
    app = parse_json_object(config.read_text())
    app["proxy"] = {**section(app, "proxy"), "browser": mode}
    _ = config.write_text(json.dumps(app))
    secrets = {"proxyEnabled": "true", "proxyProxies": json.dumps(servers)}
    result = subprocess.run(
        [
            "helm", "template", "browser-check", str(chart), "-f", str(chart / "values-prod.yaml"),
            "--set", "image.tag=lint", "-f", "-",
            "-s", "templates/30-apps/chromium.yaml", "-s", "templates/30-apps/deployments.yaml",
        ],
        input=json.dumps({"platformSecrets": secrets}), text=True, capture_output=True,
    )
    if invalid:
        require(result.returncode != 0 and "Chromium" in result.stderr, "Helm принял неверный маршрут")
        return
    require(result.returncode == 0, "Helm не смог построить маршрут Chromium")
    require("test-credential" not in result.stdout, "Реквизиты прокси в манифесте")
    specs = index_manifests(yaml.safe_load_all(result.stdout))
    name = "chromium-cdp"
    labels: JsonObject = {"app": name}
    service = specs["Service", name]
    require(service["selector"] == labels and service["type"] == "ClusterIP", "Неверная граница CDP")
    chromium = specs["Deployment", name]
    require(chromium.get("replicas") == 1 and section(chromium, "strategy").get("type") == "Recreate",
            "Chromium должен заменяться без второй реплики")
    template = section(chromium, "template")
    require(section(template, "metadata", "labels") == labels, "Неверный селектор Chromium")
    require(section(template, "metadata", "annotations")["linnex.io/egress"] == mode, "Режим Chromium потерян")
    pod = section(template, "spec")
    (container,) = entries(pod, "containers")
    require(pod.get("automountServiceAccountToken") is False and not pod.get("hostNetwork"), "Недопустимый доступ Pod")
    require(section(pod, "securityContext").get("runAsNonRoot") is True, "Chromium запускается от root")
    security = section(container, "securityContext")
    require(security.get("readOnlyRootFilesystem") is True and security.get("allowPrivilegeEscalation") is False,
            "Неверные ограничения Chromium")
    require(section(security, "capabilities")["drop"] == ["ALL"], "Лишние права Chromium")
    require(not container.get("envFrom") and all("valueFrom" not in e for e in entries(container, "env")), "Секреты CDP")
    owners = [
        app for (kind, app), spec in specs.items() if kind == "Deployment"
        for item in entries(section(spec, "template", "spec"), "containers")
        if item.get("image") == container["image"] or item.get("name") == name
    ]
    require(owners == [name], "Образ Chromium должен запускаться только в chromium-cdp")
    frontend = specs["Deployment", "frontend"]
    require(section(frontend, "strategy", "rollingUpdate") == {"maxSurge": 1, "maxUnavailable": 0},
            "Frontend должен дождаться готовности новой реплики")
    (public,) = entries(section(frontend, "template", "spec"), "containers")
    require(frontend.get("minReadySeconds") == section(public, "readinessProbe").get("periodSeconds"),
            "Frontend должен оставаться готовым как минимум один период readiness")
    require(section(public, "lifecycle", "preStop", "sleep").get("seconds") == 10,
            "Frontend должен принимать запросы во время обновления адресов в ingress")
    sandbox = specs["Deployment", "sandbox"]
    require("prometheus.io/scrape" not in section(sandbox, "template", "metadata", "annotations"),
            "Sandbox не публикует метрики Granian")
    deployment = specs["Deployment", "browser"]
    require(section(deployment, "strategy", "rollingUpdate") == {"maxSurge": 1, "maxUnavailable": 0},
            "Browser должен обслуживать запросы до готовности новой реплики")
    browser_workload = workloads(result.stdout)["browser"]
    require(browser_workload.memory_mi <= SURGE_MEMORY_MI and browser_workload.cpu_m <= SURGE_CPU_M,
            "Вторая реплика Browser превышает бюджет обновления ноды")
    browser = section(deployment, "template", "spec")
    (client,) = entries(browser, "containers")
    require(identifier(client) == "browser", "У Browser должен быть ровно один контейнер приложения")
    env = {identifier(item): item.get("value") for item in entries(client, "env")}
    require(
        browser.get("enableServiceLinks", True) is True
        and env.get("BROWSER__CDP_ENDPOINTS__CHROMIUM") == "http://$(CHROMIUM_CDP_SERVICE_HOST):9222",
        "Browser не подключается к внутреннему CDP",
    )
    policy = specs["NetworkPolicy", name]
    require(policy["podSelector"] == {"matchLabels": labels}, "Политика не охватывает Chromium")
    require(policy["policyTypes"] == ["Ingress", "Egress"], "Изоляция нужна в обоих направлениях")
    require(policy["ingress"] == [{
        "from": [{"podSelector": {"matchLabels": {"app": "browser"}}}],
        "ports": [{"protocol": "TCP", "port": 9222}],
    }], "CDP разрешён посторонним")
    rules = entries(policy, "egress")
    if mode == "direct":
        dns, web, public_ingress = rules
        require(public_ingress == {
            "to": [{
                "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "ingress"}},
                "podSelector": {"matchLabels": {
                    "app.kubernetes.io/name": "traefik",
                    "app.kubernetes.io/instance": "traefik-ingress",
                }},
            }],
            "ports": [{"protocol": "TCP", "port": 8443}],
        }, "Для локального HTTPS разрешён только публичный вход Traefik после DNAT")
        require(dns == {
            "to": [{
                "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
                "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
            }],
            "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}],
        }, "Неверный DNS")
        require(web["ports"] == [{"protocol": "TCP", "port": port} for port in (80, 443)], "Лишние порты")
        (destination,) = entries(web, "to")
        block = section(destination, "ipBlock")
        exceptions = block["except"]
        private = ("10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16")
        require(isinstance(exceptions, list) and all(cidr in exceptions for cidr in private), "Открыты внутренние сети")
    elif mode == "proxy":
        require(rules == [{
            "to": [{"ipBlock": {"cidr": "198.51.100.10/32"}}],
            "ports": [{"protocol": "TCP", "port": 8443}],
        }], "Лишние назначения в режиме прокси")
    else:
        require(not rules, "У Chromium остался выход в сеть")
    if smoke:
        _smoke(container)


class _Options(argparse.Namespace):
    chart: Path = Path()
    smoke: bool = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("chart", type=Path)
    _ = parser.add_argument("--smoke", action="store_true", help="Проверить образ в изолированной сети Docker")
    options = parser.parse_args(namespace=_Options())
    with tempfile.TemporaryDirectory() as directory:
        chart = Path(directory) / "chart"
        _ = shutil.copytree(options.chart, chart)
        check(chart, "direct", smoke=options.smoke)
        check(chart, "blocked", smoke=options.smoke)
        check(chart, "proxy", "https://user:test-credential@198.51.100.10:8443", "http://198.51.100.11:8080",
              smoke=options.smoke)
        check(chart, "proxy", invalid=True)
        for host in ("proxy.example.org", "999.1.2.3", "198.51.100.10:65536"):
            check(chart, "proxy", f"https://{host}", invalid=True)
