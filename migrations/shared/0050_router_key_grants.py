"""Bind each application grant to its exact model and methods."""

from oxyde.migrations import MigrationContext

depends_on = "0049_rag_index_schedule"


def upgrade(ctx: MigrationContext) -> None:
    # Multiple models AND methods could silently grant never-published pairs.
    # Leave such keys for owner review instead of inferring access from today's catalog.
    ctx.execute("""
        DO $$
        BEGIN
            LOCK TABLE api_keys IN SHARE ROW EXCLUSIVE MODE;
            IF EXISTS (
                SELECT FROM api_keys WHERE router_policy IS NOT NULL
                    AND NOT (router_policy ? 'grants') AND NOT revoked
                    AND jsonb_array_length(router_policy->'models') > 1
                    AND jsonb_array_length(router_policy->'methods') > 1
            ) THEN
                RAISE EXCEPTION 'Review multi-model multi-method Router keys before migration 0050';
            END IF;
            UPDATE api_keys SET router_policy =
                (router_policy - 'models' - 'methods') || jsonb_build_object('grants', (
                    SELECT jsonb_object_agg(model, router_policy->'methods')
                    FROM jsonb_array_elements_text(router_policy->'models') AS selected(model)
                ))
            WHERE router_policy IS NOT NULL AND NOT (router_policy ? 'grants');
        END $$;
    """)


def downgrade(ctx: MigrationContext) -> None:
    _ = ctx
    raise RuntimeError("Independent model and method lists could expand application access.")
