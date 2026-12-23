"""Поле модели и колонка базы называются одинаково."""

from __future__ import annotations

from datetime import datetime, timezone

from oxyde import execute_raw

from apps.networkle.models.access_request import AccessRequest
from apps.networkle.models.suggest import NetworkleSuggest
from apps.networkle.models.task import NetworkleTask
from apps.shop.models.banner import ShopBanner
from apps.shop.models.enums import PromoStacking
from apps.shop.models.promo import ShopPromo
from apps.shop.models.shelf import ShopShelf
from apps.sync.models.channel import SyncChannel
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.messages import TextPlainContent
from core.ai.models.model_record import AIModelRecord, compatible_reasoning_effort
from core.rag.models.vector_document import VectorDocument
from core.types import require_json_object
from core.worktracker.models.work_queue import WorkQueue


async def _column_names(alias: str, table: str) -> set[str]:
    rows = await execute_raw(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = $1
        """,
        [table],
        using=alias,
    )
    names: set[str] = set()
    for row in rows:
        cell = require_json_object(row, f"{table}.column")["column_name"]
        if not isinstance(cell, str) or cell == "":
            raise TypeError(f"{table}.column_name must be a non-empty string")
        names.add(cell)
    if not names:
        raise RuntimeError(f"{alias}.{table} has no columns")
    return names


async def test_model_fields_match_table_columns(unique_id: str) -> None:
    """Запись читается по имени поля, старой колонки в таблице нет."""
    now = datetime(2026, 11, 2, tzinfo=timezone.utc)
    company_id = f"col-{unique_id}"
    access_request_id = f"ar-{unique_id}"
    suggest_id = f"sg-{unique_id}"
    queue_id = f"wq-{unique_id}"
    slug = f"slug-{unique_id}"
    message_id = f"msg-{unique_id}"
    content_id = int(unique_id, 16)
    shop_id = f"shop-{unique_id}"
    shelf_id = f"shelf-{unique_id}"
    banner_id = f"banner-{unique_id}"
    promo_id = f"promo-{unique_id}"
    task_id = f"task-{unique_id}"
    provider = f"p-{unique_id}"
    model_id = f"m-{unique_id}"
    channel_id = f"ch-{unique_id}"
    chunk_id = f"chunk-{unique_id}"
    source_document_id = f"doc-{unique_id}"
    rag_namespace = f"rag-{unique_id}"
    direct_id = f"dm-{unique_id}"
    try:
        model_columns = await _column_names("shared", "ai_models")
        chunk_columns = await _column_names("rag", "vector_documents")
        task_columns = await _column_names("networkle", "networkle_tasks")
        access_columns = await _column_names("networkle", "access_requests")
        suggest_columns = await _column_names("networkle", "networkle_suggests")
        content_columns = await _column_names("sync", "sync_message_contents")
        channel_columns = await _column_names("sync", "sync_channels")
        queue_columns = await _column_names("worktracker", "work_queues")
        shelf_columns = await _column_names("shop", "shop_shelves")
        banner_columns = await _column_names("shop", "shop_banners")
        promo_columns = await _column_names("shop", "shop_promos")
        resource_columns = await _column_names("flows", "resources")
        flow_columns = await _column_names("flows", "flows")
        node_columns = await _column_names("flows", "nodes")
        consent_columns = await _column_names("shared", "cookie_consents")
        assert {"vector_document_id", "embedding_space", "alternate_embedding", "alternate_embedding_space"} <= chunk_columns
        assert "embedding_model" not in chunk_columns
        assert "id" not in chunk_columns
        assert "payload" in model_columns
        assert "raw" not in model_columns
        assert "payload" in task_columns
        assert "data" not in task_columns
        assert "access_request_id" in access_columns
        assert "request_id" not in access_columns
        assert "suggest_id" in suggest_columns
        assert "id" not in suggest_columns
        assert "order_index" in content_columns
        assert "content_id" in content_columns
        assert "content_type" in content_columns
        assert "payload" in content_columns
        assert "order" not in content_columns
        assert "id" not in content_columns
        assert "type" not in content_columns
        assert "data" not in content_columns
        assert "channel_type" in channel_columns
        assert "type" not in channel_columns
        assert "work_queue_slug" in queue_columns
        assert "slug" not in queue_columns
        assert "item_limit" in shelf_columns
        assert "limit" not in shelf_columns
        assert "display_window" in banner_columns
        assert "window" not in banner_columns
        assert "active_window" in promo_columns
        assert "window" not in promo_columns
        assert "resource_type" in resource_columns
        assert "type" not in resource_columns
        assert "flow_type" in flow_columns
        assert "type" not in flow_columns
        assert "node_type" in node_columns
        assert "type" not in node_columns
        geo_keys = {
            "geo_buildings": "geo_building_id",
            "geo_turn_restrictions": "geo_turn_restriction_id",
            "geo_traffic_signals": "geo_traffic_signal_id",
            "geo_road_vertices": "geo_road_vertex_id",
            "geo_road_edges": "geo_road_edge_id",
            "geo_barriers": "geo_barrier_id",
            "geo_addresses": "geo_address_id",
            "geo_regions": "geo_region_id",
            "geo_stats": "geo_stats_id",
            "geo_import_state": "geo_import_state_id",
            "geo_gar_addr_objects": "geo_gar_addr_object_id",
            "geo_gar_houses": "geo_gar_house_id",
            "geo_address_enrich": "geo_address_enrich_id",
            "geo_enrich_queue": "geo_enrich_item_id",
            "geo_source_cursors": "geo_source_cursor_id",
            "geo_sources": "geo_source_id",
            "geo_edge_overrides": "geo_edge_override_id",
            "geo_suppressions": "geo_suppression_id",
            "geo_address_overrides": "geo_address_override_id",
        }
        for table, key in geo_keys.items():
            columns = await _column_names("geo", table)
            assert key in columns
            assert "id" not in columns
        assert "cookie_consent_id" in consent_columns
        assert "id" not in consent_columns

        removed = await VectorDocument.replace_chunks(
            [
                VectorDocument(
                    vector_document_id=chunk_id,
                    namespace_id=rag_namespace,
                    company_id=company_id,
                    document_id=source_document_id,
                    document_name="note.txt",
                    content="chunk body",
                    created_at=now,
                    updated_at=now,
                )
            ]
        )
        assert removed == 0
        found_chunks = await VectorDocument.list_for_namespace_and_document_by_chunk_index_asc(
            rag_namespace, source_document_id,
        )
        assert [row.vector_document_id for row in found_chunks] == [chunk_id]
        assert found_chunks[0].document_id == source_document_id
        assert found_chunks[0].content == "chunk body"

        catalog = AIModelRecord(
            provider=provider,
            model_id=model_id,
            payload={"reasoning": {"supported_efforts": ["low", "high"], "mandatory": True}},
        )
        _ = await AIModelRecord.objects.create(instance=catalog)
        stored_model = await AIModelRecord.by_provider_and_model_id(provider, model_id)
        assert stored_model is not None
        assert stored_model.payload["reasoning"] == {
            "supported_efforts": ["low", "high"],
            "mandatory": True,
        }
        assert compatible_reasoning_effort(stored_model.payload, "none") == "low"

        _ = await NetworkleTask.create(
            NetworkleTask(
                task_id=task_id,
                task_type="daily_summary",
                company_id=company_id,
                namespace=f"ns-{unique_id}",
                user_id=f"user-{unique_id}",
                payload={"note_id": f"note-{unique_id}"},
                created_at=now,
                updated_at=now,
            )
        )
        stored_task = await NetworkleTask.by_company_and_task_id(company_id, task_id)
        assert stored_task is not None
        assert stored_task.payload == {"note_id": f"note-{unique_id}"}
        found = await NetworkleTask.latest_active_by_payload_keys_created_at_desc(
            "daily_summary",
            {"note_id": f"note-{unique_id}"},
            f"ns-{unique_id}",
            company_id,
        )
        assert found is not None
        assert found.task_id == task_id
        _ = await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="running",
            payload_patch={"stage_note": "started"},
        )
        patched = await NetworkleTask.by_company_and_task_id(company_id, task_id)
        assert patched is not None
        assert patched.payload["note_id"] == f"note-{unique_id}"
        assert patched.payload["stage_note"] == "started"
        matched = await NetworkleTask.list_for_note_by_created_at_desc(
            company_id=company_id,
            namespace=f"ns-{unique_id}",
            task_type="daily_summary",
            note_id=f"note-{unique_id}",
            limit=10,
            offset=0,
        )
        assert [row.task_id for row in matched] == [task_id]

        _ = await AccessRequest.create(
            AccessRequest(
                access_request_id=access_request_id,
                company_id=company_id,
                requester_id=f"req-{unique_id}",
                requester_company_id=company_id,
                owner_id=f"own-{unique_id}",
                resource_type="entity",
                resource_id=f"ent-{unique_id}",
                created_at=now,
                updated_at=now,
                status="pending",
            )
        )
        stored_request = await AccessRequest.get(access_request_id)
        assert stored_request is not None
        assert stored_request.access_request_id == access_request_id

        _ = await NetworkleSuggest.create(
            NetworkleSuggest(
                suggest_id=suggest_id,
                company_id=company_id,
                namespace=f"ns-{unique_id}",
                suggest_type="duplicate",
                created_at=now,
                updated_at=now,
                status="pending",
            )
        )
        stored_suggest = await NetworkleSuggest.objects.filter(suggest_id=suggest_id).get_or_none()
        assert stored_suggest is not None
        assert stored_suggest.suggest_id == suggest_id

        _ = await SyncChannel.objects.create(
            instance=SyncChannel(
                channel_id=channel_id,
                company_id=company_id,
                namespace=f"ns-{unique_id}",
                channel_type="topic",
                name=f"b-{unique_id}",
                created_by_user_id=f"user-{unique_id}",
                created_at=now,
            )
        )
        _ = await SyncChannel.objects.create(
            instance=SyncChannel(
                channel_id=direct_id,
                company_id=company_id,
                namespace=f"ns-{unique_id}",
                channel_type="direct",
                name=f"a-{unique_id}",
                created_by_user_id=f"user-{unique_id}",
                created_at=now,
            )
        )
        stored_channel = await SyncChannel.by_channel_id(company_id, channel_id)
        assert stored_channel is not None
        assert stored_channel.channel_type == "topic"
        ordered = await SyncChannel.list_by_name_in_namespace_asc(
            f"ns-{unique_id}",
            company_id=company_id,
            limit=10,
            offset=0,
        )
        assert [row.channel_id for row in ordered] == [direct_id, channel_id]
        assert [row.channel_type for row in ordered] == ["direct", "topic"]

        _ = await SyncMessageContent.objects.create(
            instance=SyncMessageContent(
                message_id=message_id,
                content_type="text/plain",
                order_index=3,
                payload={"body": unique_id, "origin": "typed"},
                content_id=content_id,
            )
        )
        stored_content = await SyncMessageContent.objects.filter(
            content_id=content_id
        ).get_or_none()
        assert stored_content is not None
        assert stored_content.order_index == 3
        assert stored_content.content_id == content_id
        assert stored_content.content_type == "text/plain"
        assert stored_content.payload["body"] == unique_id
        blocks = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
            message_id
        )
        assert len(blocks) == 1
        assert blocks[0].type.value == "text/plain"
        assert blocks[0].order == 3
        assert isinstance(blocks[0].data, TextPlainContent)
        assert blocks[0].data.body == unique_id

        _ = await WorkQueue.create(
            WorkQueue(
                work_queue_id=queue_id,
                company_id=company_id,
                name="Queue",
                work_queue_slug=slug,
                owner_user_id=f"user-{unique_id}",
                created_at=now,
                updated_at=now,
            )
        )
        stored_queue = await WorkQueue.by_slug(company_id, slug)
        assert stored_queue is not None
        assert stored_queue.work_queue_slug == slug

        _ = await ShopShelf.create(
            ShopShelf(
                shop_shelf_id=shelf_id,
                shop_id=shop_id,
                title="Shelf",
                item_limit=7,
                created_at=now,
                updated_at=now,
            )
        )
        stored_shelf = await ShopShelf.get_by_id(shelf_id)
        assert stored_shelf is not None
        assert stored_shelf.item_limit == 7

        _ = await ShopBanner.create(
            ShopBanner(
                shop_banner_id=banner_id,
                shop_id=shop_id,
                title="Banner",
                display_window={"from": "10:00"},
                created_at=now,
                updated_at=now,
            )
        )
        stored_banner = await ShopBanner.get_by_id(banner_id)
        assert stored_banner is not None
        assert stored_banner.display_window == {"from": "10:00"}

        _ = await ShopPromo.create(
            ShopPromo(
                shop_promo_id=promo_id,
                shop_id=shop_id,
                name="Promo",
                stacking=PromoStacking.ALL,
                active_window={"days": ["mon"]},
                condition={"type": "always"},
                action={"type": "percent_order"},
                created_at=now,
                updated_at=now,
            )
        )
        stored_promo = await ShopPromo.get_by_id(promo_id)
        assert stored_promo is not None
        assert stored_promo.active_window == {"days": ["mon"]}
    finally:
        _ = await VectorDocument.delete_by_namespace_and_document_id(
            rag_namespace, source_document_id
        )
        _ = await AIModelRecord.objects.filter(ai_model_id=f"{provider}:{model_id}").delete()
        _ = await NetworkleTask.objects.filter(task_id=task_id).delete()
        _ = await AccessRequest.objects.filter(access_request_id=access_request_id).delete()
        _ = await NetworkleSuggest.objects.filter(suggest_id=suggest_id).delete()
        _ = await SyncMessageContent.objects.filter(content_id=content_id).delete()
        _ = await SyncChannel.objects.filter(channel_id=channel_id).delete()
        _ = await SyncChannel.objects.filter(channel_id=direct_id).delete()
        _ = await WorkQueue.objects.filter(work_queue_id=queue_id).delete()
        _ = await ShopShelf.objects.filter(shop_shelf_id=shelf_id).delete()
        _ = await ShopBanner.objects.filter(shop_banner_id=banner_id).delete()
        _ = await ShopPromo.objects.filter(shop_promo_id=promo_id).delete()
