"""Durable map node type и execution policy columns."""

from oxyde.migrations import MigrationContext

depends_on = "0010_graph_node_type_key"

_NODE_TYPE_OLD_VALUES = [
    "llm_node",
    "code",
    "flow",
    "remote_flow",
    "external_api",
    "mcp",
    "datasource",
    "channel",
    "hitl_node",
    "reflection",
    "resource",
    "code_agent",
]
_NODE_TYPE_NEW_VALUES = [
    "llm_node",
    "code",
    "map",
    "flow",
    "remote_flow",
    "external_api",
    "mcp",
    "datasource",
    "channel",
    "hitl_node",
    "reflection",
    "resource",
    "code_agent",
]


def upgrade(ctx: MigrationContext):
    """Добавить NodeType.MAP и durable execution policy поля каталожной ноды."""
    ctx.alter_enum_type(
        "node_type_enum",
        old_values=_NODE_TYPE_OLD_VALUES,
        new_values=_NODE_TYPE_NEW_VALUES,
    )
    ctx.execute("ALTER TYPE node_type_enum ADD VALUE IF NOT EXISTS 'map' AFTER 'code'")
    ctx.add_column("nodes", {
        "name": "max_concurrency",
        "column_type": {"kind": "big_integer"},
        "db_type": None,
        "nullable": False,
        "primary_key": False,
        "unique": False,
        "default": "8",
        "auto_increment": False,
        "max_length": None,
        "max_digits": None,
        "decimal_places": None,
    })
    ctx.add_column("nodes", {
        "name": "failure_policy",
        "column_type": {"kind": "string", "length": None},
        "db_type": "TEXT",
        "nullable": False,
        "primary_key": False,
        "unique": False,
        "default": "'fail_fast'",
        "auto_increment": False,
        "max_length": None,
        "max_digits": None,
        "decimal_places": None,
    })
    ctx.add_column("nodes", {
        "name": "side_effect_policy",
        "column_type": {"kind": "string", "length": None},
        "db_type": "TEXT",
        "nullable": False,
        "primary_key": False,
        "unique": False,
        "default": "'non_idempotent'",
        "auto_increment": False,
        "max_length": None,
        "max_digits": None,
        "decimal_places": None,
    })


def downgrade(ctx: MigrationContext):
    """Убрать map enum value и policy columns."""
    ctx.drop_column("nodes", "side_effect_policy")
    ctx.drop_column("nodes", "failure_policy")
    ctx.drop_column("nodes", "max_concurrency")
    ctx.execute("ALTER TYPE node_type_enum RENAME TO node_type_enum_old")
    ctx.execute(
        "CREATE TYPE node_type_enum AS ENUM ("
        + ", ".join(repr(value) for value in _NODE_TYPE_OLD_VALUES)
        + ")"
    )
    ctx.execute(
        "ALTER TABLE nodes ALTER COLUMN node_type TYPE node_type_enum "
        + "USING node_type::text::node_type_enum"
    )
    ctx.execute("DROP TYPE node_type_enum_old")
    ctx.alter_enum_type(
        "node_type_enum",
        old_values=_NODE_TYPE_NEW_VALUES,
        new_values=_NODE_TYPE_OLD_VALUES,
    )
