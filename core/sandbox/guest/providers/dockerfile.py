"""Генерация multi-stage Dockerfile гостя code_agent по провайдеру языка.

Layout build context: ``Dockerfile``, ``shim`` (статический Go-бинарь), ``src/`` (дерево).
Инварианты: manifest-first копирование (слой зависимостей кэшируется независимо от правок
кода), BuildKit cache mounts для dep-manager'ов, apt-пакеты из sandbox.toml одним слоем,
ENTRYPOINT — shim. Пользовательский Dockerfile платформа не принимает: генерирует только здесь.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping

from pydantic import BaseModel, Field

from core.sandbox.guest.models import GuestLanguage

_SHIM_COPY = "COPY shim /guest/shim"
_ENTRYPOINT = 'ENTRYPOINT ["/guest/shim"]'
_APT_INSTALL = (
    "RUN apt-get update && apt-get install -y --no-install-recommends {packages} "
    "&& rm -rf /var/lib/apt/lists/*"
)

_PYTHON_BASE = "python:3.14-slim"
_UV_IMAGE = "ghcr.io/astral-sh/uv:latest"
_NODE_BASE = "node:26-bookworm-slim"
_GO_BUILDER = "golang:1.27-trixie"
_RUST_BUILDER = "rust:1-slim-trixie"
_JAVA_BUILDER = "maven:3-eclipse-temurin-21"
_JAVA_RUNTIME = "eclipse-temurin:21-jre"
_RUBY_BASE = "ruby:3.4-slim"
_PHP_BASE = "php:8-cli"
_COMPOSER_IMAGE = "composer:2"
_GENERIC_BASE = "debian:trixie-slim"
_RUNTIME_SLIM = "debian:trixie-slim"

_APT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.\-:]*$")


class _CargoPackage(BaseModel):
    name: str = ""


class _CargoToml(BaseModel):
    package: _CargoPackage = Field(default_factory=_CargoPackage)


def guest_dockerfile(
    language: GuestLanguage,
    tree: Mapping[str, bytes],
    *,
    apt: list[str] | None = None,
    base_registry: str = "",
) -> str:
    """Dockerfile гостя. ``tree`` — фактическое содержимое исходников (факты, не предложения)."""
    resolved = GuestLanguage(language)
    apt = _validate_apt(apt or [])
    builders = {
        GuestLanguage.PYTHON: _python_dockerfile,
        GuestLanguage.NODE: _node_dockerfile,
        GuestLanguage.GO: _go_dockerfile,
        GuestLanguage.RUST: _rust_dockerfile,
        GuestLanguage.JAVA: _java_dockerfile,
        GuestLanguage.RUBY: _ruby_dockerfile,
        GuestLanguage.PHP: _php_dockerfile,
        GuestLanguage.DOTNET: _dotnet_dockerfile,
        GuestLanguage.GENERIC: _generic_dockerfile,
    }
    lines = builders[resolved](tree, apt, base_registry)
    return "\n".join(lines) + "\n"


def _validate_apt(apt: list[str]) -> list[str]:
    for package in apt:
        if _APT_NAME_RE.fullmatch(package) is None:
            raise ValueError(f"invalid apt package name for guest image: {package!r}")
    return apt


def _img(registry: str, canonical: str) -> str:
    """Библиотечный docker.io образ через mirror-prefix, если задан (``library/…`` или полный путь)."""
    if registry.strip() == "":
        return canonical
    if "/" in canonical or canonical.startswith("mcr."):
        return canonical
    return f"{registry.strip().rstrip('/')}/{canonical}"


def _apt_layer(apt: list[str]) -> list[str]:
    if not apt:
        return []
    return [_APT_INSTALL.format(packages=" ".join(sorted(apt)))]


def _copy_lines(tree: Mapping[str, bytes], names: list[str]) -> list[str]:
    """COPY существующих в дереве файлов. Wildcard не используется: промах wildcard — ошибка сборки."""
    lines: list[str] = []
    for name in names:
        if name in tree:
            lines.append(f"COPY src/{name} /src/{name}")
    return lines


def _python_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    has_pyproject = "pyproject.toml" in tree
    lines = [f"FROM {_img(registry, _PYTHON_BASE)}"]
    if has_pyproject:
        lines.extend([f"COPY --from={_UV_IMAGE} /uv /uvx /bin/", "ENV UV_PYTHON_DOWNLOADS=0"])
    lines.extend([*_apt_layer(apt), _SHIM_COPY, "WORKDIR /src"])
    manifest_names = [
        "pyproject.toml",
        "uv.lock",
        "requirements.txt",
        "requirements.in",
        "poetry.lock",
        "pipfile.lock",
    ]
    lines.extend(_copy_lines(tree, manifest_names))
    has_uv_lock = "uv.lock" in tree
    has_requirements = "requirements.txt" in tree
    if has_pyproject and has_uv_lock:
        lines.append(
            "RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project"
        )
    elif has_pyproject:
        lines.append(
            "RUN --mount=type=cache,target=/root/.cache/uv uv sync --no-dev --no-install-project"
        )
    elif has_requirements:
        lines.append(
            "RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt"
        )
    lines.append("COPY src /src")
    if has_pyproject:
        sync_cmd = "uv sync --frozen --no-dev" if has_uv_lock else "uv sync --no-dev"
        lines.append(f"RUN --mount=type=cache,target=/root/.cache/uv {sync_cmd}")
        lines.append('ENV PATH="/src/.venv/bin:$PATH"')
    lines.append(_ENTRYPOINT)
    return lines


def _node_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    lines = [
        f"FROM {_img(registry, _NODE_BASE)}",
        *_apt_layer(apt),
        _SHIM_COPY,
        "WORKDIR /src",
    ]
    # Workspaces-монорепо: менеджеру нужны package.json всех пакетов до install,
    # иначе структура workspaces не резолвится и даже in-sync lockfile падает.
    # Потолок — защита от гигантских монорепо (как csproj у dotnet).
    manifest_paths = sorted(
        path for path in tree if path.endswith("package.json") and "node_modules/" not in path
    )[:64]
    lines.extend(
        _copy_lines(
            tree,
            [
                *manifest_paths,
                "package-lock.json",
                "npm-shrinkwrap.json",
                "yarn.lock",
                "pnpm-lock.yaml",
                ".yarnrc.yml",
            ],
        )
    )
    if "package.json" in tree:
        if "package-lock.json" in tree or "npm-shrinkwrap.json" in tree:
            lines.append("RUN --mount=type=cache,target=/root/.npm npm ci --omit=dev")
        elif "yarn.lock" in tree:
            # Современные node-образы не несут ни yarn, ни corepack (unbundled
            # из node 25+) — менеджер ставится явно из npm. Dev-зависимости
            # не выкидываем: argv вида npx tsx/ts-node требует тулчейн.
            if ".yarnrc.yml" in tree:
                # yarn berry: версию проекта читает corepack из .yarnrc.yml.
                lines.append(
                    "RUN npm install --global corepack && corepack enable && yarn install"
                )
            else:
                # lockfile v1 — формат yarn classic 1.x.
                lines.append(
                    "RUN npm install --global yarn@1.22.22 && yarn install"
                )
        elif "pnpm-lock.yaml" in tree:
            lines.append(
                "RUN npm install --global pnpm && pnpm install"
            )
        else:
            lines.append("RUN --mount=type=cache,target=/root/.npm npm install --omit=dev")
    lines.append("COPY src /src")
    lines.append(_ENTRYPOINT)
    return lines


def _go_build_target(tree: Mapping[str, bytes]) -> str:
    cmd_dirs = sorted(
        {path.split("/")[1] for path in tree if path.startswith("cmd/") and path.count("/") >= 2}
    )
    if cmd_dirs:
        return f"./cmd/{cmd_dirs[0]}"
    return "."


def _go_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    target = _go_build_target(tree)
    lines = [
        f"FROM {_img(registry, _GO_BUILDER)} AS build",
        "WORKDIR /src",
    ]
    lines.extend(_copy_lines(tree, ["go.mod", "go.sum"]))
    if "go.mod" in tree:
        lines.append("RUN --mount=type=cache,target=/go/pkg/mod go mod download")
    lines.extend(
        [
            "COPY src /src",
            "RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build "
            + f"CGO_ENABLED=0 go build -trimpath -o /out/server {target}",
            f"FROM {_img(registry, _RUNTIME_SLIM)}",
            *_apt_layer([*apt, "ca-certificates"]),
            _SHIM_COPY,
            "COPY --from=build /out/server /app/server",
            "COPY src /src",
            "WORKDIR /src",
            _ENTRYPOINT,
        ]
    )
    return lines


def _rust_crate_name(tree: Mapping[str, bytes]) -> str:
    raw = tree.get("Cargo.toml")
    if raw is None:
        return "app"
    try:
        parsed = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return "app"
    try:
        validated = _CargoToml.model_validate(parsed)
    except ValueError:
        return "app"
    if validated.package.name.strip() == "":
        return "app"
    return validated.package.name


def _rust_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    name = _rust_crate_name(tree)
    lines = [
        f"FROM {_img(registry, _RUST_BUILDER)} AS build",
        "WORKDIR /src",
    ]
    lines.extend(_copy_lines(tree, ["Cargo.toml", "Cargo.lock"]))
    # Бинарь копируется по имени crate: cargo кладёт его в target/release/<name>.
    lines.extend(
        [
            "COPY src /src",
            "RUN --mount=type=cache,target=/usr/local/cargo/registry --mount=type=cache,target=/src/target "
            + f"cargo build --release && cp target/release/{name} /out-binary",
            f"FROM {_img(registry, _RUNTIME_SLIM)}",
            *_apt_layer([*apt, "ca-certificates"]),
            _SHIM_COPY,
            "COPY --from=build /out-binary /app/" + name,
            "COPY src /src",
            "WORKDIR /src",
            _ENTRYPOINT,
        ]
    )
    return lines


def _java_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    lines = [
        f"FROM {_img(registry, _JAVA_BUILDER)} AS build",
        "WORKDIR /src",
    ]
    lines.extend(_copy_lines(tree, ["pom.xml"]))
    if "pom.xml" in tree:
        lines.append("RUN --mount=type=cache,target=/root/.m2 mvn -q -B dependency:go-offline || true")
    lines.extend(
        [
            "COPY src /src",
            # Multi-module maven кладёт jar в <module>/target: ищем рекурсивно.
            # Библиотека без runnable jar — не ошибка сборки: argv пользователя
            # всё равно определяет, что запускать (detection честно warning'ит).
            "RUN --mount=type=cache,target=/root/.m2 mvn -q -B package -DskipTests "
            + "&& mkdir -p /out "
            + "&& (cp \"$(find /src -path '*/target/*.jar' -not -name '*sources*' -not -name '*javadoc*' -not -name '*tests*' | head -1)\" /out/app.jar 2>/dev/null || true)",
            f"FROM {_img(registry, _JAVA_RUNTIME)}",
            *_apt_layer(apt),
            _SHIM_COPY,
            "COPY --from=build /out/ /app/",
            "COPY src /src",
            "WORKDIR /src",
            _ENTRYPOINT,
        ]
    )
    return lines


def _ruby_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    if "Gemfile" not in tree:
        return [
            f"FROM {_img(registry, _RUBY_BASE)}",
            *_apt_layer(apt),
            _SHIM_COPY,
            "WORKDIR /src",
            "COPY src /src",
            _ENTRYPOINT,
        ]
    # Gemfile: multi-stage. Native-гемы (redcarpet, nokogiri, pg) компилируются
    # make/gcc — тулчейн только в builder, runtime остаётся slim. git нужен и
    # gemspec-директиве (`git ls-files`), и git-источникам гемов.
    # Gem-разработка (gemspec в корне): gemspec читает lib/ — deps-слой
    # невозможен без всего дерева, копируем сразу целиком.
    gem_style = any("/" not in path and path.endswith(".gemspec") for path in tree)
    lines = [
        f"FROM {_img(registry, _RUBY_BASE)} AS build",
        # libyaml-dev — psych (transitive почти везде через rdoc); libssl/zlib —
        # частые native-зависимости. Builder выбрасывается, вес не важен.
        _APT_INSTALL.format(packages="build-essential git libyaml-dev libssl-dev zlib1g-dev"),
        'ENV BUNDLE_WITHOUT="development test"',
        "WORKDIR /src",
    ]
    if gem_style:
        lines.append("COPY src /src")
    else:
        lines.extend(_copy_lines(tree, ["Gemfile", "Gemfile.lock"]))
    lines.append("RUN bundle install")
    lines.extend(
        [
            f"FROM {_img(registry, _RUBY_BASE)}",
            'ENV BUNDLE_WITHOUT="development test"',
            *_apt_layer(apt),
            _SHIM_COPY,
            "COPY --from=build /usr/local/bundle /usr/local/bundle",
            "COPY src /src",
            "WORKDIR /src",
            _ENTRYPOINT,
        ]
    )
    return lines


def _php_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    lines = [
        f"FROM {_img(registry, _PHP_BASE)}",
        f"COPY --from={_COMPOSER_IMAGE} /usr/bin/composer /usr/bin/composer",
        *_apt_layer(apt),
        _SHIM_COPY,
        "WORKDIR /src",
    ]
    lines.extend(_copy_lines(tree, ["composer.json", "composer.lock"]))
    if "composer.json" in tree:
        lines.append("RUN composer install --no-dev --no-interaction")
    lines.append("COPY src /src")
    lines.append(_ENTRYPOINT)
    return lines


def _dotnet_project(tree: Mapping[str, bytes]) -> str | None:
    # Конвенция реальных .NET-репозиториев: sln в корне, csproj в src/<Project>/.
    # Publish требует executable-проект, не библиотеку: сначала csproj с явным
    # <OutputType>Exe</OutputType>, затем совпадение имени со sln, затем
    # не-test shallowest — иначе в репо вида App + App.Core выбиралась библиотека.
    projects = sorted(
        (path for path in tree if path.endswith(".csproj")),
        key=lambda path: (0 if "/" not in path else 1, path.count("/"), path),
    )
    if not projects:
        return None
    non_test = [path for path in projects if not re.search(r"(?i)(test|spec)", path)]
    candidates = non_test or projects

    def _is_exe(path: str) -> bool:
        body = tree.get(path, b"").decode("utf-8", errors="replace")
        return re.search(r"<OutputType>\s*(Exe|WinExe)\s*</OutputType>", body) is not None

    exe = [path for path in candidates if _is_exe(path)]
    if exe:
        return exe[0]
    sln_names = {
        path[: -len(".sln")].rsplit("/", 1)[-1]
        for path in tree
        if path.endswith(".sln")
    }
    for path in candidates:
        stem = path[: -len(".csproj")].rsplit("/", 1)[-1]
        if stem in sln_names:
            return path
    return candidates[0]


def _dotnet_sdk_tag(tree: Mapping[str, bytes]) -> str:
    # <TargetFramework>net10.0</TargetFramework> диктует версию SDK-образа:
    # sdk:9.0 не собирает net10 (NETSDK1045). Без парсинга — LTS 8.0, собирающий
    # всё вплоть до net8; большинство репо несут явный таргет.
    for path in sorted(tree):
        if not path.endswith(".csproj"):
            continue
        body = tree.get(path, b"").decode("utf-8", errors="replace")
        match = re.search(r"<TargetFrameworks?>\s*(net(?:coreapp)?)(\d+)\.", body)
        if match is not None:
            return f"{match.group(2)}.0"
    return "8.0"


def _dotnet_dockerfile(
    tree: Mapping[str, bytes], apt: list[str], _registry: str
) -> list[str]:
    project = _dotnet_project(tree)
    tag = _dotnet_sdk_tag(tree)
    lines = [
        f"FROM mcr.microsoft.com/dotnet/sdk:{tag} AS build",
        "WORKDIR /src",
    ]
    if project is not None:
        # Restore-слой: project references тянут чужие csproj — копируем все
        # (и sln), иначе restore multi-project репо падает. Потолок — защита
        # от монорепо с сотнями проектов: там restore-слой просто пропускаем.
        manifest_paths = sorted(
            path for path in tree if path.endswith((".csproj", ".sln"))
        )[:64]
        lines.extend(_copy_lines(tree, manifest_paths))
        lines.append(f"RUN dotnet restore {project}")
    lines.extend(
        [
            "COPY src /src",
            f"RUN dotnet publish {project} -c Release -o /out --no-restore" if project is not None else "RUN dotnet publish -c Release -o /out",
            f"FROM mcr.microsoft.com/dotnet/runtime:{tag}",
            *_apt_layer(apt),
            _SHIM_COPY,
            "COPY --from=build /out /app",
            "COPY src /src",
            "WORKDIR /src",
            _ENTRYPOINT,
        ]
    )
    return lines


def _generic_dockerfile(
    _tree: Mapping[str, bytes], apt: list[str], registry: str
) -> list[str]:
    return [
        f"FROM {_img(registry, _GENERIC_BASE)}",
        *_apt_layer(apt),
        _SHIM_COPY,
        "COPY src /src",
        "WORKDIR /src",
        _ENTRYPOINT,
    ]
