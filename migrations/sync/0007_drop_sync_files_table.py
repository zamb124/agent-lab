"""Files owns recording metadata. Keep the opaque file ID on the meeting."""

from oxyde.migrations import MigrationContext

depends_on = "0006_instants"


def upgrade(ctx: MigrationContext) -> None:
    # Refuse to discard unmatched historical references. Reconcile with Files before release.
    ctx.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM sync_files f
                WHERE NOT EXISTS (
                    SELECT 1 FROM sync_call_recordings r
                    WHERE r.company_id = f.company_id AND r.raw_file_id = f.file_id
                      AND r.status = 'uploaded' AND f.file_size > 0
                )
            ) THEN
                RAISE EXCEPTION 'Unmatched Sync file metadata. Reconcile recording IDs with Files.';
            END IF;
        END $$;
    """)
    ctx.execute("""
        CREATE UNIQUE INDEX sync_one_open_call_per_channel ON sync_calls (channel_id)
        WHERE status IN ('ringing', 'active')
    """)
    ctx.execute("""
        CREATE UNIQUE INDEX sync_one_active_recording_per_call ON sync_call_recordings (call_id)
        WHERE status IN ('requested', 'recording')
    """)
    ctx.drop_table("sync_files")


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Restore the verified pre-migration snapshot to recover historical file metadata.")
