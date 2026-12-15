"""Программа SDK однозначно определяется исходником, точкой входа и методами манифеста."""

import pytest

from apps.flows.src.code_templates import curated_example_templates, starter_template_code
from apps.sandbox.services.instrument import instrument
from apps.sandbox.services.sdk import function_project
from apps.sandbox.services.syntax import parse_source, select_function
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


@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "go", "csharp"])
def test_debug_examples(language: CapabilityLanguage) -> None:
    manifest = CapabilityManifest(version="test")
    examples = [starter_template_code(language), *(sample.code for sample in curated_example_templates(language))]
    for code in examples:
        debug = function_project(language, code, None, manifest, debug=True)
        assert debug != function_project(language, code, None, manifest)
        if language != "python":
            assert not parse_source(language, instrument(language, code)).has_error


@pytest.mark.parametrize(
    ("language", "source", "probe"),
    [
        ("javascript", "const run = x =>\n x * 2;", "linnexDebugLine(2,{x})"),
        ("typescript", "function run(x:number){if(x)\n return x; else\n return 0;}", "linnexDebugLine(3,{x})"),
        ("csharp", "int run(int x){if(x>0)\n return x; else\n return 0;}", ".Line(3,"),
    ],
)
def test_embedded_breakpoints(language, source, probe) -> None:
    output = instrument(language, source)
    assert probe in output
    assert not parse_source(language, output).has_error
