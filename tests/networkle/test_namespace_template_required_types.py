"""Инварианты шаблонов пространств: note и task."""

from apps.networkle.system_templates import (
    NAMESPACE_TEMPLATE_SEEDS,
    REQUIRED_NAMESPACE_TEMPLATE_TYPE_IDS,
)
from tests.networkle.builders import seed_by_id


def test_every_namespace_template_seed_has_note_and_task() -> None:
    for seed in NAMESPACE_TEMPLATE_SEEDS:
        template_id = seed["template_id"]
        type_ids = {type_spec["type_id"] for type_spec in seed["types"]}
        missing = REQUIRED_NAMESPACE_TEMPLATE_TYPE_IDS - type_ids
        assert not missing, f"template {template_id} missing types: {sorted(missing)}"


def test_sales_seed_includes_contact_and_task() -> None:
    sales = seed_by_id("sales")
    type_ids = {type_spec["type_id"] for type_spec in sales["types"]}
    assert "contact" in type_ids
    assert "task" in type_ids


