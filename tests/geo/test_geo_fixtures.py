"""Фабрики отклоняют конфликт до первой записи графа."""

import pytest

from tests.fixtures.geo import Road, seed_roads
from tests.geo.generation import worker_generation


@pytest.mark.parametrize("dataset", [-1, 1000])
def test_dataset_cannot_overlap_adjacent_worker(dataset: int) -> None:
    with pytest.raises(ValueError, match="worker generation range"):
        _ = worker_generation(dataset)


async def test_road_seed_requires_a_private_generation_and_complete_unique_edges() -> None:
    road = Road(1, 2, 1)
    nodes = {1: (55.75, 37.61), 2: (55.75, 37.62)}
    with pytest.raises(ValueError, match="private generation"):
        await seed_roads(1, nodes, [road])
    generation = worker_generation(31)
    with pytest.raises(ValueError, match="duplicate road"):
        await seed_roads(generation, nodes, [road, road])
    with pytest.raises(ValueError, match="endpoint"):
        await seed_roads(generation, nodes, [Road(1, 3, 1)])
