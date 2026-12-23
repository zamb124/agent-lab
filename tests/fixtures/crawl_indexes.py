"""Индексы живого обхода должны быть известны воркеру до запуска pytest."""

import os
from enum import StrEnum
from pathlib import Path


class CrawlIndex(StrEnum):
    SUMMARY = "summary"
    RECHECK = "recheck"
    BACKFILL = "backfill"

    @property
    def slug(self) -> str:
        run = Path(os.environ.get("TEST_RUN_DIR", "")).name
        return f"idx_crawl_{self.value}_{run[:12]}" if run else f"idx_crawl_{self.value}"


def crawl_taxonomy_files() -> dict[str, str]:
    return dict.fromkeys(["runet", *(case.slug for case in CrawlIndex)], "conf/crawl_taxonomies/runet.json")
