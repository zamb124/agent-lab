"""A real, isolated OpenFGA store for the one-time service rename."""

import pytest

from core.authz.http_admin import (
    create_store,
    delete_store,
    read_store_keys,
    write_authorization_model,
    write_store_keys,
)
from core.config.models import OpenFGAConfig
from core.types import JsonObject
from scripts.db.networkle_access import migrate_access

pytestmark = pytest.mark.no_test_doubles


@pytest.mark.asyncio
async def test_networkle_grants_transfer(openfga_settings: OpenFGAConfig) -> None:
    url = openfga_settings.api_url
    token = openfga_settings.api_token
    source = await create_store(api_url=url, api_token=token, name="test-previous-space")
    stores = [source]
    try:
        model = await write_authorization_model(
            api_url=url, api_token=token, store_id=source, schema_version="1.1",
            type_definitions=[
                {"type": "user"},
                {
                    "type": "prior_namespace", "relations": {"viewer": {"this": {}}},
                    "metadata": {"relations": {"viewer": {"directly_related_user_types": [{"type": "user"}]}}},
                },
                {
                    "type": "prior_entity", "relations": {"namespace": {"this": {}}},
                    "metadata": {"relations": {"namespace": {
                        "directly_related_user_types": [{"type": "prior_namespace"}],
                    }}},
                },
            ],
        )
        keys: list[JsonObject] = [
            {"user": f"user:member-{index}", "relation": "viewer", "object": "prior_namespace:org/prior_entity"}
            for index in range(102)
        ]
        keys.append({"user": "prior_namespace:org/prior_entity", "relation": "namespace", "object": "prior_entity:1"})
        await write_store_keys(api_url=url, api_token=token, store_id=source, model_id=model, keys=keys)
        destination, _, count = await migrate_access(
            api_url=url, api_token=token, source=source, previous_service="prior",
        )
        stores.append(destination)
        assert destination != source and count == 103
        copied = await read_store_keys(api_url=url, api_token=token, store_id=destination)
        assert {"user": "networkle_namespace:org/prior_entity", "relation": "namespace", "object": "networkle_entity:1"} in copied
        assert {"user": "user:member-0", "relation": "viewer", "object": "networkle_namespace:org/prior_entity"} in copied
        original = await read_store_keys(api_url=url, api_token=token, store_id=source)
        assert len(original) == len(keys) and all(key in original for key in keys)
    finally:
        for store in stores:
            _ = await delete_store(api_url=url, api_token=token, store_id=store)
