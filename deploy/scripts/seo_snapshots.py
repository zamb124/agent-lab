"""После смены реплик найти HTML, отрисованный через ещё доступную старую версию."""

import argparse
import asyncio
import re
from collections.abc import Sequence

from apps.frontend.config import FrontendSettings
from apps.frontend.seo.pages import (
    PUBLIC_PAGES,
    SEO_LOCALES,
    PublicPage,
    SeoLocale,
    localized_marketing_path,
)
from apps.frontend.services.seo_snapshot_service import SeoSnapshotService
from core.app.factory import prepare_service_settings
from core.app.spa import resolve_ui_static_dir
from core.di.kit import ProcessIdentity, ServiceDi
from core.di.platform import redis_client
from core.di.platform_brand import bind_brand_resolver
from core.di.process import open_di


class Options(argparse.Namespace):
    apply: bool = False
    require: str = ""
    paths: Sequence[str] = ()


class SnapshotCheck(SeoSnapshotService):
    async def verify(self, page: PublicPage, locale: SeoLocale, entry: str, options: Options) -> bool:
        # Нужен ключ текущего выпуска. Резервный снимок может скрыть неудачный прогрев.
        async def current() -> bool:
            html = await self._redis.get(self._cache_key(page.path, locale))
            return html is not None and entry in html and options.require in html

        if await current():
            return True
        path = "/" + localized_marketing_path(page.path, locale)
        if options.apply:
            await self._render_store(page, locale)
            if await current():
                print("updated", path)
                return True
        print("outdated", path)
        return False


class SnapshotDi(ServiceDi, recipes=(redis_client,)):
    snapshots: SnapshotCheck


async def main(options: Options) -> None:
    paths = set(options.paths)
    pages = [page for page in PUBLIC_PAGES if not paths or f"/{page.path}" in paths]
    if (paths and len(pages) != len(paths)) or (options.apply and not paths):
        raise SystemExit("Укажите пути из PUBLIC_PAGES без языкового префикса, например --apply / /about")

    settings, root, segment = prepare_service_settings(
        "frontend", FrontendSettings, documentation_gateway_prefix="frontend",
    )
    index = resolve_ui_static_dir(root / "apps/frontend/ui") / "index.html"
    template = index.read_text(encoding="utf-8")
    [entry] = [match.group() for match in re.finditer(r'src="/static/frontend/index\.js\?lx=[a-f0-9]{64}"', template)]

    pending = 0
    async with open_di(
        SnapshotDi, settings=settings, database=None,
        identity=ProcessIdentity(service_name="frontend", files_route_segment=segment),
        lifecycle=(bind_brand_resolver,),
    ) as di:
        for page in pages:
            for locale in SEO_LOCALES:
                if not await di.snapshots.verify(page, locale, entry, options):
                    pending += 1
    print("seo_snapshots", "checked", len(pages) * len(SEO_LOCALES), "pending", pending)
    if pending:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--apply", action="store_true", help="Обновить отставшие снимки выбранных страниц")
    _ = parser.add_argument("--require", default="", help="Обязательная строка в HTML обеих локалей")
    _ = parser.add_argument("paths", nargs="*", help="Пути из PUBLIC_PAGES, например / /about")
    asyncio.run(main(parser.parse_args(namespace=Options())))
