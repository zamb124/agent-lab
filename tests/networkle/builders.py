from __future__ import annotations

from datetime import date

from apps.networkle.models.task import NetworkleTask
from apps.networkle.system_templates import NAMESPACE_TEMPLATE_SEEDS, NamespaceTemplateSeed
from core.context import clear_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User


async def insert_task(
    task: NetworkleTask,
    company_id: str,
    namespace: str,
    user_id: str,
) -> None:
    ctx = Context(
        user=User(user_id=user_id, name="Test"),
        active_company=Company(company_id=company_id, name="System"),
        channel="test",
        active_namespace=namespace,
    )
    set_context(ctx)
    try:
        _ = await NetworkleTask.create(task)
    finally:
        clear_context()


def seed_by_id(template_id: str) -> NamespaceTemplateSeed:
    for seed in NAMESPACE_TEMPLATE_SEEDS:
        if seed["template_id"] == template_id:
            return seed
    raise AssertionError(f"seed {template_id!r} not registered")


def isolated_note_date(unique_id: str) -> str:
    day_offset = int(unique_id[:8], 16) % 20_000
    return date.fromordinal(date(2090, 1, 1).toordinal() + day_offset).isoformat()
