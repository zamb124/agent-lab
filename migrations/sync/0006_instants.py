"""Строгие моменты времени в sync."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0005_create_sync_channel_invites_table"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "sync_call_links": ("created_at", "expires_at"),
        "sync_call_participants": ("joined_at", "left_at"),
        "sync_call_recordings": ("created_at", "ended_at", "started_at"),
        "sync_call_speech_egress_tracks": ("created_at",),
        "sync_calls": ("created_at", "ended_at", "started_at"),
        "sync_channel_company_grants": ("created_at",),
        "sync_channel_invites": ("created_at", "updated_at"),
        "sync_channel_members": ("last_read_at",),
        "sync_channels": ("created_at",),
        "sync_files": ("created_at",),
        "sync_messages": ("deleted_at", "edited_at", "sent_at"),
        "sync_threads": ("created_at",),
    }, unzoned={
        "sync_call_links": ("scheduled_end_at", "scheduled_start_at"),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
