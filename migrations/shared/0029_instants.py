"""Строгие моменты времени в shared."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0028_guest_languages"


def upgrade(ctx: MigrationContext) -> None:
    # 0018 переименовала таблицу и PK прямым SQL. Дополняем только replay.
    if ctx.dialect != "postgres":
        ctx.rename_table("guest_runtimes", "sandbox_guests")
        ctx.rename_column("sandbox_guests", "guest_runtime_id", "sandbox_guest_id")
        for field in ("flow_id", "node_id", "company_id", "build_status"):
            ctx.drop_index("sandbox_guests", f"guest_runtimes_{field}_idx")
            ctx.create_index("sandbox_guests", {
                "name": f"sandbox_guests_{field}_idx", "fields": [field], "unique": False, "method": None,
            })
        # 0023 и 0024 уже применены к переименованной таблице PostgreSQL.
        ctx.drop_column("sandbox_guests", "egress_hosts")
        ctx.add_column("sandbox_guests", {
            "name": "branch_id", "column_type": {"kind": "string"}, "nullable": False,
            "primary_key": False, "unique": False, "auto_increment": False, "default": None,
            "db_type": None, "max_length": None, "max_digits": None, "decimal_places": None,
        })
    migrate_instants(ctx, utc={
        "a2a_pending_calls": ("consumed_at", "created_at", "deadline_at", "updated_at"),
        "a2a_pending_joins": ("created_at", "deadline_at", "updated_at"),
        "ai_models": ("last_seen_at",),
        "api_keys": ("created_at", "last_used"),
        "auth_sessions": ("created_at", "last_activity"),
        "calendar_events": ("created_at", "end_at", "start_at", "updated_at"),
        "catalog_barcodes": ("created_at",),
        "catalog_product_overrides": ("created_at", "updated_at"),
        "catalog_products": ("created_at", "updated_at"),
        "companies": ("billing_period_start", "created_at", "updated_at"),
        "company_mail_connections": ("created_at", "updated_at"),
        "company_voice_providers": ("updated_at",),
        "cookie_consents": ("created_at",),
        "customer_addresses": ("created_at", "last_used_at"),
        "customer_identities": ("created_at", "last_used_at", "updated_at"),
        "customers": ("created_at", "last_login_at", "updated_at"),
        "datasource_connections": ("created_at", "updated_at"),
        "datasource_connectors": ("created_at", "updated_at"),
        "document_catalogs": ("authz_synced_at", "created_at", "rag_index_updated_at", "updated_at"),
        "embed_configs": ("created_at", "last_used_at", "updated_at"),
        "exchange_rates": ("fetched_at",),
        "files": ("authz_synced_at", "created_at", "deleted_at", "expires_at", "updated_at"),
        "sandbox_guests": ("updated_at",),
        "integration_credentials": ("created_at", "expires_at", "updated_at"),
        "lead_requests": ("created_at",),
        "llm_model_scores": ("created_at", "updated_at"),
        "mail_messages": ("created_at", "date_at", "synced_at", "updated_at"),
        "mailbox_bindings": ("created_at", "updated_at"),
        "mailbox_folders": ("updated_at",),
        "mailbox_sync_cursors": ("last_attempt_at", "last_error_at", "last_reconcile_at", "last_synced_at"),
        "namespaces": ("created_at", "updated_at"),
        "object_storages": ("created_at", "updated_at", "verified_at"),
        "payment_notifications": ("created_at",),
        "payment_transactions": ("completed_at", "created_at"),
        "platform_short_links": ("created_at", "expires_at"),
        "pronunciation_rules": ("created_at", "updated_at"),
        "provider_litserve_models": ("created_at", "updated_at"),
        "push_subscriptions": ("created_at", "last_used_at"),
        "sandbox_programs": ("created_at",),
        "scheduler_tasks": ("created_at", "last_run_at", "next_run_at", "run_at", "updated_at"),
        "storage_migrations": ("created_at", "updated_at"),
        "storage_routes": ("updated_at",),
        "usage": ("timestamp",),
        "user_badges": ("created_at",),
        "users": ("created_at", "updated_at"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
