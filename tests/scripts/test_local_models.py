"""Model admission and receipts without downloads, model imports or inference."""

import json
from pathlib import Path

import pytest

from scripts.testing.evidence import MODEL_SKIP, SUCCESS, failed_nodes
from scripts.testing.inventory import pytest_counts, pytest_inventory, verify_pytest
from scripts.testing.local_models import MISSING_MODEL, missing_snapshot_file
from tests.scripts.pytest_probe import run_pytest_probe


def test_partial_snapshot_and_shards(tmp_path: Path) -> None:
    for name in ("config.json", "tokenizer.json"):
        (tmp_path / name).touch()
    assert missing_snapshot_file(tmp_path, "embedding") == "model weights"
    index = tmp_path / "model.safetensors.index.json"
    _ = index.write_text(json.dumps({"weight_map": {"a": "one.safetensors", "b": "two.safetensors"}}))
    (tmp_path / "one.safetensors").touch()
    assert missing_snapshot_file(tmp_path, "embedding") == "two.safetensors"
    (tmp_path / "two.safetensors").touch()
    assert missing_snapshot_file(tmp_path, "embedding") is None
    _ = index.write_text("invalid")
    with pytest.raises(ValueError):
        _ = missing_snapshot_file(tmp_path, "embedding")


def test_tts_requires_nested_tokenizer_weights(tmp_path: Path) -> None:
    for name in ("config.json", "vocab.json", "merges.txt", "tokenizer_config.json", "model.safetensors"):
        (tmp_path / name).touch()
    tokenizer = tmp_path / "speech_tokenizer"
    tokenizer.mkdir()
    (tokenizer / "config.json").touch()
    assert missing_snapshot_file(tmp_path, "tts") == "speech_tokenizer/model weights"
    (tokenizer / "model.safetensors").touch()
    assert missing_snapshot_file(tmp_path, "tts") is None


def test_missing_model_skips_only_dependent_cases_before_setup(tmp_path: Path) -> None:
    from core.config.models import InferenceInfraConfig

    entry = InferenceInfraConfig().embedding_models[0]
    assert entry.revision
    cache = tmp_path / "hub"
    snapshot = cache / f"models--{entry.hf_model_id.replace('/', '--')}" / "snapshots" / entry.revision
    snapshot.mkdir(parents=True)
    for name in ("config.json", "tokenizer.json", "model.safetensors"):
        (snapshot / name).touch()

    probe = tmp_path / "test_offline.py"
    _ = probe.write_text("""import sys
import pytest

@pytest.fixture
def live_chat_model():
    raise AssertionError("an absent model reached setup")

@pytest.fixture
def live_embedding_model():
    return "available"

@pytest.fixture
def both(live_embedding_model, live_chat_model):
    raise AssertionError("combined fixture ran")

def test_absent(both): pass

def test_local(live_embedding_model):
    assert live_embedding_model == "available"

def test_unrelated():
    assert "torch" not in sys.modules
""")
    _ = run_pytest_probe(probe, "scripts.testing.local_models", workers=2, env={
        "HF_HOME": str(tmp_path), "HF_HUB_CACHE": str(cache), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
    })
    directory = tmp_path / "report"
    inventory = pytest_inventory(tmp_path, (probe.name,))
    receipt = verify_pytest(tmp_path, directory, inventory)
    node = f"{probe.name}::test_absent"
    assert receipt.phases[node] == MODEL_SKIP and receipt.unavailable_models[node].startswith(MISSING_MODEL)
    assert receipt.executed == 2 and receipt.collected == 3
    counts = pytest_counts(directory, receipt)
    assert counts and counts.verified and (counts.passed, counts.skipped, counts.failed) == (2, 1, 0)
    junit = directory / "junit.xml"
    _ = junit.write_text(junit.read_text().replace(MISSING_MODEL, "unknown reason"))
    with pytest.raises(ValueError, match="JUnit skip"):
        _ = verify_pytest(tmp_path, directory, inventory)


def test_other_skips_and_failed_cleanup_still_fail() -> None:
    skipped = {"case": MISSING_MODEL + "fixture"}
    assert failed_nodes({"case": MODEL_SKIP}, {}) == ["case"]
    assert failed_nodes({"case": MODEL_SKIP}, {}, skipped) == []
    assert failed_nodes({"case": MODEL_SKIP}, {"case": ["passed"]}, skipped) == ["case"]
    assert failed_nodes({"case": SUCCESS}, {}, skipped) == ["case"]
    assert failed_nodes({"case": [("setup", "skipped"), ("teardown", "failed")]}, {}, skipped) == ["case"]


def test_host_lease_serializes_workers_through_teardown(tmp_path: Path) -> None:
    """Even a plain xdist scheduler with two independent workers cannot overlap loads."""
    probe = tmp_path / "test_lease.py"
    _ = probe.write_text("""import time
from pathlib import Path
import pytest
from tests.fixtures.services import local_model_slot as local_model_slot

pytest_plugins = ["pytest_asyncio.plugin"]
root = Path(__file__).parent

@pytest.fixture
def ready(worker_id):
    (root / f"ready-{worker_id}").touch()
    deadline = time.monotonic() + 10
    while len(list(root.glob("ready-*"))) < 2:
        assert time.monotonic() < deadline
        time.sleep(0.01)

@pytest.fixture
def placement(ready, local_model_slot):
    marker = root / "resident"
    marker.touch(exist_ok=False)
    try:
        yield
    finally:
        time.sleep(0.03)
        marker.unlink()

@pytest.mark.parametrize("kind", ["embedding", "rerank", "chat", "tts"])
def test_run(kind, placement):
    assert (root / "resident").is_file()
""")
    _ = run_pytest_probe(probe, "scripts.testing.local_models", workers=2, env={"TMPDIR": str(tmp_path)})
    assert len(list(tmp_path.glob("ready-*"))) == 2
    assert not (tmp_path / "resident").exists()


def test_test_process_forces_offline_mode(tmp_path: Path) -> None:
    probe = tmp_path / "test_env.py"
    _ = probe.write_text("""import os
from tests.fixtures.test_database_env import configure_test_process

def test_local_only():
    configure_test_process()
    assert os.environ["HF_HUB_OFFLINE"] == os.environ["TRANSFORMERS_OFFLINE"] == "1"
""")
    _ = run_pytest_probe(probe, "scripts.testing.local_models", env={
        "HF_HUB_OFFLINE": "0", "TRANSFORMERS_OFFLINE": "0",
    })


def test_model_skip_is_reported_without_claiming_full_coverage(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from core.types import parse_json_object
    from scripts.testing.inventory import PytestCounts
    from scripts.testing.run import Run

    run = Run("", reports=tmp_path)
    run.status.update(dict.fromkeys(run.required, "OK"))
    run.pytest_suites["pytest"] = PytestCounts(
        collected=2, passed=1, skipped=1, failed=0, unfinished=0, ui_collected=0, ui_passed=0, subtests=0, verified=True,
    )
    assert run.finish() == 0
    report = parse_json_object((run.root / "summary.json").read_bytes())
    assert report["full_passed"] is False
    output = capsys.readouterr().out
    assert "С ПРОПУСКАМИ" in output and "ВСЕ ПРОВЕРКИ ПРОШЛИ" not in output
