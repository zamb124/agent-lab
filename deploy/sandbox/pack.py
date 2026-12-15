"""Собирает окружение узла из локальных несжатых слоёв Linux и гостевого процесса."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

_MEDIA = "application/vnd.oci.image."


def encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(stream: BinaryIO) -> str:
    return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def image(destination: Path, architecture: str, layers: list[Path], env: list[str]) -> str:
    with tarfile.open(destination, "w") as archive:
        def add(name: str, stream: BinaryIO) -> None:
            header = tarfile.TarInfo(name)
            header.size = stream.seek(0, 2)
            stream.seek(0)
            archive.addfile(header, stream)

        def blob(kind: str, stream: BinaryIO) -> dict[str, str | int]:
            key = digest(stream)
            add("blobs/" + key.replace(":", "/"), stream)
            return {"mediaType": _MEDIA + kind, "size": stream.tell(), "digest": key}

        descriptors = []
        for layer in layers:
            with layer.open("rb") as data:
                descriptors.append(blob("layer.v1.tar", data))
        config = {
            "os": "linux", "architecture": architecture,
            "rootfs": {"type": "layers", "diff_ids": [item["digest"] for item in descriptors]},
            "config": {"Env": env, "WorkingDir": "/src"},
        }
        manifest = {
            "schemaVersion": 2, "mediaType": _MEDIA + "manifest.v1+json",
            "config": blob("config.v1+json", io.BytesIO(encode(config))), "layers": descriptors,
        }
        ref = blob("manifest.v1+json", io.BytesIO(encode(manifest)))
        index = {"schemaVersion": 2, "mediaType": _MEDIA + "index.v1+json", "manifests": [ref]}
        add("index.json", io.BytesIO(encode(index)))
        add("oci-layout", io.BytesIO(encode({"imageLayoutVersion": "1.0.0"})))
        return str(ref["digest"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--architecture", choices=["amd64", "arm64"], required=True)
    parser.add_argument("--shim", type=Path, required=True)
    parser.add_argument("--layer", action="append", type=Path, required=True)
    parser.add_argument("--build-layer", action="append", type=Path)
    parser.add_argument("--env", action="append", default=[])
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    args.destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.destination.parent) as workspace:
        release = Path(workspace) / "environment"
        release.mkdir()
        shim = release / f"task-{args.architecture}"
        shutil.copyfile(args.shim, shim)
        with shim.open("rb") as data:
            shim_digest = digest(data)
        env = ["PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME=/tmp", *args.env]
        runtime = image(release / "runtime.tar", args.architecture, args.layer, env)
        builder = runtime
        if args.build_layer:
            builder = image(release / "builder.tar", args.architecture, args.layer + args.build_layer, env)
        (release / "environment.json").write_bytes(encode({
            "architecture": args.architecture, "shim_digest": shim_digest,
            "runtime": {"digest": runtime, "packages": []}, "builder": {"digest": builder, "packages": []},
        }))
        release.rename(args.destination)


if __name__ == "__main__":
    main()
