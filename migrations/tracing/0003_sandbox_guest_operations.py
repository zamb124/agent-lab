"""Операции биллинга фермы в spans: guest_runtime.* → sandbox.guest.*."""

depends_on = "0002_drop_storage"

_PAIRS = (
    ("guest_runtime.session_usage", "sandbox.guest.session_usage"),
    ("guest_runtime.build_usage", "sandbox.guest.build_usage"),
    ("guest_runtime.start", "sandbox.guest.start"),
)


def upgrade(ctx):
    """Переименование operation_name у spans биллинга фермы."""
    for old, new in _PAIRS:
        ctx.execute(f"UPDATE spans SET operation_name = '{new}' WHERE operation_name = '{old}'")


def downgrade(ctx):
    """Вернуть operation_name guest_runtime.*."""
    for old, new in _PAIRS:
        ctx.execute(f"UPDATE spans SET operation_name = '{old}' WHERE operation_name = '{new}'")
