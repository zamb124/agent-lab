"""Exact RUB and one append-only transfer per effect. Forward repair only."""

from oxyde.migrations import MigrationContext

depends_on = "0065_receipt_check"


def upgrade(ctx: MigrationContext) -> None:
    # Preserve the shortest round-tripping value, including fractions of a kopeck.
    # A direct PostgreSQL float8 -> numeric conversion drops significant digits.
    ctx.execute("SET LOCAL extra_float_digits = 3")
    for table, field in (
        ("companies", "balance"),
        ("companies", "current_month_spent"),
        ("payment_transactions", "amount"),
        ("usage", "cost"),
    ):
        ctx.execute(
            f"ALTER TABLE {table} ALTER COLUMN {field} TYPE NUMERIC USING {field}::text::numeric"
        )
        ctx.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {field}_finite "
            + f"CHECK ({field} NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric))"
        )
    ctx.execute("""
        ALTER TABLE payment_transactions ADD CONSTRAINT payment_in_whole_kopecks
          CHECK (amount > 0 AND amount = trunc(amount, 2))
    """)
    ctx.create_table(
        "balance_entries",
        fields=[
            {
                "name": "entry_id",
                "column_type": {"kind": "string"},
                "db_type": None,
                "nullable": False,
                "primary_key": True,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "company_id",
                "column_type": {"kind": "string"},
                "db_type": None,
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "position",
                "column_type": {"kind": "big_integer"},
                "db_type": "BIGINT",
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "kind",
                "column_type": {"kind": "string"},
                "db_type": None,
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "reference",
                "column_type": {"kind": "string"},
                "db_type": None,
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "actor_id",
                "column_type": {"kind": "string"},
                "db_type": None,
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "delta",
                "column_type": {"kind": "decimal"},
                "db_type": "NUMERIC",
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "balance_after",
                "column_type": {"kind": "decimal"},
                "db_type": "NUMERIC",
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "spent_after",
                "column_type": {"kind": "decimal"},
                "db_type": "NUMERIC",
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "period_start",
                "column_type": {"kind": "date_time_utc"},
                "db_type": "TIMESTAMPTZ",
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
            {
                "name": "created_at",
                "column_type": {"kind": "date_time_utc"},
                "db_type": "TIMESTAMPTZ",
                "nullable": False,
                "primary_key": False,
                "unique": False,
                "default": None,
                "auto_increment": False,
                "max_length": None,
                "max_digits": None,
                "decimal_places": None,
            },
        ],
        indexes=[
            {
                "name": "balance_entries_company_id_position_idx",
                "fields": ["company_id", "position"],
                "unique": True,
                "method": None,
            },
            {
                "name": "balance_entries_company_id_kind_reference_idx",
                "fields": ["company_id", "kind", "reference"],
                "unique": True,
                "method": None,
            },
            {
                "name": "balance_entries_kind_created_at_idx",
                "fields": ["kind", "created_at"],
                "unique": False,
                "method": None,
            },
        ],
    )
    ctx.add_column(
        "companies",
        {
            "name": "balance_version",
            "column_type": {"kind": "big_integer"},
            "db_type": "BIGINT",
            "nullable": False,
            "primary_key": False,
            "unique": False,
            "default": "0",
            "auto_increment": False,
            "max_length": None,
            "max_digits": None,
            "decimal_places": None,
        },
    )
    ctx.alter_column(
        "companies", "balance", column_type={"kind": "decimal"}, db_type="NUMERIC", default="50"
    )
    ctx.alter_column(
        "companies",
        "current_month_spent",
        column_type={"kind": "decimal"},
        db_type="NUMERIC",
        default="0",
    )
    ctx.alter_column(
        "payment_transactions", "amount", column_type={"kind": "decimal"}, db_type="NUMERIC"
    )
    ctx.alter_column(
        "usage", "cost", column_type={"kind": "decimal"}, db_type="NUMERIC", default="0"
    )
    ctx.execute("""
        ALTER TABLE balance_entries ADD CONSTRAINT valid_transfer CHECK (
            length(trim(reference)) > 0 AND length(trim(actor_id)) > 0
            AND delta NOT IN ('NaN'::numeric,'Infinity'::numeric,'-Infinity'::numeric)
            AND ((position=0 AND kind='opening' AND delta=balance_after)
              OR (position>0 AND (
                   (kind='period' AND delta=0) OR (kind='usage' AND delta<0)
                   OR (kind='refund' AND delta<0 AND delta=trunc(delta,2))
                   OR (kind IN ('grant','invoice','tinkoff') AND delta>0 AND delta=trunc(delta,2))
              )))
        )
    """)
    ctx.execute("""
        INSERT INTO balance_entries
          (entry_id,company_id,position,kind,reference,actor_id,delta,balance_after,spent_after,period_start,created_at)
        SELECT gen_random_uuid()::text,company_id,0,'opening',company_id,'migration:0066',
               balance,balance,current_month_spent,billing_period_start,transaction_timestamp()
          FROM companies
    """)
    ctx.execute("""
        CREATE FUNCTION billing_open_company() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.balance_version <> 0 THEN RAISE EXCEPTION 'Invalid opening version'; END IF;
            INSERT INTO balance_entries
              (entry_id,company_id,position,kind,reference,actor_id,delta,balance_after,spent_after,period_start,created_at)
            VALUES (gen_random_uuid()::text,NEW.company_id,0,'opening',NEW.company_id,'registration',
                    NEW.balance,NEW.balance,NEW.current_month_spent,NEW.billing_period_start,clock_timestamp());
            RETURN NEW;
        END $$
    """)
    ctx.execute("""
        CREATE TRIGGER billing_open AFTER INSERT ON companies
        FOR EACH ROW EXECUTE FUNCTION billing_open_company()
    """)
    ctx.execute("""
        CREATE FUNCTION billing_guard_projection() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.company_id <> OLD.company_id OR NEW.balance_version <> OLD.balance_version+1 OR NOT EXISTS (
                SELECT 1 FROM balance_entries e
                WHERE e.company_id=OLD.company_id AND e.position=NEW.balance_version
                  AND e.balance_after=NEW.balance AND e.spent_after=NEW.current_month_spent
                  AND e.period_start=NEW.billing_period_start AND e.delta+OLD.balance=NEW.balance
                  AND CASE WHEN e.kind='period' THEN
                      NEW.billing_period_start>OLD.billing_period_start AND NEW.current_month_spent=0
                      AND NEW.billing_period_start=date_trunc('month', NEW.billing_period_start, 'UTC')
                  ELSE
                      NEW.billing_period_start=OLD.billing_period_start AND
                      NEW.current_month_spent=OLD.current_month_spent-CASE WHEN e.kind='usage' THEN e.delta ELSE 0 END
                  END
            ) THEN RAISE EXCEPTION 'Balance update requires a matching ledger entry'; END IF;
            RETURN NEW;
        END $$
    """)
    ctx.execute("""
        CREATE TRIGGER billing_guard BEFORE UPDATE OF company_id,balance,current_month_spent,
            billing_period_start,balance_version ON companies
        FOR EACH ROW WHEN ((OLD.company_id,OLD.balance,OLD.current_month_spent,OLD.billing_period_start,OLD.balance_version)
            IS DISTINCT FROM (NEW.company_id,NEW.balance,NEW.current_month_spent,NEW.billing_period_start,NEW.balance_version))
        EXECUTE FUNCTION billing_guard_projection()
    """)
    ctx.execute("""
        CREATE FUNCTION billing_apply_transfer() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.position = 0 THEN
                IF NOT EXISTS (SELECT 1 FROM companies WHERE company_id=NEW.company_id AND balance_version=0
                    AND balance=NEW.balance_after AND current_month_spent=NEW.spent_after
                    AND billing_period_start=NEW.period_start)
                THEN RAISE EXCEPTION 'Unmatched opening'; END IF;
                RETURN NEW;
            END IF;
            IF NEW.kind='usage' THEN
                IF NOT EXISTS (SELECT 1 FROM usage WHERE usage_id=NEW.reference
                               AND company_id=NEW.company_id AND cost=-NEW.delta AND user_id=NEW.actor_id)
                THEN RAISE EXCEPTION 'Missing usage record'; END IF;
            ELSIF NEW.kind<>'period' THEN
                IF NOT EXISTS (SELECT 1 FROM payment_transactions p WHERE p.transaction_id=NEW.reference
                               AND p.company_id=NEW.company_id AND p.balance_applied AND p.amount=abs(NEW.delta)
                               AND CASE WHEN NEW.kind='refund' THEN p.status='refunded' AND p.payment_provider='tinkoff'
                                        ELSE p.status='success' AND p.payment_provider::text=NEW.kind END)
                THEN RAISE EXCEPTION 'Missing payment evidence'; END IF;
            END IF;
            UPDATE companies SET balance=NEW.balance_after, current_month_spent=NEW.spent_after,
                   billing_period_start=NEW.period_start, balance_version=NEW.position
              WHERE company_id=NEW.company_id AND balance_version=NEW.position-1;
            IF NOT FOUND THEN RAISE EXCEPTION 'Non-sequential transfer'; END IF;
            RETURN NEW;
        END $$
    """)
    ctx.execute("""
        CREATE TRIGGER billing_apply AFTER INSERT ON balance_entries
        FOR EACH ROW EXECUTE FUNCTION billing_apply_transfer()
    """)
    ctx.execute("""
        CREATE FUNCTION billing_reject_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Financial history is append-only'; END $$
    """)
    ctx.execute("""
        CREATE TRIGGER billing_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON balance_entries
        FOR EACH STATEMENT EXECUTE FUNCTION billing_reject_rewrite()
    """)
    # One physical transfer, two equal opposite legs. Rollover is a marker, never a movement.
    ctx.execute("""
        CREATE VIEW balance_postings AS
        SELECT e.entry_id,e.company_id,e.position,e.kind,e.reference,e.actor_id,e.created_at,
               leg.account,leg.amount,'RUB' AS currency
          FROM balance_entries e
          CROSS JOIN LATERAL (VALUES
            ('company',e.delta),
            (CASE WHEN e.kind='refund' THEN 'tinkoff' ELSE e.kind END,-e.delta)
          ) AS leg(account,amount)
         WHERE e.delta<>0
    """)


def downgrade(ctx: MigrationContext) -> None:
    _ = ctx
    raise RuntimeError("Preserve financial history with a forward migration")
