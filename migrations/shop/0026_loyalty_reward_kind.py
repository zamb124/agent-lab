"""Reconcile databases where 0021 recorded reward_kind as varchar."""

from oxyde.migrations import MigrationContext

depends_on = "0025_order_terms"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        DO $repair$
        DECLARE
            column_type regtype;
            reward_type regtype := to_regtype('shop_loyalty_reward_kind_enum');
        BEGIN
            SELECT atttypid INTO STRICT column_type FROM pg_attribute
            WHERE attrelid = 'shop_loyalty_programs'::regclass
              AND attname = 'reward_kind' AND NOT attisdropped;

            IF reward_type IS NULL THEN
                CREATE TYPE shop_loyalty_reward_kind_enum AS ENUM ('discount_minor', 'discount_percent');
            ELSIF (SELECT array_agg(enumlabel::text ORDER BY enumsortorder)
                   FROM pg_enum WHERE enumtypid = reward_type)
                   IS DISTINCT FROM ARRAY['discount_minor', 'discount_percent'] THEN
                RAISE EXCEPTION 'Unexpected Shop loyalty reward enum';
            ELSIF column_type = reward_type THEN
                RETURN;
            END IF;

            IF column_type <> 'varchar'::regtype THEN
                RAISE EXCEPTION 'Unexpected shop_loyalty_programs.reward_kind type %', column_type;
            END IF;
            PERFORM set_config('lock_timeout', '3s', true);
            ALTER TABLE shop_loyalty_programs
                ALTER COLUMN reward_kind DROP DEFAULT,
                ALTER COLUMN reward_kind TYPE shop_loyalty_reward_kind_enum
                    USING reward_kind::text::shop_loyalty_reward_kind_enum,
                ALTER COLUMN reward_kind SET DEFAULT 'discount_minor';
        END
        $repair$
    """)
