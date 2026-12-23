"""Индексы живого обхода должны быть известны воркеру до запуска pytest."""

import json
import os
from enum import StrEnum
from pathlib import Path

from core.ai.router_flow import ProxyScope
from core.ai.router_routes import FlowPoolGrant
from core.models.identity_models import SYSTEM_COMPANY_ID
from tests.fixtures.system_admin import TEST_SYSTEM_ADMIN_USER_ID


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


def crawl_pool_grants() -> str:
    grants = [
        FlowPoolGrant(
            company_id=SYSTEM_COMPANY_ID, user_id=TEST_SYSTEM_ADMIN_USER_ID,
            project_id="search", egress="direct",
            proxy_scope=ProxyScope(kind="crawl_enrichment", namespace="default", resource_id=case.slug),
        )
        for case in CrawlIndex
    ]
    return json.dumps([grant.model_dump(mode="json", exclude_none=True) for grant in grants])
