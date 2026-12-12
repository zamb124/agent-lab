"""Заявка лендинга хранит атрибуцию источника: utm-метки, referer и путь входа."""

from oxyde.migrations.context import MigrationContext

depends_on = "0019_sandbox_guest_billing"

_COLUMNS = (
    ("utm_source", 200),
    ("utm_medium", 200),
    ("utm_campaign", 200),
    ("utm_term", 200),
    ("utm_content", 200),
    ("referer_host", 200),
    ("landing_path", 500),
)


def _string_column(name: str, length: int) -> dict[str, object]:
    return {
        "name": name,
        "column_type": {"kind": "string", "length": length},
        "db_type": None,
        "nullable": True,
        "primary_key": False,
        "unique": False,
        "default": None,
        "auto_increment": False,
        "max_length": length,
        "max_digits": None,
        "decimal_places": None,
    }


def upgrade(ctx: MigrationContext) -> None:
    """Семь nullable string-колонок атрибуции."""
    for name, length in _COLUMNS:
        ctx.add_column("lead_requests", _string_column(name, length))


def downgrade(ctx: MigrationContext) -> None:
    """Убрать колонки атрибуции."""
    for name, _length in _COLUMNS:
        ctx.drop_column("lead_requests", name)
