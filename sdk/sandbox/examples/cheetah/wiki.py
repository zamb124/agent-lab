"""MediaWiki queries through the signed HTTP capability."""

import json
from urllib.parse import urlencode

from linnex import capability


def query(lang: str, **params: str | int) -> dict:
    if lang not in {"en", "ru"}:
        raise ValueError("Unsupported Wikipedia language")
    args = urlencode({"action": "query", "format": "json", **params})
    response = capability(
        "http.request", method="GET", url=f"https://{lang}.wikipedia.org/w/api.php?{args}",
        headers={"User-Agent": "LinnexCodeAgent/1.0 (https://github.com/zub123123123/cheetah-agent)"},
        timeout_seconds=15,
    )
    if response["status_code"] != 200:
        raise RuntimeError(f"Wikipedia HTTP {response['status_code']}")
    return json.loads(response["body_text"])["query"]


def search_wikipedia(query_text: str, lang: str, limit: int = 3) -> list[str]:
    items = query(lang, list="search", srsearch=query_text, srlimit=limit)["search"]
    return [item["title"] for item in items]


def fetch_article_text(title: str, lang: str, max_chars: int = 12000) -> str | None:
    pages = query(lang, prop="extracts", explaintext=1, redirects=1, titles=title)["pages"]
    page = next(iter(pages.values()))
    return None if "missing" in page else page["extract"][:max_chars]
