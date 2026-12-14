"""Программа SDK однозначно определяется исходником, точкой входа и методами манифеста."""

import pytest

from apps.flows.src.code_templates import curated_example_templates, starter_template_code
from apps.sandbox.services.sdk import function_project
from apps.sandbox.services.syntax import select_function
from core.capabilities import CapabilityDefinition, CapabilityLanguage, CapabilityManifest
from core.sandbox.guest.providers.toml import parse_sandbox_toml


def _method(name: str) -> CapabilityDefinition:
    return CapabilityDefinition(name=name, title=name, description=name)


@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "go", "csharp"])
def test_function_snapshot(language: CapabilityLanguage) -> None:
    code = starter_template_code(language)
    methods = [_method("http.get"), _method("flow_state.set_nested")]
    manifest = CapabilityManifest(version="test", capabilities=methods)
    files = function_project(language, code, "run", manifest)
    invoke = parse_sandbox_toml(files["sandbox.toml"]).invoke
    assert invoke.kind == "cli"
    assert invoke.input == "stdin_json" and invoke.output == "json"
    manifest.capabilities.reverse()
    assert function_project(language, code, "run", manifest) == files
    assert function_project(language, code, None, manifest) == files
    with pytest.raises(ValueError, match="unique function"):
        _ = function_project(language, code, "other", manifest)
    manifest.capabilities.pop()
    assert function_project(language, code, "run", manifest) != files
    for example in curated_example_templates(language):
        assert select_function(language, example.code, None) == "run"
        assert function_project(language, example.code, None, manifest) != files


def test_ambiguous_sdk_is_rejected() -> None:
    first = _method("flow_state.read")
    second = _method("state.read")
    second.sdk_namespace = "flow_state"
    manifest = CapabilityManifest(version="test", capabilities=[first, second])
    with pytest.raises(ValueError, match="duplicate SDK method"):
        _ = function_project("python", "def run(args, state): pass", "run", manifest)


@pytest.mark.parametrize("entrypoint", ["", "run()", "run;", "1run", "run\n"])
def test_invalid_entrypoint(entrypoint: str) -> None:
    with pytest.raises(ValueError, match="identifier"):
        _ = function_project("go", "package main\nfunc run() {}", entrypoint, CapabilityManifest(version="test"))


@pytest.mark.parametrize(
    ("language", "source"),
    [
        ("python", "class X:\n    def hidden(self): pass\nasync def target(): pass\ndef other(): pass"),
        ("javascript", 'const text = "function hidden() {}"; export const target = () => 0; function other(){}'),
        ("typescript", "interface X { hidden(): void }\nexport function target() {}\nfunction other() {}"),
        ("go", "package main\n// func hidden(){}\nfunc target(){}\nfunc other(){}"),
        ("csharp", "// void hidden(){}\nvoid target(){}\nvoid other(){}"),
    ],
)
def test_only_top_level_declarations_select_the_entrypoint(language: CapabilityLanguage, source: str) -> None:
    assert select_function(language, source, None) == "target"
    assert select_function(language, source, "other") == "other"
    with pytest.raises(ValueError):
        _ = select_function(language, source, "hidden")


def test_duplicate_entrypoint_fails_before_publication() -> None:
    with pytest.raises(ValueError, match="unique function"):
        _ = select_function("python", "def run(): pass\ndef run(): pass", "run")
