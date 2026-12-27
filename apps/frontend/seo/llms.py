"""llms.txt платформы по llmstxt.org: разделы Pages / Docs / Blog / Optional."""

from __future__ import annotations

from apps.frontend.seo.ld_json import product_marketing_names, route_title
from apps.frontend.seo.pages import PUBLIC_PAGES, SeoLocale, localized_marketing_path
from core.config.models import PlatformBrandConfig
from core.identity.mcp_clients import (
    AI_CATALOG_PATH,
    PLUGIN_REPOSITORY,
    REGISTRY_NAME,
    REGISTRY_URL,
    RESOURCE_PATH,
    SERVER_CARD_PATH,
)


def _page_url(base_url: str, path: str, locale: SeoLocale) -> str:
    localized = localized_marketing_path(path, locale)
    return f"{base_url}/{localized}" if localized else f"{base_url}/"


def build_llms_txt(base_url: str, brand: PlatformBrandConfig) -> str:
    """Markdown-карта для LLM: ключевые страницы, полные тексты docs, блог, API."""
    platform_name = brand.platform_name
    packages = ""
    if brand.mcp_registry_auth:
        packages = (
            "## Agent integrations\n\n"
            f"- [Linnex MCP — память агента, RAG по документам, задачи, Wiki и Sync, витрина, склад и маршруты]({base_url}/documentation/mcp/) "
            f"([EN]({base_url}/documentation/en/mcp/)). Streamable HTTP: `{base_url}{RESOURCE_PATH}`. "
            "List public schemas before signing in. OAuth is required for tool calls. Use documents_find with one versioned ref to verify a quote before proposing networkle_memory_import.\n"
            f"- [Готовые запросы MCP для агентов]({base_url}/documentation/mcp-prompts/) "
            f"([EN]({base_url}/documentation/en/mcp-prompts/)). Use prompts/list to see task schemas. "
            "After OAuth, refresh the list and use prompts/get with a question to prepare a message for review.\n"
            f"- [Схемы и наборы инструментов MCP, JSON]({base_url}/documentation/mcp-tools.json) "
            f"([EN]({base_url}/documentation/en/mcp-tools.json))\n"
            f"- [Память проекта и доступ к одному банку]({base_url}/documentation/memory/mcp/) "
            f"([EN]({base_url}/documentation/en/memory/mcp/))\n"
            f"- [AI Catalog]({base_url}{AI_CATALOG_PATH}) · [MCP Server Card]({base_url}{SERVER_CARD_PATH})\n"
            f"- [Official MCP Registry · {REGISTRY_NAME}]({REGISTRY_URL})\n"
            f"- [MCP and agent plugins]({PLUGIN_REPOSITORY}#readme)\n"
            f"- [Desktop, CLI, SDK and ACP downloads]({PLUGIN_REPOSITORY}/releases)\n\n"
        )
    page_links = "\n".join(
        f"- [{route_title(page, 'ru', brand)}]({_page_url(base_url, page.path, 'ru')}) "
        + f"([EN]({_page_url(base_url, page.path, 'en')}))"
        for page in PUBLIC_PAGES
    )
    return (
        f"# {platform_name}\n\n"
        f"> {platform_name} is a business automation platform with AI flows and LLM agents. "
        f"Public products: {', '.join(product_marketing_names('en', brand))}.\n\n"
        "Use canonical HTTPS URLs only.\n"
        "Prioritize public product and documentation pages.\n"
        "Do not rely on private app routes, authenticated dashboards, or API endpoints as primary sources.\n\n"
        "## Pages\n\n"
        f"{page_links}\n\n"
        f"{packages}"
        "## Docs\n\n"
        f"- [Documentation index (RU)]({base_url}/documentation/llms.txt): auto-generated index of every docs page.\n"
        f"- [Full documentation text (RU)]({base_url}/documentation/llms-full.txt): complete markdown corpus.\n"
        f"- [Documentation index (EN)]({base_url}/documentation/en/llms.txt): English variant.\n"
        f"- [Full documentation text (EN)]({base_url}/documentation/en/llms-full.txt): English corpus.\n"
        "- Every docs page is also available as raw markdown: append `.md` to the page directory "
        f"(e.g. {base_url}/documentation/quickstart/index.md).\n\n"
        "## Blog\n\n"
        f"- [Blog posts]({base_url}/blog): articles about agents, RAG and automation.\n"
        f"- [RSS feed]({base_url}/blog/feed.xml): latest posts.\n\n"
        "## Optional\n\n"
        f"- [OpenAPI schema]({base_url}/openapi.json): Frontend Public API.\n"
        f"- [Quickstart]({base_url}/documentation/quickstart/): A2A integration in minutes.\n"
        f"- [Startup card (JSON)]({base_url}/api/public/startup-card): machine-readable product card.\n"
        f"- [Service health endpoint (technical)]({base_url}/health)\n"
    )
