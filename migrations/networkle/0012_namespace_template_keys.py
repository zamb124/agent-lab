"""Enforce natural keys on namespace templates and their types.

Conflicting user content must be reconciled explicitly before upgrade.
"""

depends_on = "0011_create_memory_months_table"


def upgrade(ctx):
    ctx.create_index(
        "namespace_template_types",
        {
            "name": "namespace_template_types_template_key_type_id_idx",
            "fields": ["template_key", "type_id"],
            "unique": True,
            "method": None,
        },
    )
    ctx.create_index(
        "namespace_templates",
        {
            "name": "namespace_templates_company_id_template_id_idx",
            "fields": ["company_id", "template_id"],
            "unique": True,
            "method": None,
        },
    )


def downgrade(ctx):
    """Revert migration."""
    ctx.drop_index("namespace_templates", "namespace_templates_company_id_template_id_idx")
    ctx.drop_index("namespace_template_types", "namespace_template_types_template_key_type_id_idx")
