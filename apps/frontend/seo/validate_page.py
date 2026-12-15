"""Общие проверки снимка для автономного lint и проверки после релиза."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import final, override

from apps.frontend.seo.pages import PUBLIC_PAGES, SEO_LOCALES, SeoLocale, page_url

_RAW_KEY = re.compile(
    r"\b(?:frontend_products\.|landing\.|(?:"
    + "|".join(re.escape(page.path.split("/")[-1]) for page in PUBLIC_PAGES if page.kind in {"product", "solution"})
    + r")\.)(?:[\w-]+\.)*[a-z_]+\d*[a-z_]*\b"
)


@final
class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.languages: list[str] = []
        self.canonicals: list[str] = []
        self.alternates: list[tuple[str, str]] = []
        self.titles: list[str] = []
        self.in_title = False
        self.in_head = False
        self.hidden = False
        self.raw_keys: set[str] = set()
        self.links: set[str] = set()

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "html":
            self.languages.append(values.get("lang") or "")
        elif tag == "a":
            self.links.add(values.get("href") or "")
        elif tag == "head":
            self.in_head = True
        elif tag == "title" and self.in_head:
            self.in_title = True
            self.titles.append("")
        elif tag in {"script", "style"}:
            self.hidden = True
        elif tag == "link" and self.in_head:
            url = values.get("href") or ""
            if values.get("rel") == "canonical":
                self.canonicals.append(url)
            if values.get("rel") == "alternate" and "hreflang" in values:
                self.alternates.append((values.get("hreflang") or "", url))

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self.in_head = False
        if tag == "title":
            self.in_title = False
        if tag in {"script", "style"}:
            self.hidden = False

    @override
    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.titles[-1] += data
        if not self.hidden:
            self.raw_keys.update(_RAW_KEY.findall(data))


def page_errors(document: str, base: str, path: str, locale: SeoLocale) -> list[str]:
    parsed = _Page()
    parsed.feed(document)
    parsed.close()
    errors: list[str] = []
    if parsed.languages != [locale]:
        errors.append(f"html lang: {parsed.languages!r}")
    if len(parsed.titles) != 1 or not parsed.titles[0].strip():
        errors.append(f"title: {parsed.titles!r}")
    if parsed.canonicals != [page_url(base, path, locale)]:
        errors.append(f"canonical: {parsed.canonicals!r}")
    expected = [(code, page_url(base, path, code)) for code in SEO_LOCALES]
    expected.append(("x-default", page_url(base, path, "ru")))
    if sorted(parsed.alternates) != sorted(expected):
        errors.append(f"hreflang: {parsed.alternates!r}")
    for link in sorted(parsed.links):
        target = link.removeprefix(base).split("?", 1)[0].split("#", 1)[0]
        if target in {"/documentation", "/documentation/", "/documentation/en", "/documentation/en/"}:
            expected_docs = "/documentation/en/" if locale == "en" else "/documentation/"
            if target != expected_docs:
                errors.append(f"ссылка на справку {link}, ожидается {expected_docs}")
    for key in sorted(parsed.raw_keys):
        errors.append(f"непереведённый ключ {key}")
    return errors
