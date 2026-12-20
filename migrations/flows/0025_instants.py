"""Строгие моменты времени в flows."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0024_builtin_contracts"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "a2a_artifact_projections": ("created_at", "updated_at"),
        "a2a_task_event_dedup": ("created_at", "published_at"),
        "a2a_task_messages": ("created_at",),
        "a2a_task_projections": ("completed_at", "created_at", "status_timestamp", "updated_at"),
        "activity_attempts": ("completed_at", "lease_until", "scheduled_at", "started_at"),
        "activity_tasks": ("created_at",),
        "chat_projects": ("created_at",),
        "client_tool_waves": ("claim_until", "closed_at", "deadline_at", "parked_at"),
        "evaluation_annotations": ("created_at", "updated_at"),
        "evaluation_baselines": ("created_at", "updated_at"),
        "evaluation_case_runs": ("created_at", "finished_at", "started_at", "updated_at"),
        "evaluation_cases": ("created_at", "updated_at"),
        "evaluation_gate_policies": ("archived_at", "created_at", "updated_at"),
        "evaluation_gate_results": ("created_at",),
        "evaluation_monitor_observations": ("sampled_at",),
        "evaluation_monitors": ("created_at", "updated_at"),
        "evaluation_pairwise_judgments": ("created_at",),
        "evaluation_rubric_versions": ("created_at",),
        "evaluation_rubrics": ("archived_at", "created_at", "updated_at"),
        "evaluation_run_events": ("created_at",),
        "evaluation_run_jobs": ("created_at", "enqueued_at", "updated_at"),
        "evaluation_runs": ("created_at", "finished_at", "started_at", "updated_at"),
        "evaluation_suite_versions": ("created_at",),
        "evaluation_suites": ("archived_at", "created_at", "updated_at"),
        "execution_branches": ("created_at",),
        "flow_dispatches": ("deliver_at",),
        "flow_ui_share_grants": ("created_at", "expires_at", "revoked_at"),
        "flows": ("created_at", "last_health_check", "updated_at"),
        "mcp_catalog": ("last_crawled_at", "last_verified_at"),
        "mcp_server_branding": ("updated_at",),
        "mcp_servers": ("last_sync_at", "override_locked_at"),
        "nodes": ("created_at", "updated_at"),
        "resources": ("created_at", "updated_at"),
        "tool_tag_groups": ("updated_at",),
        "workflow_events": ("created_at",),
        "workflow_instances": ("created_at", "last_event_at", "updated_at"),
        "workflow_snapshots": ("created_at",),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
