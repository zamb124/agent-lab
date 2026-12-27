import pytest

from deploy.scripts.release_cache import candidates

APP = "linnex.cr.cloud.ru/agent-lab"
FIRST = APP + ":fffffff"
LATEST = APP + ":0000001"
OLD = "sha256:" + "a" * 64
NEW = "sha256:" + "b" * 64
ALIAS = APP + "@" + OLD
IMAGE_ID = "sha256:" + "c" * 64


def test_cache_uses_creation_time_and_keeps_each_repository_independent() -> None:
    gpu = APP + "-gpu:0101010"
    images = {FIRST: OLD, IMAGE_ID: OLD, ALIAS: OLD, LATEST: NEW, gpu: "sha256:" + "d" * 64}
    created = {FIRST: "2026-01", LATEST: "2026-02", gpu: "2025-01"}
    remove = candidates(images, created, {LATEST}, 1)
    assert set(remove) == {FIRST, IMAGE_ID, ALIAS}
    assert remove[-1] == FIRST
    remaining = {ref: digest for ref, digest in images.items() if ref not in remove}
    assert candidates(remaining, created, {LATEST}, 1) == []


@pytest.mark.parametrize("used", [FIRST, OLD, ALIAS, IMAGE_ID])
def test_cache_protects_all_references_of_in_use_image(used: str) -> None:
    images = {FIRST: OLD, IMAGE_ID: OLD, ALIAS: OLD, LATEST: NEW}
    assert candidates(images, {FIRST: "1", LATEST: "2"}, {used}, 1) == []


def test_cache_never_deletes_foreign_or_shared_images() -> None:
    created = {FIRST: "1", LATEST: "2"}
    for alias in ("other.registry/example:latest", APP + "-postgres:latest", APP + ":dev"):
        assert not candidates({FIRST: OLD, LATEST: NEW, alias: OLD}, created, {LATEST}, 1)
    assert not candidates({FIRST: OLD, LATEST: OLD}, created, {LATEST}, 1)


def test_cache_fails_closed_when_inventory_is_missing() -> None:
    with pytest.raises(ValueError):
        _ = candidates({FIRST: OLD}, {FIRST: "1"}, set(), 1)
    with pytest.raises(KeyError):
        _ = candidates({FIRST: OLD}, {}, {FIRST}, 1)
