"""Один движок на сценарий, общий для правок и расчёта маршрута."""

import pytest

from apps.geo.config import GeoSettings
from apps.geo.services.geo_admin_service import GeoAdminService
from apps.geo.services.geo_routing_service import GeoRoutingService
from apps.geo.services.routing.engine import GeoRoutingEngine
from tests.geo.sources import seed_region


@pytest.fixture
def geo_settings() -> GeoSettings:
    return GeoSettings()


@pytest.fixture
def engine(geo_settings: GeoSettings) -> GeoRoutingEngine:
    return GeoRoutingEngine(geo_settings)


@pytest.fixture
def routing(geo_settings: GeoSettings, engine: GeoRoutingEngine) -> GeoRoutingService:
    return GeoRoutingService(geo_settings, engine)


@pytest.fixture
def admin(geo_settings: GeoSettings, engine: GeoRoutingEngine) -> GeoAdminService:
    return GeoAdminService(geo_settings, engine)


@pytest.fixture
async def moscow_region() -> None:
    await seed_region("moscow")
