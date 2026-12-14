from __future__ import annotations

from apps.sandbox.guest.services.slots import docker_file
from core.sandbox.guest.models import GuestLanguage


def test_docker_file_python_uv_lock_uses_frozen_sync_and_venv_path() -> None:
    dockerfile = docker_file(
        GuestLanguage.PYTHON,
        {
            "pyproject.toml": b"[project]\nname = 'demo'\n",
            "uv.lock": b"version = 1\n",
            "main.py": b"print(1)\n",
        },
    )
    assert "COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/" in dockerfile
    assert "ENV UV_PYTHON_DOWNLOADS=0" in dockerfile
    assert "uv sync --frozen --no-dev --no-install-project" in dockerfile
    assert "uv sync --frozen --no-dev" in dockerfile
    assert "--mount=type=cache,target=/root/.cache/uv" in dockerfile
    assert 'ENV PATH="/src/.venv/bin:$PATH"' in dockerfile
    assert "pip install" not in dockerfile


def test_docker_file_python_pyproject_without_lock() -> None:
    dockerfile = docker_file(
        GuestLanguage.PYTHON,
        {"pyproject.toml": b"[project]\nname = 'demo'\n", "main.py": b"print(1)\n"},
    )
    assert "uv sync --no-dev --no-install-project" in dockerfile
    assert "--frozen" not in dockerfile
    assert 'ENV PATH="/src/.venv/bin:$PATH"' in dockerfile


def test_docker_file_python_requirements() -> None:
    dockerfile = docker_file(
        GuestLanguage.PYTHON,
        {"requirements.txt": b"requests==2.32.0\n", "main.py": b"print(1)\n"},
    )
    assert "pip install -r requirements.txt" in dockerfile
    assert "uv sync" not in dockerfile
    assert "COPY --from=" not in dockerfile


def test_docker_file_python_stdlib_has_no_install() -> None:
    dockerfile = docker_file(GuestLanguage.PYTHON, {"main.py": b"print(1)\n"})
    assert "uv sync" not in dockerfile
    assert "COPY --from=" not in dockerfile
    assert "pip install" not in dockerfile
    assert "ENTRYPOINT" in dockerfile


def test_docker_file_manifest_first_copy_before_source() -> None:
    dockerfile = docker_file(
        GuestLanguage.PYTHON,
        {
            "pyproject.toml": b"[project]\nname = 'demo'\n",
            "uv.lock": b"version = 1\n",
            "main.py": b"print(1)\n",
        },
    )
    manifest_copy = dockerfile.index("COPY src/pyproject.toml /src/pyproject.toml")
    full_copy = dockerfile.index("COPY src /src")
    first_sync = dockerfile.index("uv sync --frozen --no-dev --no-install-project")
    assert manifest_copy < first_sync < full_copy


def test_docker_file_shim_binary_entrypoint() -> None:
    dockerfile = docker_file(GuestLanguage.PYTHON, {"main.py": b"print(1)\n"})
    assert "COPY shim /guest/shim" in dockerfile
    assert 'ENTRYPOINT ["/guest/shim"]' in dockerfile
    assert "pid1" not in dockerfile
    assert "python3" not in dockerfile.split("ENTRYPOINT")[1]


def test_docker_file_node_lock_uses_npm_ci() -> None:
    dockerfile = docker_file(
        GuestLanguage.NODE,
        {
            "package.json": b'{"name":"demo"}\n',
            "package-lock.json": b'{"lockfileVersion": 3}\n',
            "main.js": b"console.log(1)\n",
        },
    )
    assert "npm ci --omit=dev" in dockerfile
    assert "npm install" not in dockerfile
    assert "node:26-bookworm-slim" in dockerfile
    assert "apt-get install" not in dockerfile


def test_docker_file_node_without_lock_uses_npm_install() -> None:
    dockerfile = docker_file(
        GuestLanguage.NODE,
        {"package.json": b'{"name":"demo"}\n', "main.js": b"console.log(1)\n"},
    )
    assert "npm install --omit=dev" in dockerfile


def test_docker_file_go_multi_stage() -> None:
    dockerfile = docker_file(
        GuestLanguage.GO,
        {"go.mod": b"module demo\n", "go.sum": b"x\n", "cmd/worker/main.go": b"package main\n"},
    )
    assert "FROM golang:1.27-trixie AS build" in dockerfile
    assert "FROM debian:trixie-slim" in dockerfile
    assert "go build -trimpath -o /out/server ./cmd/worker" in dockerfile
    assert "COPY --from=build /out/server /app/server" in dockerfile
    assert "ca-certificates" in dockerfile
    assert "--mount=type=cache,target=/go/pkg/mod" in dockerfile


def test_docker_file_rust_multi_stage_crate_name() -> None:
    dockerfile = docker_file(
        GuestLanguage.RUST,
        {"Cargo.toml": b'[package]\nname = "myapp"\n', "src/main.rs": b"fn main() {}\n"},
    )
    assert "AS build" in dockerfile
    assert "cargo build --release" in dockerfile
    assert "cp target/release/myapp /out-binary" in dockerfile
    assert "COPY --from=build /out-binary /app/myapp" in dockerfile


def test_docker_file_generic_with_apt() -> None:
    dockerfile = docker_file(
        GuestLanguage.GENERIC,
        {"run.sh": b"echo hi\n"},
        apt=["curl", "jq"],
    )
    assert "FROM debian:trixie-slim" in dockerfile
    assert "apt-get install -y --no-install-recommends curl jq" in dockerfile


def test_docker_file_base_registry_prefix() -> None:
    dockerfile = docker_file(
        GuestLanguage.PYTHON,
        {"main.py": b"print(1)\n"},
        base_registry="linnex.cr.cloud.ru/library",
    )
    assert "FROM linnex.cr.cloud.ru/library/python:3.14-slim" in dockerfile
    assert "ghcr.io/" not in dockerfile


def test_docker_file_apt_rejects_invalid_names() -> None:
    import pytest

    with pytest.raises(ValueError, match="invalid apt package"):
        _ = docker_file(GuestLanguage.GENERIC, {"run.sh": b"x\n"}, apt=["curl;rm -rf /"])


def test_docker_file_java_multi_module_jar_discovery() -> None:
    dockerfile = docker_file(
        GuestLanguage.JAVA,
        {"pom.xml": b"<project/>\n", "src/Main.java": b"class Main {}\n"},
    )
    # Multi-module maven кладёт jar в <module>/target — рекурсивный find,
    # а библиотека без runnable jar не должна валить сборку.
    assert "find /src -path '*/target/*.jar'" in dockerfile
    assert "|| true" in dockerfile
    assert "COPY --from=build /out/ /app/" in dockerfile


def test_docker_file_ruby_gemspec_style_copies_tree_before_bundle() -> None:
    dockerfile = docker_file(
        GuestLanguage.RUBY,
        {
            "Gemfile": b"source 'https://rubygems.org'\ngemspec\n",
            "markup.gemspec": b"Gem::Specification.new\n",
            "lib/markup.rb": b"module Markup\nend\n",
        },
    )
    # Gem-разработка: gemspec читает lib/ — deps-слой невозможен, дерево
    # копируется до bundle install.
    copy_idx = dockerfile.index("COPY src /src")
    bundle_idx = dockerfile.index("bundle install")
    assert copy_idx < bundle_idx


def test_docker_file_ruby_plain_gemfile_keeps_deps_layer() -> None:
    dockerfile = docker_file(
        GuestLanguage.RUBY,
        {
            "Gemfile": b"source 'https://rubygems.org'\ngem 'rack'\n",
            "main.rb": b"puts 1\n",
        },
    )
    gemfile_idx = dockerfile.index("COPY src/Gemfile /src/Gemfile")
    bundle_idx = dockerfile.index("bundle install")
    tree_idx = dockerfile.index("COPY src /src")
    assert gemfile_idx < bundle_idx < tree_idx


def test_docker_file_node_yarn_classic_lock() -> None:
    dockerfile = docker_file(
        GuestLanguage.NODE,
        {
            "package.json": b'{"name":"demo"}\n',
            "yarn.lock": b"# yarn lockfile v1\n",
            "main.js": b"console.log(1)\n",
        },
    )
    assert "npm install --global yarn@1.22.22 && yarn install" in dockerfile
    assert "npm ci" not in dockerfile
    assert "corepack" not in dockerfile


def test_docker_file_node_yarn_berry_uses_corepack() -> None:
    dockerfile = docker_file(
        GuestLanguage.NODE,
        {
            "package.json": b'{"name":"demo"}\n',
            "yarn.lock": b"__metadata:\n  version: 8\n",
            ".yarnrc.yml": b"yarnPath: .yarn/releases/yarn-4.0.0.cjs\n",
            "main.js": b"console.log(1)\n",
        },
    )
    assert "corepack enable && yarn install" in dockerfile
    assert "npm install --global corepack" in dockerfile
    assert "COPY src/.yarnrc.yml" in dockerfile


def test_docker_file_node_pnpm_lock_uses_corepack() -> None:
    dockerfile = docker_file(
        GuestLanguage.NODE,
        {
            "package.json": b'{"name":"demo"}\n',
            "pnpm-lock.yaml": b"lockfileVersion: '9.0'\n",
            "main.js": b"console.log(1)\n",
        },
    )
    assert "npm install --global pnpm && pnpm install" in dockerfile


def test_docker_file_node_workspaces_copies_nested_package_json() -> None:
    dockerfile = docker_file(
        GuestLanguage.NODE,
        {
            "package.json": b'{"name":"root","workspaces":["backend"]}\n',
            "backend/package.json": b'{"name":"backend"}\n',
            "yarn.lock": b"# yarn lockfile v1\n",
            "backend/index.ts": b"console.log(1)\n",
        },
    )
    assert "COPY src/backend/package.json /src/backend/package.json" in dockerfile
    copy_idx = dockerfile.index("COPY src/backend/package.json")
    install_idx = dockerfile.index("yarn install")
    assert copy_idx < install_idx, "workspace manifests must copy before install"


def test_docker_file_dotnet_nested_csproj_copies_all_projects() -> None:
    dockerfile = docker_file(
        GuestLanguage.DOTNET,
        {
            "DotNetOutdated.sln": b"sln\n",
            "src/DotNetOutdated/DotNetOutdated.csproj": b"<Project/>\n",
            "src/DotNetOutdated.Core/DotNetOutdated.Core.csproj": b"<Project/>\n",
        },
    )
    assert "COPY src/src/DotNetOutdated/DotNetOutdated.csproj" in dockerfile
    assert "src/DotNetOutdated.Core/DotNetOutdated.Core.csproj" in dockerfile
    assert "dotnet publish src/DotNetOutdated/DotNetOutdated.csproj" in dockerfile
