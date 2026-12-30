"""Keep import provenance separate from editable and searchable note attributes."""

depends_on = "0012_namespace_template_keys"


def upgrade(ctx):
    ctx.add_column("networkle_entities", {
        "name": "attachment_import",
        "column_type": {"kind": "json_binary"},
        "db_type": "JSONB",
        "nullable": False,
        "primary_key": False,
        "unique": False,
        "default": "'{}'::jsonb",
        "auto_increment": False,
    })


def downgrade(ctx):
    ctx.drop_column("networkle_entities", "attachment_import")
