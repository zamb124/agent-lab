"""Settlement-документы компаний: guest_runtime.* → sandbox.guest.*."""

depends_on = "0018_sandbox_guests"

_PAIRS = (
    ("guest_runtime.session_usage", "sandbox.guest.session_usage"),
    ("guest_runtime.build_usage", "sandbox.guest.build_usage"),
    ("guest_runtime.start", "sandbox.guest.start"),
    ("guest_runtime_session_seconds", "sandbox_guest_session_seconds"),
    ("guest_runtime_build_seconds", "sandbox_guest_build_seconds"),
    ("guest_runtime_start", "sandbox_guest_start"),
)


def upgrade(ctx):
    """Переименование операций в settlement-документах."""
    expr = "document::text"
    for old, new in _PAIRS:
        expr = f"replace({expr}, '{old}', '{new}')"
    ctx.execute(
        f"UPDATE billing_settlement_rules SET document = ({expr})::json WHERE document::text LIKE '%guest_runtime%'"
    )


def downgrade(ctx):
    """Вернуть операции guest_runtime.* в документах."""
    expr = "document::text"
    for old, new in _PAIRS:
        expr = f"replace({expr}, '{new}', '{old}')"
    ctx.execute(
        f"UPDATE billing_settlement_rules SET document = ({expr})::json WHERE document::text LIKE '%sandbox.guest%'"
    )
