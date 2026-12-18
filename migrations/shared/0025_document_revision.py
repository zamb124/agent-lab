"""Снимки принадлежат документу и не занимают отдельного места в дереве каталогов."""

depends_on = "0024_project_branch"


def _replace_catalog_check(ctx, kinds):
    ctx.execute(
        "ALTER TABLE files DROP CONSTRAINT files_catalog_required_chk, "
        "ADD CONSTRAINT files_catalog_required_chk "
        "CHECK ((catalog_id IS NULL) = (source_kind IN (" + kinds + ")))"
    )


_WITHOUT_CATALOG = "'', 'generated_ephemeral', 'platform_auxiliary', 'stock_entity'"


def upgrade(ctx):
    _replace_catalog_check(ctx, _WITHOUT_CATALOG + ", 'document_revision'")


def downgrade(ctx):
    """Отказ при наличии снимков защищает сохранённые версии от потери."""
    _replace_catalog_check(ctx, _WITHOUT_CATALOG)
