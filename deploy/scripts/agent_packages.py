"""Stage client releases and verify their public downloads against the build."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from deploy.scripts.agent_stores import (
    ORIGIN,
    REPOSITORY,
    ROOT,
    encoded,
    field,
    json_object,
    section,
)
from scripts.build.desktop_release_mirror import INTERNAL_TO_PUBLIC_ASSET_NAMES

if TYPE_CHECKING:
    from deploy.scripts.agent_stores import JsonValue


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_sdk(output: Path) -> str:
    # Stage tracked client sources only. In particular, never package a stale dist/.
    with tempfile.TemporaryDirectory() as staging_dir:
        root = Path(staging_dir)
        paths = (
            subprocess.check_output(
                [
                    "git",
                    "ls-files",
                    "-z",
                    "sdk/platform_sdk",
                    "sdk/typescript",
                    "sdk/pyproject.toml",
                ],
                cwd=ROOT,
            )
            .decode()
            .split("\0")
        )
        for name in filter(None, paths):
            target = root / Path(name).relative_to("sdk")
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.copyfile(ROOT / name, target)
        js = root / "typescript"
        version = field(json_object((js / "package.json").read_bytes())["version"])
        if version != tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]:
            raise SystemExit("SDK versions differ")
        for folder in (root, js):
            _ = shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE")
        env = os.environ.copy()
        env["PATH"] = str(ROOT / "node_modules/.bin") + os.pathsep + env["PATH"]
        _ = subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", str(output)], cwd=root, check=True
        )
        _ = subprocess.run(
            ["npm", "pack", "--pack-destination", str(output)], env=env, cwd=js, check=True
        )
        (output / ".gitignore").unlink(missing_ok=True)
        return version


def binary(source: Path) -> bytes:
    if source.suffix == ".exe":
        return subprocess.check_output(["7zz", "e", "-so", str(source), "linnex-agent.exe"])
    if source.suffix == ".deb":
        data = subprocess.check_output(["ar", "p", str(source), "data.tar.gz"])
        return subprocess.check_output(["tar", "-xOzf", "-", "usr/bin/linnex-agent"], input=data)
    return subprocess.check_output(
        ["tar", "-xOzf", str(source), "Linnex Desktop.app/Contents/MacOS/linnex-agent"]
    )


def package_agent(path: Path, data: bytes) -> None:
    if path.suffix == ".zip":
        with zipfile.ZipFile(path, "x") as z:
            z.writestr(
                zipfile.ZipInfo("linnex-agent.exe"), data, compress_type=zipfile.ZIP_DEFLATED
            )
        return
    with (
        path.open("xb") as dest,
        gzip.GzipFile(filename="", fileobj=dest, mode="wb", mtime=0) as gz,
    ):
        with tarfile.open(fileobj=gz, mode="w") as archive:
            info = tarfile.TarInfo("linnex-agent")
            info.size = len(data)
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(data))


def desktop_release(assets: Path) -> tuple[str, dict[str, str]]:
    """Use the official release digests, never execute an installer or publish its contents wholesale."""
    version = field(json_object((assets / "latest.json").read_bytes())["version"])
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise SystemExit("Expected a stable Desktop release")
    release = json_object(
        subprocess.check_output(
            [
                "gh",
                "api",
                f"repos/zamb124/agent-lab/releases/tags/linnex-agent-v{version}",
                "--jq",
                "{draft, digests: (.assets | map({key: .name, value: .digest}) | from_entries)}",
            ]
        )
    )
    digests = section(release["digests"])
    if release["draft"] is not False or digests["latest.json"] != "sha256:" + sha(
        assets / "latest.json"
    ):
        raise SystemExit("Desktop release has not been published or does not match the manifest")
    return version, {key: field(value) for key, value in digests.items()}


def verified_asset(source: Path, digests: Mapping[str, str]) -> Path:
    if source.is_symlink() or digests.get(source.name) != "sha256:" + sha(source):
        raise SystemExit(f"Desktop digest mismatch for {source.name}")
    return source


def build_desktop(output: Path, assets: Path, version: str, digests: Mapping[str, str]) -> None:
    for name, public in INTERNAL_TO_PUBLIC_ASSET_NAMES.items():
        if public.endswith((".dmg", ".deb", ".AppImage", ".exe")):
            _ = shutil.copyfile(verified_asset(assets / name, digests), output / public)
    (dmg,) = output.glob("*.dmg")
    cask = rf'''cask "linnex-desktop" do
  version "{version}"
  sha256 "{sha(dmg)}"

  url "{REPOSITORY}/releases/download/desktop-v#{{version}}/{dmg.name}"
  name "Linnex Desktop"
  desc "Desktop client for Linnex"
  homepage "{ORIGIN}/products/linnex-agent"

  livecheck do
    url :url
    regex(/^desktop-v(\d+(?:\.\d+)+)$/i)
  end

  auto_updates true
  depends_on macos: :monterey

  app "Linnex Desktop.app"
end
'''
    _ = (output / "linnex-desktop.rb").write_text(cask)


def build_acp(
    output: Path, assets: Path, template: Path, version: str, digests: Mapping[str, str]
) -> None:
    manifest = json_object(template.read_bytes())
    if manifest["id"] != "linnex-agent":
        raise SystemExit("Unexpected registry template")
    _ = manifest.pop("repository", None)  # The application source is private.
    manifest["version"] = version
    sources = {
        "darwin-universal": ("darwin-universal.app.tar.gz", ("darwin-aarch64", "darwin-x86_64")),
        "linux-x86_64": ("linux-amd64.deb", ("linux-x86_64",)),
        "linux-aarch64": ("linux-arm64.deb", ("linux-aarch64",)),
        "windows-x86_64": ("windows-x64-setup.exe", ("windows-x86_64",)),
        "windows-aarch64": ("windows-arm64-setup.exe", ("windows-aarch64",)),
    }
    distribution: dict[str, JsonValue] = {}
    for key, (suffix, platforms) in sources.items():
        src = verified_asset(assets / ("linnex-agent-" + suffix), digests)
        windows = key.startswith("windows-")
        archive = output / ("linnex-agent-" + key + (".zip" if windows else ".tar.gz"))
        data = binary(src)
        if not data.startswith(
            b"MZ" if windows else b"\x7fELF" if key.startswith("linux-") else b"\xca\xfe\xba\xbe"
        ):
            raise SystemExit(f"Invalid executable in {src.name}")
        package_agent(archive, data)
        for target in platforms:
            distribution[target] = {
                "archive": f"{REPOSITORY}/releases/download/acp-v{version}/{archive.name}",
                "sha256": sha(archive),
                "cmd": "./linnex-agent.exe" if windows else "./linnex-agent",
            }
    manifest["distribution"] = {"binary": distribution}
    _ = (output / "agent.json").write_bytes(encoded(manifest))


def checksums(stage: Path) -> str:
    return "".join(
        f"{sha(p)}  {p.name}\n" for p in sorted(stage.iterdir()) if p.name != "SHA256SUMS"
    )


def verify_public(stage: Path, tag: str) -> None:
    """A reader must receive the exact local bytes, including the checksum list."""
    if not re.fullmatch(r"(sdk|desktop|acp)-v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise SystemExit("Expected an SDK, Desktop or ACP release tag")
    for path in stage.iterdir():
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r"[\w.-]+", path.name):
            raise SystemExit(f"Unexpected release entry: {path.name}")
    sums = checksums(stage)
    if not sums or sums != (stage / "SHA256SUMS").read_text():
        raise SystemExit("Local release does not match SHA256SUMS")
    with tempfile.TemporaryDirectory() as staging_dir:
        download = Path(staging_dir) / "download"
        for path in sorted(stage.iterdir()):
            _ = subprocess.run(
                [
                    "curl",
                    "-q",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "--fail",
                    "--silent",
                    "--show-error",
                    "--location",
                    "--retry",
                    "2",
                    "--max-time",
                    "600",
                    "--output",
                    str(download),
                    f"{REPOSITORY}/releases/download/{tag}/{path.name}",
                ],
                check=True,
            )
            if sha(download) != sha(path):
                raise SystemExit(f"Public digest mismatch for {tag}/{path.name}")
            print(f"{tag}/{path.name} OK", flush=True)


class Options(argparse.Namespace):
    output: Path = ROOT
    desktop_assets: Path | None = None
    acp_template: Path | None = None
    verify_public: str | None = None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--output", type=Path, required=True)
    _ = parser.add_argument("--desktop-assets", type=Path)
    _ = parser.add_argument("--acp-template", type=Path)
    _ = parser.add_argument(
        "--verify-public", metavar="TAG", help="Verify an existing build without rebuilding"
    )
    args = parser.parse_args(namespace=Options())
    dest = args.output.resolve()
    if args.verify_public is not None:
        if args.desktop_assets or args.acp_template or not dest.is_dir():
            parser.error("Verification needs only --output <existing build> --verify-public <tag>")
        verify_public(dest, args.verify_public)
        return
    if args.acp_template and not args.desktop_assets:
        parser.error("--desktop-assets and --acp-template must be used together")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        parser.error("Use a fresh output directory")
    with tempfile.TemporaryDirectory(dir=dest.parent) as staging_dir:
        stage = Path(staging_dir) / "packages"
        stage.mkdir()
        if args.desktop_assets:
            version, digests = desktop_release(args.desktop_assets)
            if args.acp_template:
                build_acp(stage, args.desktop_assets, args.acp_template, version, digests)
                tag = f"acp-v{version}"
            else:
                build_desktop(stage, args.desktop_assets, version, digests)
                tag = f"desktop-v{version}"
        else:
            tag = f"sdk-v{build_sdk(stage)}"
        _ = (stage / "SHA256SUMS").write_text(checksums(stage))
        _ = stage.rename(dest)
        print(f"{tag} {dest}")


if __name__ == "__main__":
    main()
