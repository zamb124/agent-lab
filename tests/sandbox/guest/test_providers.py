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
    assert result.suggested_argv == ["./server"]


def test_detect_rust_crate_name() -> None:
    result = detect_language({"Cargo.toml": b'[package]\nname = "myapp"\n'})
    assert result.language == "rust"
    assert result.suggested_argv == ["./myapp"]


def test_detect_java_maven() -> None:
    result = detect_language({"pom.xml": b"<project/>\n"})
    assert result.language == "java"
    assert result.suggested_argv == ["java", "-jar", "./app.jar"]


def test_detect_dotnet_csproj() -> None:
    result = detect_language({"MyApp.csproj": b"<Project/>\n"})
    assert result.language == "dotnet"
    assert result.suggested_argv == ["dotnet", "./MyApp.dll"]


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
    assert det.suggested_argv == ["dotnet", "./App.dll"]


def test_detect_dotnet_root_csproj_preferred() -> None:
    """Корневой csproj приоритетнее вложенных."""
    tree = {
        "Root.csproj": b"x",
        "src/Other/Other.csproj": b"",
    }
    det = detect_language(tree)
    assert det is not None
    assert det.suggested_argv == ["dotnet", "./Root.dll"]


@pytest.mark.parametrize(
    "spec",
    [
        'steps = [["make"]]',
        'outputs = ["bin/app"]',
        'steps = [[]]\noutputs = ["bin/app"]',
        'steps = [["   "]]\noutputs = ["bin/app"]',
        'steps = [["make"]]\noutputs = ["../app"]',
        'steps = [["make"]]\noutputs = ["a", "a"]',
        'steps = [["make"]]\noutputs = ["vendor/", "vendor/a"]',
        'steps = [["make"]]\noutputs = ["vendor//"]',
        'steps = [["make"]]\noutputs = ["a", "a/"]',
        'steps = [["make"]]\noutputs = [".linnex-task.json"]',
        'steps = [["make"]]\noutputs = ["bin/.wh.app"]',
        '[runtime]\napt = ["--invalid"]',
    ],
)
def test_reject_invalid_build_recipe(spec: str) -> None:
    with pytest.raises(ValueError):
        _ = parse_sandbox_toml(f"[build]\n{spec}".encode())


def test_native_command_and_packages_follow_the_manifest() -> None:
    detection = detect_language({
        "sandbox.toml": b"""
language = "generic"
[build]
apt = ["curl"]
[runtime]
executables = ["bin/report"]
apt = ["curl", "sed"]
[invoke]
kind = "cli"
argv = ["./bin/report"]
""",
        "bin/report": b"executable",
    })
    assert detection.suggested_argv == ["./bin/report"]
    assert detection.apt == ["curl", "sed"]
    assert detection.warnings == []


def test_project_dependencies_require_a_digest_and_size() -> None:
    with pytest.raises(ValueError, match="sha256"):
        _ = parse_sandbox_toml(b'[runtime.dependencies."file"]\nurl="https://files.pythonhosted.org/a"\nsize=42')


def test_python_lock_is_an_offline_build_step() -> None:
    recipe = b'language="python"\n[build]\nlock={file="uv.lock",roots=["jsonpatch"]}\noutputs=["vendor/"]\n[invoke]\nkind="cli"\nargv=["python3","app.py"]'
    lock = parse_sandbox_toml(recipe).build.lock
    assert lock and lock.roots == ["jsonpatch"]
    files = {"sandbox.toml": recipe}
    assert "uv.lock" in detect_language(files).warnings[0]
    assert not detect_language({**files, "uv.lock": b""}).warnings
    for invalid in (
        recipe.replace(b'"python"', b'"node"'),
        recipe.replace(b'"jsonpatch"', b''),
        recipe.replace(b'outputs=["vendor/"]', b''),
    ):
        with pytest.raises(ValueError):
            _ = parse_sandbox_toml(invalid)


@pytest.mark.parametrize(("language", "name", "manifest"), [
    ("node", "package-lock.json", "package.json"),
    ("rust", "Cargo.lock", "Cargo.toml"),
    ("ruby", "Gemfile.lock", "Gemfile"),
])
def test_project_lock_identifies_language_and_missing_files(language: str, name: str, manifest: str) -> None:
    recipe = f'[build]\nlock={{file="{name}"}}\noutputs=["app"]\n[invoke]\nkind="cli"\nargv=["./app"]'.encode()
    bare = {name: b"", manifest: b""}
    hint = detect_language(bare)
    assert any(f'build.lock.file = "{name}"' in text for text in hint.warnings)
    files = {"sandbox.toml": recipe}
    result = detect_language(files)
    assert result.language == language
    assert len(result.warnings) == 2
    assert name in result.warnings[0] and manifest in result.warnings[1]
    assert not detect_language({**files, name: b"", manifest: b""}).warnings
    with pytest.raises(ValueError, match="roots"):
        _ = parse_sandbox_toml(recipe.replace(b"}", b',roots=["test"]}'))
    with pytest.raises(ValueError, match="requires language"):
        _ = parse_sandbox_toml(b'language="python"\n' + recipe)


def test_build_output_directory() -> None:
    manifest = parse_sandbox_toml(b'[build]\nsteps = [["make"]]\noutputs = ["app", "vendor/"]')
    assert list(manifest.build.outputs) == ["app", "vendor/"]


def test_build_tool_permissions_are_bound_to_the_stage() -> None:
    recipe = b'[build]\nsteps = [["./compile"]]\noutputs = ["bin/"]\n'
    manifest = parse_sandbox_toml(recipe + b'executables = ["compile"]')
    assert manifest.build.executables == ["compile"]
    assert not manifest.runtime.executables
    with pytest.raises(ValueError, match="build.executables require build steps"):
        _ = parse_sandbox_toml(b'[build]\nexecutables = ["compile"]')
    with pytest.raises(ValueError, match="inherit permissions"):
        _ = parse_sandbox_toml(recipe + b'[runtime]\nexecutables = ["report"]')


@pytest.mark.parametrize(("marker", "hint"), [
    ("requirements.txt", "uv.lock"),
    ("package.json", "package-lock.json"),
    ("Gemfile", "Gemfile.lock"),
    ("Cargo.toml", "Cargo.lock"),
    ("go.mod", "build.dependencies"),
    ("pom.xml", "build.dependencies"),
    ("composer.json", "build.dependencies"),
    ("app.csproj", "build.dependencies"),
])
def test_import_distinguishes_language_detection_from_installation(marker: str, hint: str) -> None:
    files = {marker: b""}
    detected = detect_language(files)
    assert any(marker in warning and hint in warning for warning in detected.warnings)
    files["sandbox.toml"] = b'[build]\nsteps=[["./build"]]\noutputs=["app"]\n[invoke]\nargv=["./app"]'
    assert not detect_language(files).warnings
