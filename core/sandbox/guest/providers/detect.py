"""Детерминированный детект языка и точки входа по дереву исходников code_agent.

Чистая функция без IO: flows предлагает результат в инспекторе при импорте,
farm использует при сборке образа. Детект — предложение с evidence, а не решение:
в конфиг ноды значения пишутся явно после подтверждения. Runtime не угадывает.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping

from pydantic import BaseModel, Field
from typing import TypeVar

from core.sandbox.guest.models import DetectionResult, GuestInvokeKind, GuestLanguage
from core.sandbox.guest.providers.models import (
    ComposerJson,
    SANDBOX_TOML_NAME,
    SandboxToml,
)
from core.sandbox.guest.providers.toml import parse_sandbox_toml

_PYTHON_MARKERS = ("uv.lock", "pyproject.toml", "requirements.txt", "poetry.lock", "pipfile.lock")
_NODE_MARKERS = ("package.json",)
_GO_MARKERS = ("go.mod",)
_RUST_MARKERS = ("Cargo.toml",)
_JAVA_MARKERS = ("pom.xml", "build.gradle", "build.gradle.kts")
_RUBY_MARKERS = ("Gemfile",)
_PHP_MARKERS = ("composer.json",)
_DOTNET_MARKERS_RE = re.compile(r"\.(csproj|fsproj|sln)$")


def detect_language(tree: Mapping[str, bytes]) -> DetectionResult:
    manifest = _sandbox_manifest(tree)
    root = _root_file_names(tree)
    language = manifest.language if manifest is not None and manifest.language is not None else None
    evidence: list[str] = []
    warnings: list[str] = []

    if language is None:
        language, evidence = _detect_marker_language(root)
    else:
        evidence.append(f"{SANDBOX_TOML_NAME}: language={language}")

    if language is None:
        if manifest is not None and manifest.invoke.argv:
            language = GuestLanguage.GENERIC
            evidence.append(f"{SANDBOX_TOML_NAME}: invoke.argv без языковых маркеров — generic")
        else:
            message = (
                "cannot detect code_agent language: no markers found "
                + "(pyproject.toml/requirements.txt, package.json, go.mod, Cargo.toml, "
                + "pom.xml, Gemfile, composer.json, *.csproj) and no sandbox.toml with invoke.argv"
            )
            raise ValueError(message)

    result = _suggest_for_language(language, tree, root, warnings)
    return _merge_manifest(result, manifest, evidence, warnings)


def _sandbox_manifest(tree: Mapping[str, bytes]) -> SandboxToml | None:
    raw = tree.get(SANDBOX_TOML_NAME)
    if raw is None or len(raw) == 0:
        return None
    return parse_sandbox_toml(raw)


def _root_file_names(tree: Mapping[str, bytes]) -> frozenset[str]:
    return frozenset(path for path in tree if "/" not in path)


def _detect_marker_language(
    root: frozenset[str],
) -> tuple[GuestLanguage | None, list[str]]:
    checks: tuple[tuple[GuestLanguage, tuple[str, ...]], ...] = (
        (GuestLanguage.PYTHON, _PYTHON_MARKERS),
        (GuestLanguage.NODE, _NODE_MARKERS),
        (GuestLanguage.GO, _GO_MARKERS),
        (GuestLanguage.RUST, _RUST_MARKERS),
        (GuestLanguage.JAVA, _JAVA_MARKERS),
        (GuestLanguage.RUBY, _RUBY_MARKERS),
        (GuestLanguage.PHP, _PHP_MARKERS),
    )
    hits: list[tuple[GuestLanguage, str]] = []
    for language, markers in checks:
        for marker in markers:
            if marker in root:
                hits.append((language, marker))
                break
    dotnet = sorted(name for name in root if _DOTNET_MARKERS_RE.search(name))
    if dotnet:
        hits.append((GuestLanguage.DOTNET, dotnet[0]))
    if not hits:
        return None, []
    first_language, first_marker = hits[0]
    evidence = [f"{first_marker} → {first_language.value}"]
    for extra_language, extra_marker in hits[1:]:
        evidence.append(f"{extra_marker} → {extra_language.value} (ignored: {first_marker} wins)")
    return first_language, evidence


def _suggest_for_language(
    language: GuestLanguage,
    tree: Mapping[str, bytes],
    root: frozenset[str],
    warnings: list[str],
) -> DetectionResult:
    suggesters = {
        GuestLanguage.PYTHON: _suggest_python,
        GuestLanguage.NODE: _suggest_node,
        GuestLanguage.GO: _suggest_go,
        GuestLanguage.RUST: _suggest_rust,
        GuestLanguage.JAVA: _suggest_java,
        GuestLanguage.RUBY: _suggest_ruby,
        GuestLanguage.PHP: _suggest_php,
        GuestLanguage.DOTNET: _suggest_dotnet,
        GuestLanguage.GENERIC: _suggest_generic,
    }
    return suggesters[language](tree, root, warnings)


def _merge_manifest(
    result: DetectionResult,
    manifest: SandboxToml | None,
    evidence: list[str],
    warnings: list[str],
) -> DetectionResult:
    merged_evidence = [*evidence, *result.evidence]
    argv = result.suggested_argv
    kind = result.suggested_kind
    listen_port = result.suggested_listen_port
    apt = list(result.apt)
    merged_warnings = [*result.warnings, *warnings]
    if manifest is None:
        return DetectionResult(
            language=result.language,
            evidence=merged_evidence,
            suggested_argv=argv,
            suggested_kind=kind,
            suggested_listen_port=listen_port,
            apt=apt,
            warnings=merged_warnings,
        )
    if manifest.invoke.argv:
        argv = list(manifest.invoke.argv)
        merged_evidence.append(f"{SANDBOX_TOML_NAME}: invoke.argv override")
    if manifest.invoke.kind is not None:
        kind = manifest.invoke.kind
    if manifest.invoke.listen_port is not None:
        listen_port = manifest.invoke.listen_port
    for package in manifest.build.apt:
        if package not in apt:
            apt.append(package)
    return DetectionResult(
        language=result.language,
        evidence=merged_evidence,
        suggested_argv=argv,
        suggested_kind=kind,
        suggested_listen_port=listen_port,
        apt=apt,
        warnings=merged_warnings,
    )


def _result(
    language: GuestLanguage,
    argv: list[str],
    *,
    evidence: list[str] | None = None,
    kind: GuestInvokeKind = GuestInvokeKind.CLI,
    listen_port: int | None = None,
    warnings: list[str] | None = None,
) -> DetectionResult:
    return DetectionResult(
        language=language,
        evidence=evidence or [],
        suggested_argv=argv,
        suggested_kind=kind,
        suggested_listen_port=listen_port,
        warnings=warnings or [],
    )


class _PackageJson(BaseModel):
    scripts: dict[str, str] = Field(default_factory=dict)
    main: str | None = None


class _PyprojectProject(BaseModel):
    scripts: dict[str, str] = Field(default_factory=dict)


class _PyprojectToml(BaseModel):
    project: _PyprojectProject = Field(default_factory=_PyprojectProject)


class _CargoPackage(BaseModel):
    name: str = ""


class _CargoToml(BaseModel):
    package: _CargoPackage = Field(default_factory=_CargoPackage)


_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _validate_json_model(model: type[_ModelT], raw: bytes) -> _ModelT | None:
    try:
        return model.model_validate_json(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _validate_toml_model(model: type[_ModelT], raw: bytes) -> _ModelT | None:
    try:
        parsed = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    try:
        return model.model_validate(parsed)
    except ValueError:
        return None


def _suggest_python(
    tree: Mapping[str, bytes], root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    evidence: list[str] = []
    for candidate in ("main.py", "app.py", "__main__.py"):
        if candidate in root:
            evidence.append(f"{candidate} в корне")
            return _result(
                GuestLanguage.PYTHON,
                ["python", candidate],
                evidence=evidence,
            )
    pyproject = tree.get("pyproject.toml")
    if pyproject:
        parsed = _validate_toml_model(_PyprojectToml, pyproject)
        if parsed is not None and parsed.project.scripts:
            script = sorted(parsed.project.scripts)[0]
            evidence.append(f"pyproject.toml [project.scripts] {script}")
            return _result(
                GuestLanguage.PYTHON,
                [script],
                evidence=evidence,
                warnings=["console-script запускается из venv образа; убедитесь, что argv верный"],
            )
    single_py = sorted(name for name in root if name.endswith(".py"))
    if len(single_py) == 1:
        evidence.append(f"единственный {single_py[0]} в корне")
        return _result(GuestLanguage.PYTHON, ["python", single_py[0]], evidence=evidence)
    warnings.append("точка входа python не найдена: укажите invoke_argv вручную")
    return _result(GuestLanguage.PYTHON, [], evidence=evidence, warnings=warnings)


def _suggest_node(
    tree: Mapping[str, bytes], root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    evidence: list[str] = []
    package_raw = tree.get("package.json")
    if package_raw:
        parsed = _validate_json_model(_PackageJson, package_raw)
        if parsed is not None:
            if "start" in parsed.scripts:
                evidence.append("package.json scripts.start")
                return _result(GuestLanguage.NODE, ["npm", "start"], evidence=evidence)
            if parsed.main is not None and parsed.main.strip() != "":
                evidence.append(f"package.json main={parsed.main}")
                return _result(GuestLanguage.NODE, ["node", parsed.main], evidence=evidence)
    for candidate in ("index.js", "main.js", "server.js", "index.mjs", "index.ts"):
        if candidate in root:
            evidence.append(f"{candidate} в корне")
            return _result(GuestLanguage.NODE, ["node", candidate], evidence=evidence)
    warnings.append("точка входа node не найдена: укажите invoke_argv вручную")
    return _result(GuestLanguage.NODE, [], evidence=evidence, warnings=warnings)


def _suggest_go(
    tree: Mapping[str, bytes], root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    evidence: list[str] = []
    cmd_dirs = sorted(
        {path.split("/")[1] for path in tree if path.startswith("cmd/") and path.count("/") >= 2}
    )
    if len(cmd_dirs) == 1:
        evidence.append(f"cmd/{cmd_dirs[0]} — один командный пакет")
        return _result(GuestLanguage.GO, ["/app/server"], evidence=evidence)
    if "main.go" in root:
        evidence.append("main.go в корне")
        return _result(GuestLanguage.GO, ["/app/server"], evidence=evidence)
    if cmd_dirs:
        warnings.append(
            f"несколько cmd-пакетов ({', '.join(cmd_dirs)}): сборка берёт первый, укажите invoke_argv явно"
        )
        return _result(GuestLanguage.GO, ["/app/server"], evidence=evidence, warnings=warnings)
    warnings.append("go-пакет не найден (ни main.go в корне, ни cmd/<name>/): укажите invoke_argv вручную")
    return _result(GuestLanguage.GO, [], evidence=evidence, warnings=warnings)


def _suggest_rust(
    tree: Mapping[str, bytes], _root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    evidence: list[str] = []
    cargo = tree.get("Cargo.toml")
    name = ""
    if cargo:
        parsed = _validate_toml_model(_CargoToml, cargo)
        if parsed is not None:
            name = parsed.package.name
    if name:
        evidence.append(f"Cargo.toml package.name={name}")
        return _result(GuestLanguage.RUST, [f"/app/{name}"], evidence=evidence)
    warnings.append("Cargo.toml package.name не найден: укажите invoke_argv вручную")
    return _result(GuestLanguage.RUST, [], evidence=evidence, warnings=warnings)


def _suggest_java(
    _tree: Mapping[str, bytes], root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    evidence: list[str] = []
    if "pom.xml" in root:
        evidence.append("pom.xml — сборка maven package, запуск java -jar")
    else:
        evidence.append("gradle — сборка installDist/bootJar")
    warnings.append(
        "java: проверьте имя jar после сборки; при нестандартной упаковке укажите invoke_argv вручную"
    )
    return _result(
        GuestLanguage.JAVA,
        ["java", "-jar", "/app/app.jar"],
        evidence=evidence,
        warnings=warnings,
    )


def _shebang_executables(
    tree: Mapping[str, bytes], dirs: tuple[str, ...], marker: bytes
) -> list[str]:
    """Исполняемые файлы с shebang интерпретатора в conventional-каталогах (bin/, exe/)."""
    found: list[str] = []
    for directory in dirs:
        prefix = f"{directory}/"
        for path in sorted(tree):
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix):]
            if "/" in rest:
                continue
            head = tree[path][:128]
            if head.startswith(b"#!") and marker in head.split(bytes([10]), 1)[0]:
                found.append(path)
    return found


def _suggest_ruby(
    _tree: Mapping[str, bytes], root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    for candidate in ("main.rb", "app.rb"):
        if candidate in root:
            return _result(GuestLanguage.RUBY, ["ruby", candidate], evidence=[f"{candidate} в корне"])
    if "config.ru" in root:
        return _result(
            GuestLanguage.RUBY,
            ["bundle", "exec", "rackup", "-o", "0.0.0.0"],
            evidence=["config.ru — rack-приложение"],
            kind=GuestInvokeKind.A2A,
            warnings=["rackup: проверьте listen port и invoke_kind"],
        )
    executables = _shebang_executables(_tree, ("exe", "bin"), b"ruby")
    if len(executables) == 1:
        entrypoint = executables[0]
        return _result(
            GuestLanguage.RUBY,
            ["ruby", entrypoint],
            evidence=[f"{entrypoint} — исполняемый ruby-скрипт"],
        )
    if len(executables) > 1:
        warnings.append(
            f"несколько ruby-исполняемых ({', '.join(executables[:3])}): укажите invoke_argv вручную"
        )
    else:
        warnings.append("точка входа ruby не найдена: укажите invoke_argv вручную")
    return _result(GuestLanguage.RUBY, [], warnings=warnings)


def _composer_bin_entries(tree: Mapping[str, bytes]) -> list[str]:
    """bin-записи composer.json — декларативные executables php-пакета."""
    raw = tree.get("composer.json")
    if raw is None:
        return []
    composer = _validate_json_model(ComposerJson, raw)
    if composer is None:
        return []
    return sorted(entry for entry in composer.bin if len(entry) > 0)


def _suggest_php(
    _tree: Mapping[str, bytes], root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    for candidate in ("main.php", "index.php"):
        if candidate in root:
            return _result(GuestLanguage.PHP, ["php", candidate], evidence=[f"{candidate} в корне"])
    composer_bins = _composer_bin_entries(_tree)
    if len(composer_bins) == 1:
        entrypoint = composer_bins[0]
        return _result(
            GuestLanguage.PHP,
            ["php", entrypoint],
            evidence=[f"composer.json bin → {entrypoint}"],
        )
    executables = _shebang_executables(_tree, ("bin",), b"php")
    if len(executables) == 1:
        entrypoint = executables[0]
        return _result(
            GuestLanguage.PHP,
            ["php", entrypoint],
            evidence=[f"{entrypoint} — исполняемый php-скрипт"],
        )
    if len(composer_bins) > 1 or len(executables) > 1:
        found = composer_bins if composer_bins else executables
        warnings.append(
            f"несколько php-исполняемых ({', '.join(found[:3])}): укажите invoke_argv вручную"
        )
    else:
        warnings.append("точка входа php не найдена: укажите invoke_argv вручную")
    return _result(GuestLanguage.PHP, [], warnings=warnings)


def _suggest_dotnet(
    tree: Mapping[str, bytes], root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    # Реальные dotnet-репозитории nested: <Name>.sln в корне, csproj в src/<Project>/.
    # Контент csproj не нужен — assembly выводится из имени файла, presence ключей достаточно.
    root_projects = sorted(name for name in root if name.endswith(".csproj"))
    nested = sorted(
        (path for path in tree if "/" in path and path.endswith(".csproj")),
        key=lambda path: (path.count("/"), path),
    )
    projects = [*root_projects, *nested]
    if projects:
        project = projects[0]
        assembly = project.rsplit("/", 1)[-1][: -len(".csproj")]
        evidence = [f"{project} — имя сборки по csproj"]
        if "/" in project:
            evidence.append(f"csproj вложенный: {project.rsplit('/', 1)[0]}/, не в корне")
        return _result(
            GuestLanguage.DOTNET,
            ["dotnet", f"/app/{assembly}.dll"],
            evidence=evidence,
            warnings=["dotnet: проверьте имя dll, при отличии укажите invoke_argv вручную"],
        )
    warnings.append("csproj не найден: укажите invoke_argv вручную")
    return _result(GuestLanguage.DOTNET, [], warnings=warnings)


def _suggest_generic(
    _tree: Mapping[str, bytes], _root: frozenset[str], warnings: list[str]
) -> DetectionResult:
    warnings.append(
        "generic: язык не определён — runtime-окружение только debian slim + apt из sandbox.toml"
    )
    return _result(GuestLanguage.GENERIC, [], warnings=warnings)
