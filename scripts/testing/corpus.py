"""One live example-docs inventory for the gate and every pytest process."""

import fcntl
import json
import os
from pathlib import Path

from pydantic import TypeAdapter

from scripts.generate.example_docs import fetch_example_tree
from scripts.testing.resources import RESOURCE_DIR

CORPUS_SNAPSHOT = "LINNEX_TEST_CORPUS_SNAPSHOT"


def example_tree() -> dict[str, int]:
    if location := os.environ.get(CORPUS_SNAPSHOT):
        snapshot = Path(location)
    elif directory := os.environ.get(RESOURCE_DIR):
        snapshot = Path(directory) / "example-docs.json"
    else:
        return fetch_example_tree()

    with snapshot.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if snapshot.exists():
            return TypeAdapter(dict[str, int]).validate_json(snapshot.read_bytes(), strict=True)
        tree = fetch_example_tree()
        pending = snapshot.with_suffix(".tmp")
        _ = pending.write_text(json.dumps(tree))
        _ = pending.replace(snapshot)
        return tree
