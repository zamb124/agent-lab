"""Store the full canonical UTF-8 envelope, including all terms and appendices."""

from oxyde.migrations import MigrationContext

depends_on = "0057_legal_records"


def upgrade(ctx: MigrationContext) -> None:
    ctx.alter_column("legal_records", "body", column_type={"kind": "string"}, db_type="TEXT")


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Reducing the column size would truncate the archived terms")
