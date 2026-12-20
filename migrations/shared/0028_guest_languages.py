"""Языковые среды файловых проектов Sandbox."""

depends_on = "0027_sandbox_time"


def upgrade(ctx):
    ctx.add_enum_value('guest_language_enum', 'go')
    ctx.add_enum_value('guest_language_enum', 'rust')
    ctx.add_enum_value('guest_language_enum', 'java')
    ctx.add_enum_value('guest_language_enum', 'ruby')
    ctx.add_enum_value('guest_language_enum', 'php')
    ctx.add_enum_value('guest_language_enum', 'dotnet')
    ctx.add_enum_value('guest_language_enum', 'generic')


def downgrade(ctx):
    raise RuntimeError("Published projects may depend on these guest languages")
