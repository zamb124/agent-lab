"""Маскирование и видимость секретов компании в REST и событиях Centrifugo."""

import pytest

from apps.frontend.di import FrontendDi
from core.authz.models import AuthzObject
from core.pagination import OffsetPage
from core.types import JsonObject
from core.variables.models import PlatformVariable, VariableValuePayload
from tests.fixtures.auth import seed_principal
from tests.fixtures.clients import ServiceClients
from tests.fixtures.variables_helpers import (
    SECRETS_API_PREFIX,
    upsert_static_variable_via_secrets_http,
)
from tests.realtime.contracts import CommandSession, event_payload


async def _read(commands: CommandSession, operation: str, payload: JsonObject) -> JsonObject:
    event = await commands.send(canonical_type=f"secrets/variables/{operation}_requested", payload=payload)
    assert event["type"] == f"secrets/variables/{operation}_succeeded"
    return event_payload(event)


@pytest.mark.asyncio
async def test_secret_views_match_company_and_history(
    frontend_di: FrontendDi,
    service_clients: ServiceClients,
    secrets_service: None,
    realtime_service: None,
    unique_id: str,
) -> None:
    """Одна компания меняет значение дважды. У второй свой каталог и своя история."""
    _ = secrets_service, realtime_service
    first = await seed_principal(frontend_di, unique_id=f"versions-a-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"versions-b-{unique_id}")
    keys = (f"a_{unique_id}", f"b_{unique_id}")
    companies = ((first, keys[0], 2), (second, keys[1], 1))
    for actor, key, count in companies:
        async with service_clients.open("secrets", actor.headers) as client:
            for version in range(1, count + 1):
                created = await upsert_static_variable_via_secrets_http(
                    client, key, f"fixture-{unique_id}-{version}", secret=True, scope="user"
                )
                assert created["version"] == version

    for actor, key, count in companies:
        assert await frontend_di.authz_service.can_view(
            AuthzObject.company(actor.company_id), user_id=actor.user_id
        )
        commands = CommandSession(actor, service_clients)
        path = f"{SECRETS_API_PREFIX}/variables"
        page = {"limit": 50, "offset": 0}
        async with service_clients.open("secrets", actor.headers) as client:
            listing = await client.get(path, params=page)
            detail = await client.get(f"{path}/{key}")
            history = await client.get(f"{path}/{key}/versions", params=page)
        assert (listing.status_code, detail.status_code, history.status_code) == (200, 200, 200)
        catalog = OffsetPage[PlatformVariable].model_validate_json(listing.content)
        current = PlatformVariable.model_validate_json(detail.content)
        versions = OffsetPage[PlatformVariable].model_validate_json(history.content)
        assert catalog == OffsetPage[PlatformVariable].model_validate(await _read(commands, "list", {**page}))
        assert current == PlatformVariable.model_validate(await _read(commands, "item", {"variable_key": key}))
        assert versions == OffsetPage[PlatformVariable].model_validate(
            await _read(commands, "versions", {"variable_key": key, **page})
        )
        assert catalog.total == len(catalog.items)
        assert [row for row in catalog.items if row.variable_key in keys] == [current]
        assert versions.total == count
        assert [row.version for row in versions.items] == list(range(count, 0, -1))
        assert current.version == count
        for row in (current, *versions.items):
            assert row.company_id == actor.company_id and row.variable_key == key
            assert row.secret and row.scope == "user"
            assert row.payload == VariableValuePayload()
