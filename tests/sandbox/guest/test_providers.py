"""Детект языка и sandbox.toml провайдеров code_agent — pure-функции без инфраструктуры."""

from __future__ import annotations

import pytest

from core.sandbox.guest.models import GuestLanguage
from core.sandbox.guest.providers import detect_language, parse_sandbox_toml


def test_detect_python_main_py() -> None:
    result = detect_language({"main.py": b"print(1)\n", "requirements.txt": b"httpx\n"})
    assert result.language == "python"
    assert result.suggested_argv == ["python", "main.py"]
    assert any("requirements.txt" in item for item in result.evidence)


def test_detect_node_scripts_start() -> None:
    result = detect_language(
        {"package.json": b'{"scripts": {"start": "node server.js"}}', "server.js": b"x\n"}
    )
    assert result.language == "node"
    assert result.suggested_argv == ["npm", "start"]


def test_detect_node_main_field() -> None:
    result = detect_language({"package.json": b'{"main": "index.js"}', "index.js": b"x\n"})
    assert result.suggested_argv == ["node", "index.js"]


def test_detect_go_cmd_single() -> None:
    result = detect_language({"go.mod": b"module x\n", "cmd/worker/main.go": b"package main\n"})
    assert result.language == "go"
    assert result.suggested_argv == ["/app/server"]


def test_detect_rust_crate_name() -> None:
    result = detect_language({"Cargo.toml": b'[package]\nname = "myapp"\n'})
    assert result.language == "rust"
    assert result.suggested_argv == ["/app/myapp"]


def test_detect_java_maven() -> None:
    result = detect_language({"pom.xml": b"<project/>\n"})
    assert result.language == "java"
    assert result.suggested_argv == ["java", "-jar", "/app/app.jar"]


def test_detect_dotnet_csproj() -> None:
    result = detect_language({"MyApp.csproj": b"<Project/>\n"})
    assert result.language == "dotnet"
    assert result.suggested_argv == ["dotnet", "/app/MyApp.dll"]


def test_detect_php() -> None:
    result = detect_language({"composer.json": b"{}\n", "main.php": b"<?php\n"})
    assert result.language == "php"
    assert result.suggested_argv == ["php", "main.php"]


def test_detect_ruby() -> None:
    result = detect_language({"Gemfile": b"source 'x'\n", "main.rb": b"puts 1\n"})
    assert result.language == "ruby"
    assert result.suggested_argv == ["ruby", "main.rb"]


def test_detect_python_wins_over_node() -> None:
    result = detect_language({"requirements.txt": b"x\n", "package.json": b"{}\n", "main.py": b"y\n"})
    assert result.language == "python"
    assert any("ignored" in item for item in result.evidence)


def test_detect_no_markers_raises() -> None:
    with pytest.raises(ValueError, match="cannot detect"):
        _ = detect_language({"readme.md": b"hi\n"})


def test_detect_sandbox_toml_generic_pin() -> None:
    result = detect_language(
        {
            "sandbox.toml": b'language = "generic"\n[invoke]\nargv = ["/bin/sh", "run.sh"]\n',
            "run.sh": b"echo hi\n",
        }
    )
    assert result.language == "generic"
    assert result.suggested_argv == ["/bin/sh", "run.sh"]


def test_detect_sandbox_toml_apt_merged() -> None:
    result = detect_language(
        {
            "main.py": b"print(1)\n",
            "requirements.txt": b"httpx\n",
            "sandbox.toml": b'[build]\napt = ["ffmpeg", "curl"]\n',
        }
    )
    assert result.language == "python"
    assert result.apt == ["ffmpeg", "curl"]


def test_detect_sandbox_toml_argv_override() -> None:
    result = detect_language(
        {
            "main.py": b"print(1)\n",
            "requirements.txt": b"httpx\n",
            "sandbox.toml": b'[invoke]\nargv = ["python", "main.py", "--serve"]\n',
        }
    )
    assert result.suggested_argv == ["python", "main.py", "--serve"]
    assert any("override" in item for item in result.evidence)


def test_sandbox_toml_rejects_unknown_keys() -> None:
    with pytest.raises(ValueError, match="unknown keys"):
        _ = parse_sandbox_toml(b'language = "python"\nevil = 1\n')


def test_sandbox_toml_rejects_bad_apt_name() -> None:
    with pytest.raises(ValueError, match="invalid apt package"):
        _ = parse_sandbox_toml(b'[build]\napt = ["curl; rm -rf /"]\n')


def test_sandbox_toml_a2a_requires_listen_port() -> None:
    with pytest.raises(ValueError, match="listen_port is required"):
        _ = parse_sandbox_toml(b'[invoke]\nkind = "a2a"\nargv = ["python", "server.py"]\n')


def test_sandbox_toml_rejects_empty_argv() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        _ = parse_sandbox_toml(b'[invoke]\nargv = []\n')


def test_sandbox_toml_valid_a2a() -> None:
    manifest = parse_sandbox_toml(
        b'[invoke]\nkind = "a2a"\nargv = ["python", "server.py"]\nlisten_port = 9000\n'
    )
    assert manifest.invoke.listen_port == 9000


def test_detect_ruby_gem_bin_executable() -> None:
    tree = {
        "Gemfile": b"source 'https://rubygems.org'\n",
        "bin/github-markup": b"#!/usr/bin/env ruby\nrequire 'github/markup'\n",
    }
    result = detect_language(tree)
    assert result.language == "ruby"
    assert result.suggested_argv == ["ruby", "bin/github-markup"]


def test_detect_ruby_multiple_executables_warns() -> None:
    tree = {
        "Gemfile": b"source 'https://rubygems.org'\n",
        "exe/one": b"#!/usr/bin/env ruby\n",
        "exe/two": b"#!/usr/bin/env ruby\n",
    }
    result = detect_language(tree)
    assert result.language == "ruby"
    assert result.suggested_argv == []
    assert any("несколько" in warning for warning in result.warnings)


def test_detect_ruby_bin_non_ruby_ignored() -> None:
    tree = {
        "Gemfile": b"source 'https://rubygems.org'\n",
        "bin/setup": b"#!/bin/bash\necho dev\n",
    }
    result = detect_language(tree)
    assert result.language == "ruby"
    assert result.suggested_argv == []


def test_detect_php_composer_bin() -> None:
    tree = {
        "composer.json": b'{"name": "acme/tool", "bin": ["bin/acme-tool"]}',
        "bin/acme-tool": b"#!/usr/bin/env php\n<?php\n",
    }
    result = detect_language(tree)
    assert result.language == "php"
    assert result.suggested_argv == ["php", "bin/acme-tool"]
    assert any("composer.json bin" in item for item in result.evidence)


def test_detect_php_shebang_fallback() -> None:
    tree = {
        "composer.json": b'{"name": "acme/tool"}',
        "bin/tool": b"#!/usr/bin/env php\n<?php\n",
    }
    result = detect_language(tree)
    assert result.language == "php"
    assert result.suggested_argv == ["php", "bin/tool"]


def test_detect_dotnet_nested_csproj() -> None:
    """dotnet nested: sln в корне, csproj в src/<Project>/ — реальная конвенция."""
    tree = {
        "App.sln": b"x",
        "src/App/App.csproj": b"",
        "src/App/Program.cs": b"",
    }
    det = detect_language(tree)
    assert det is not None
    assert det.language == GuestLanguage.DOTNET
    assert det.suggested_argv == ["dotnet", "/app/App.dll"]


def test_detect_dotnet_root_csproj_preferred() -> None:
    """Корневой csproj приоритетнее вложенных."""
    tree = {
        "Root.csproj": b"x",
        "src/Other/Other.csproj": b"",
    }
    det = detect_language(tree)
    assert det is not None
    assert det.suggested_argv == ["dotnet", "/app/Root.dll"]


@pytest.mark.parametrize(
    "spec",
    [
        'steps = [["make"]]',
        'outputs = ["bin/app"]',
        'steps = [[]]\noutputs = ["bin/app"]',
        'steps = [["   "]]\noutputs = ["bin/app"]',
        'steps = [["make"]]\noutputs = ["../app"]',
        'steps = [["make"]]\noutputs = ["a", "a"]',
        'steps = [["make"]]\noutputs = [".linnex-task.json"]',
        'steps = [["make"]]\noutputs = ["bin/.wh.app"]',
        '[runtime]\napt = ["--invalid"]',
    ],
)
def test_reject_invalid_build_recipe(spec: str) -> None:
    with pytest.raises(ValueError):
        _ = parse_sandbox_toml(f"[build]\n{spec}".encode())
