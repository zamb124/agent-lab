"""Разделение публикаций Code Agent по компаниям и веткам графа."""

depends_on = "0023_project_settings"


def upgrade(ctx):
    ctx.execute("ALTER TABLE sandbox_guests ADD COLUMN branch_id text NOT NULL DEFAULT 'default'")
    ctx.execute("ALTER TABLE sandbox_guests ALTER COLUMN branch_id DROP DEFAULT")
    ctx.execute("""
        UPDATE sandbox_guests
        SET sandbox_guest_id = encode(sha256(convert_to(
            length(company_id)::text || ':' || company_id ||
            length(flow_id)::text || ':' || flow_id ||
            length(branch_id)::text || ':' || branch_id ||
            length(node_id)::text || ':' || node_id, 'UTF8')), 'hex')
    """)


def downgrade(ctx):
    ctx.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM sandbox_guests WHERE branch_id <> 'default') THEN
                RAISE EXCEPTION 'Cannot collapse branch-specific project publications';
            END IF;
        END $$
    """)
    ctx.execute("UPDATE sandbox_guests SET sandbox_guest_id = flow_id || ':' || node_id")
    ctx.execute("ALTER TABLE sandbox_guests DROP COLUMN branch_id")
