"""Строгие моменты времени в search."""

from oxyde.migrations import MigrationContext

from core.db.instant_migration import migrate_instants

depends_on = "0001_initial"


def upgrade(ctx: MigrationContext) -> None:
    migrate_instants(ctx, utc={
        "crawl_domains": ("created_at", "last_crawled_at", "last_discovered_at", "next_crawl_after", "updated_at"),
        "crawl_jobs": ("finished_at", "started_at"),
        "crawl_profiles": ("created_at", "updated_at"),
        "crawl_urls": ("created_at", "last_crawled_at", "next_retry_after", "updated_at"),
        "search_indexes": ("created_at", "updated_at"),
    }, unzoned={
        "crawl_urls": ("sitemap_lastmod",),
    })


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Removing offsets is unsafe. Restore the verified snapshot instead.")
