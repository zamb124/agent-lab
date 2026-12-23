"""Build the local Kata SDK from Linux/arm64 root filesystems. No production deployment."""

import hashlib
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts.dev.bootstrap_runtimes import runtime_path_env
from scripts.dev.sandbox_cargo import TARGET, TRIPLE, cargo

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / "apps/sandbox/sdk"
DOCS = ROOT / "docs/research/sandbox"
IMAGES = {
    "generic": "alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f",
    "javascript": "node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb",
    "csharp": "mcr.microsoft.com/dotnet/runtime:10.0.16-noble@sha256:3060a8127b75c80630db14cd7387cab7edab7dd8f51468baf37e03f7aceda7f8",
    "python": "python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2",
    "java": "eclipse-temurin:21-jdk-jammy@sha256:22f88be5b263ffcbe2e2d70eeea13478a6010736146194f0bfb7f68d91d5bbf1",
    "ruby": "ruby:3.4-slim-bookworm@sha256:1485de241ece6ca3bab3b2c89c5ada167037b49c2e0ffa69e444bd2edba9c97c",
    "rust": "rust:1.100.1-slim-bookworm@sha256:47145dcd375f5f2a29b245a79009b5a341c6001cf42e9bff5f5e5ab9f4abf16a",
    "php-semver": "composer:2@sha256:e9b7acaf51666397cca0df2e570b7e1bf01a3bb8154737244025b6e215baaa0e",
    "go": "golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa",
}
_PLATFORM = ["--platform", "linux/arm64", "--network", "none"]
_SEMVER = "7b965e6b38f13c8c034141797546dfe95a05a5670047a262f8fef0c49c1303d6"


def _rootfs(language: str, output: Path) -> None:
    # Image entrypoints and Docker ENV are not part of an exported filesystem.
    command = {
        "java": "ln -s /opt/java/openjdk/bin/java /usr/local/bin/java; ln -s /opt/java/openjdk/bin/javac /usr/local/bin/javac",
        "rust": """
        tools=$(rustc --print sysroot)
        rm -rf "$tools/share/doc" "$tools/lib/rustlib/src"
        for name in cargo rustc rustdoc; do ln -s "$tools/bin/$name" "/usr/local/bin/$name"; done
        """,
        "php-semver": "cd /src; composer dump-autoload --no-scripts --no-plugins --no-dev",
    }.get(language, "true")
    container = subprocess.check_output(
        [
            "docker",
            "create",
            *_PLATFORM,
            "--entrypoint",
            "/bin/sh",
            IMAGES[language],
            "-ec",
            command,
        ],
        text=True,
    ).strip()
    try:
        if language == "php-semver":
            source = output.parent / "semver.zip"
            _ = subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--retry",
                    "3",
                    "-o",
                    source,
                    "https://codeload.github.com/composer/semver/zip/refs/tags/3.4.4",
                ],
                check=True,
            )
            if hashlib.sha256(source.read_bytes()).hexdigest() != _SEMVER:
                raise ValueError("Unexpected Composer Semver archive")
            with ZipFile(source) as archive:
                archive.extractall(output.parent)
            _ = subprocess.run(
                ["docker", "cp", output.parent / "semver-3.4.4", f"{container}:/src"], check=True
            )
        if command != "true":
            _ = subprocess.run(["docker", "start", "-a", container], check=True)
        _ = subprocess.run(["docker", "export", "-o", output, container], check=True)
    finally:
        _ = subprocess.run(
            ["docker", "rm", "-fv", container], check=True, stdout=subprocess.DEVNULL
        )


def _go(output: Path) -> None:
    script = r"""
    export CGO_ENABLED=0
    dir=/opt/stdlib
    mkdir -p "$dir"
    cp "$(go env GOTOOLDIR)/compile" "$(go env GOTOOLDIR)/link" "$dir/"
    go list -export -f '{{if .Export}}{{.ImportPath}} {{.Export}}{{end}}' std > /tmp/packages
    while read -r name file; do
        dest=$dir/$(basename "$file").a
        cp "$file" "$dest"
        echo "packagefile $name=$dest"
    done </tmp/packages >"$dir/imports"
    tar -C / -cf - opt/stdlib
    """
    with output.open("wb") as layer:
        _ = subprocess.run(
            ["docker", "run", "--rm", *_PLATFORM, IMAGES["go"], "sh", "-ec", script],
            check=True,
            stdout=layer,
        )


def _roslyn(output: Path) -> None:
    env = runtime_path_env()
    tools = subprocess.check_output(["dotnet", "--list-sdks"], env=env, text=True)
    version, path = next(
        line.split(" [") for line in tools.splitlines() if line.startswith("10.0.401 [")
    )
    sdk = Path(path.removesuffix("]")) / version
    compiler = sdk / "Roslyn/bincore"
    references = sdk.parents[1] / "packs/Microsoft.NETCore.App.Ref/10.0.12/ref/net10.0"
    # Roslyn/bincore ships host-specific ReadyToRun assemblies on macOS.
    portable = sdk / "DotnetTools/dotnet-format"
    libraries = [portable / f"Microsoft.CodeAnalysis{name}.dll" for name in ("", ".CSharp")]
    target = output.parent / "Compiler.dll"
    _ = subprocess.run(
        [
            "dotnet",
            compiler / "csc.dll",
            "-nologo",
            "-deterministic",
            "-target:exe",
            f"-out:{target}",
            *(f"-r:{p}" for p in [*sorted(references.glob("*.dll")), *libraries]),
            DOCS / "toolchains/roslyn/Compiler.cs",
        ],
        check=True,
        env=env,
    )
    with tarfile.open(output, "w") as layer:
        for file in [target, *libraries]:
            layer.add(file, f"opt/roslyn/{file.name}")
        layer.add(references, "opt/references")
        layer.add(compiler / "csc.runtimeconfig.json", "opt/roslyn/Compiler.runtimeconfig.json")

    # Exercise both the compiler and its output in the target OS before publication.
    check = """
    tar -C / -xf -
    cd /tmp
    echo 'using System; Console.WriteLine(6 * 7);' > Main.cs
    dotnet /opt/roslyn/Compiler.dll Main.cs program.dll
    test "$(dotnet exec --runtimeconfig /opt/roslyn/Compiler.runtimeconfig.json program.dll)" = 42
    """
    with output.open("rb") as layer:
        _ = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-i",
                *_PLATFORM,
                "--entrypoint",
                "sh",
                IMAGES["csharp"],
                "-ec",
                check,
            ],
            check=True,
            stdin=layer,
        )


def environment(language: str, root: Path) -> None:
    destination = root / "environments" / language
    print(f"Kata ARM64 · {language}", flush=True)
    with TemporaryDirectory(dir=root) as layer_dir:
        directory = Path(layer_dir)
        runtime = directory / "runtime.tar"
        _rootfs("generic" if language == "go" else language, runtime)
        command = [
            sys.executable,
            str(ROOT / "deploy/sandbox/pack.py"),
            "--architecture",
            "arm64",
            "--shim",
            str(TARGET / TRIPLE / "release/sandbox-guest"),
            "--layer",
            str(runtime),
            # Docker export loses ENV. JVM argv decoding uses the native locale.
            "--env",
            "LANG=C.UTF-8",
            "--destination",
            str(destination),
        ]
        if language in {"go", "csharp"}:
            builder = directory / "builder.tar"
            (_go if language == "go" else _roslyn)(builder)
            command.extend(["--build-layer", str(builder)])
        _ = subprocess.run(command, check=True)


def _python(destination: Path) -> None:
    _ = subprocess.run(
        [
            "uv",
            "pip",
            "install",
            # --python-version alone inherits the host's free-threaded ABI.
            # Select wheels for the interpreter pinned in the guest image.
            "--python",
            IMAGES["python"].split(":", 1)[1].split("-", 1)[0],
            "--python-platform",
            "aarch64-manylinux_2_36",
            "--only-binary",
            ":all:",
            "--target",
            destination,
            "-r",
            SDK / "requirements.txt",
            "-c",
            SDK / "python-linux-arm64.txt",
        ],
        check=True,
        cwd=ROOT,
    )


def notices(root: Path) -> None:
    directory = root / "notices/toolchains"
    directory.mkdir(parents=True)
    for language, source, target in (
        ("go", "/usr/local/go/LICENSE", "go-LICENSE"),
        ("csharp", "/usr/share/dotnet/LICENSE.txt", "dotnet-LICENSE.txt"),
        ("csharp", "/usr/share/dotnet/ThirdPartyNotices.txt", "dotnet-ThirdPartyNotices.txt"),
    ):
        content = subprocess.check_output(
            [
                "docker",
                "run",
                "--rm",
                *_PLATFORM,
                "--entrypoint",
                "cat",
                IMAGES[language],
                source,
            ]
        )
        _ = (directory / target).write_bytes(content)


def build(root: Path) -> None:
    """Build in an unpublished directory. Cargo and the package installers own their caches."""
    from scripts.dev.editor_packages import ensure_node_sandbox_modules
    from scripts.dev.sandbox_cargo import sandbox_binary
    from scripts.dev.sandbox_sdk import build as bundle

    with TemporaryDirectory(dir=root) as build_dir:
        work = Path(build_dir)
        with ThreadPoolExecutor(max_workers=4) as pool:
            packages = pool.submit(_python, work / "python")
            node = pool.submit(ensure_node_sandbox_modules)
            cargo("build", "--release", "--target", TRIPLE, package="sandbox-guest")
            tasks = [pool.submit(environment, language, work) for language in IMAGES]
            for job in tasks:
                job.result()
            packages.result()
        notices(root)
        (work / "environments/typescript").symlink_to("javascript", target_is_directory=True)
        bundle(
            work,
            python=work / "python",
            node_modules=node.result() / "node_modules",
            destination=work / "sdk",
        )
        binary = sandbox_binary()
        for name in ("environments", "sdk"):
            _ = subprocess.run([binary, "release", work / name, TARGET, root / name], check=True)
