"""Ключ заявки и предложения совпадает с именем поля."""

depends_on = "0003_relationships_unique"


def upgrade(ctx):
    """request_id → access_request_id, id → suggest_id."""
    ctx.execute(
        "ALTER TABLE access_requests RENAME COLUMN request_id TO access_request_id"
    )
    ctx.execute("ALTER TABLE networkle_suggests RENAME COLUMN id TO suggest_id")


def downgrade(ctx):
    """Вернуть прежние имена колонок."""
    ctx.execute("ALTER TABLE networkle_suggests RENAME COLUMN suggest_id TO id")
    ctx.execute(
        "ALTER TABLE access_requests RENAME COLUMN access_request_id TO request_id"
    )
