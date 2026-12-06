"""guest_runtimes → sandbox_guests: слот code_agent принадлежит домену sandbox."""

depends_on = "0017_ai_model_payload"


def upgrade(ctx):
    """Rename таблицы, первичного ключа и индексов."""
    ctx.execute("ALTER TABLE guest_runtimes RENAME TO sandbox_guests")
    ctx.execute("ALTER TABLE sandbox_guests RENAME COLUMN guest_runtime_id TO sandbox_guest_id")
    ctx.execute("ALTER INDEX guest_runtimes_flow_id_idx RENAME TO sandbox_guests_flow_id_idx")
    ctx.execute("ALTER INDEX guest_runtimes_node_id_idx RENAME TO sandbox_guests_node_id_idx")
    ctx.execute("ALTER INDEX guest_runtimes_company_id_idx RENAME TO sandbox_guests_company_id_idx")
    ctx.execute("ALTER INDEX guest_runtimes_build_status_idx RENAME TO sandbox_guests_build_status_idx")


def downgrade(ctx):
    """Вернуть имена guest_runtimes."""
    ctx.execute("ALTER INDEX sandbox_guests_build_status_idx RENAME TO guest_runtimes_build_status_idx")
    ctx.execute("ALTER INDEX sandbox_guests_company_id_idx RENAME TO guest_runtimes_company_id_idx")
    ctx.execute("ALTER INDEX sandbox_guests_node_id_idx RENAME TO guest_runtimes_node_id_idx")
    ctx.execute("ALTER INDEX sandbox_guests_flow_id_idx RENAME TO guest_runtimes_flow_id_idx")
    ctx.execute("ALTER TABLE sandbox_guests RENAME COLUMN sandbox_guest_id TO guest_runtime_id")
    ctx.execute("ALTER TABLE sandbox_guests RENAME TO guest_runtimes")
