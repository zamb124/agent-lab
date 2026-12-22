"""Isolate PostGIS generations by dataset and worker without switching the live importer."""

import os

import pytest

from apps.geo.models.geo_import_state import GeoImportState


def worker_generation(dataset: int) -> int:
    if not 0 <= dataset < 1000:
        raise ValueError("dataset must fit in one worker generation range")
    worker = os.environ.get("PYTEST_XDIST_WORKER", "master")
    index = 0 if worker == "master" else int(worker.removeprefix("gw"))
    return 990_000_000 + 1000 * index + dataset


def use_generation(generation: int):
    @pytest.fixture(autouse=True)
    def selected_generation(monkeypatch: pytest.MonkeyPatch) -> None:
        async def active_generation(_cls: type[GeoImportState]) -> int:
            return generation

        monkeypatch.setattr(GeoImportState, "active_generation", classmethod(active_generation))

    return selected_generation
