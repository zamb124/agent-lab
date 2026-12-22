"""Проверки гейта scripts/gates/repo/variables_owner.py."""

from __future__ import annotations

from scripts.gates.repo.variables_owner import factory_errors, route_errors


def test_variables_routes_only_in_secrets_api() -> None:
    """Маршрут /variables у владельца допустим, у другого сервиса — нарушение."""
    source = 'router = APIRouter(prefix="/variables")\n@router.get("/flows/api/v1/variables")\n'
    assert route_errors("apps/secrets/api/variables.py", source) == []
    assert route_errors("apps/flows/src/api/v1/variables.py", source) == [
        "apps/flows/src/api/v1/variables.py: маршрут переменных вне apps/secrets/api/",
        "apps/flows/src/api/v1/variables.py: маршрут переменных вне apps/secrets/api/",
    ]


def test_variables_factories_only_secrets_prefix() -> None:
    source = "name: 'secrets/variables',\nname: 'flows/variables',\nname: 'networkle/variable_versions',\n"
    assert factory_errors("apps/x/ui/events/resources/v.resource.ts", source) == [
        "apps/x/ui/events/resources/v.resource.ts: фабрика name: 'flows/variables' — переменные только у фабрик secrets/*",
        "apps/x/ui/events/resources/v.resource.ts: фабрика name: 'networkle/variable_versions' — переменные только у фабрик secrets/*",
    ]
