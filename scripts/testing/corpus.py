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
    location = os.environ.get(CORPUS_SNAPSHOT)
    if location:
        snapshot = Path(location)
    elif directory := os.environ.get(RESOURCE_DIR):
        snapshot = Path(directory) / "example-docs.json"
    else:
        return fetch_example_tree()

    with snapshot.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if snapshot.exists():
            return TypeAdapter(dict[str, int]).validate_json(snapshot.read_bytes(), strict=True)
        # Only the controller owns a unique path for each run. Publish a
        # failed fetch there too, so queued workers do not each wait 60s.
        failure = snapshot.with_suffix(".failed")
        if location and failure.exists():
            raise RuntimeError(f"example-docs fetch failed in this run ({failure.read_text()})")
        try:
            tree = fetch_example_tree()
        except Exception as error:
            if location:
                _ = failure.write_text(type(error).__name__)
            raise
        pending = snapshot.with_suffix(".tmp")
        _ = pending.write_text(json.dumps(tree))
        _ = pending.replace(snapshot)
        return tree
