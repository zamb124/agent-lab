"""Общая подготовка данных тест-стека одним процессом вместо сида в каждом granian-воркере.

Вызывается из ``scripts.testing.stack up`` в две фазы:

- ``service_seed`` — до спауна процессов: reseed системной компании CRM.
  Granian-воркеры crm потом идут insert-only fast-path по ``CompanyMapping``
  вместо полного reseed под ``pg_advisory_lock`` в каждом процессе.
- ``service_seed after`` — после readiness стека: сид каталога flows и reconcile
  stale-задач CRM. Части сида ходят по HTTP в secrets/realtime/MCP-peers — на
  спаде старта они недоступны, сид не завершается и маркер не пишется, поэтому
  каждый воркер пересиживал каталог под локом. После readiness peers живы.

Сид каталога flows — ``scripts.testing.flows_bundle_seed``. Он бежит через тот же
``open_di`` + lifecycle-рецепты, что и ASGI-lifespan сервиса.
"""

import asyncio
import sys

from apps.crm.config import CRMSettings
from apps.crm.di import CrmDi
from apps.crm.main import crm_test_stack_reconcile, crm_test_stack_seed
from apps.flows.config import FlowSettings
from apps.flows.di import FlowsDi, bind_browser_preview_sessions
from core.app.factory import prepare_service_settings
from core.di import recipe
from core.di.kit import ProcessIdentity, Recipe
from core.di.platform_ai import bind_ai_platform
from core.di.platform_brand import bind_brand_resolver
from core.di.platform_push import bind_push_channels
from core.di.platform_redis import bind_platform_redis_stores
from core.di.platform_tokens import bind_membership_revocation_registry, bind_token_services
from core.di.platform_voice import bind_voice_resolver
from core.di.process import open_di
from scripts.testing.flows_bundle_seed import seed_testing_bundle


async def _seed_flows_bundle() -> None:
    settings, _project_root, files_segment = prepare_service_settings(
        "flows", FlowSettings, documentation_gateway_prefix=None
    )
    async with open_di(
        FlowsDi,
        settings=settings,
        identity=ProcessIdentity(
            service_name="flows", files_route_segment=files_segment
        ),
        database="flows_url",
        lifecycle=(
            bind_platform_redis_stores,
            bind_voice_resolver,
            bind_brand_resolver,
            bind_ai_platform,
            bind_token_services,
            bind_membership_revocation_registry,
            bind_push_channels,
            bind_browser_preview_sessions,
            recipe(seed_testing_bundle),
        ),
    ):
        pass


async def _run_crm(lifecycle: tuple[Recipe, ...]) -> None:
    settings, _project_root, files_segment = prepare_service_settings(
        "crm", CRMSettings, documentation_gateway_prefix=None
    )
    async with open_di(
        CrmDi,
        settings=settings,
        identity=ProcessIdentity(service_name="crm", files_route_segment=files_segment),
        database="crm_url",
        lifecycle=(
            bind_platform_redis_stores,
            bind_voice_resolver,
            bind_brand_resolver,
            bind_ai_platform,
            bind_token_services,
            bind_membership_revocation_registry,
            bind_push_channels,
            *lifecycle,
        ),
    ):
        pass


async def _main() -> None:
    if "after" in sys.argv[1:]:
        await _seed_flows_bundle()
        await _run_crm((recipe(crm_test_stack_reconcile),))
        return
    await _run_crm((recipe(crm_test_stack_seed),))


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()) or 0)
