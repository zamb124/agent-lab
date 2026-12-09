"""Quality gate блога: паритет RU/EN, кадры статей, обложки, живой текст.

Проверяет ``blog/<slug>.md`` / ``blog/<slug>.en.md`` до сборки ``blog_build``:

1. YAML-шапка валидна и несёт обязательные поля; у non-draft поста есть ``cover``.
2. RU/EN паритет: у публикуемого поста обе локали; en-cover совпадает или опущен.
3. Каждый inline-кадр — имя файла из ``apps/frontend/ui/assets/images/blog/<slug>/``,
   файл существует, alt непустой; ширина кадра ≥ 1200px (2x-источник).
4. Нет orphan-файлов в asset-каталоге статьи; cover не дублируется inline в теле
   (обложка уже рендерится hero-блоком).
5. Бренд-плейсхолдер: литералы платформы запрещены — только ``{platformName}``;
   имена продуктов (Linnex Desktop/Agent/Models/Voice) разрешены.
6. Стоп-лист живого текста (ядро из ``.cursor/skills/marketer/references/writing.md``).
7. Даты валидны, ``updated`` ≥ ``date``.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
BLOG_DIR = REPO_ROOT / "blog"
BLOG_ASSETS_DIR = REPO_ROOT / "apps" / "frontend" / "ui" / "assets" / "images" / "blog"

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_SLUG_RE = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
_IMAGE_FILE_RE = re.compile(r"\A[a-z0-9][a-z0-9-]*\.(?:png|jpg|jpeg|webp)\Z")
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")

_REQUIRED_FRONTMATTER = ("title", "summary", "date", "author")

_PNG_MIN_WIDTH = 1200

# Литералы бренда платформы в прозе запрещены — только {platformName}; имена
# продуктов (Linnex Desktop и т.п.) — легальные названия, как в i18n лендинга.
_BRAND_LITERAL_RE = re.compile(r"\bLinnex\b(?!\s+(?:Desktop|Agent|Models|Voice))")
_BRAND_DOMAIN_RE = re.compile(r"linnex\.io|linnex\.ru|agents-lab\.ru", re.IGNORECASE)

# Ядро стоп-листа живого текста: только фразы с нулевым риском ложного срабатывания
# в нормальной прозе. Полный список — writing.md; гейт ловит системные маркеры.
_STOP_PHRASES_RU = (
    "в современном мире",
    "в эпоху цифров",
    "играет ключевую роль",
    "играют ключевую роль",
    "давайте разберёмся",
    "давайте разберемся",
    "погрузимся",
    "давайте погрузимся",
    "в этой статье мы рассмотрим",
    "подводя итог",
    "резюмируя вышесказанное",
    "в заключение хочется",
    "критически важн",
    "открывает новые возможности",
    "важно отметить",
    "стоит отметить",
    "ключевой аспект",
    "является неотъемлемой частью",
    "широкий спектр возможностей",
    "выводит на новый уровень",
    "не секрет, что",
    "как известно",
)
_STOP_PHRASES_EN = (
    "delve",
    "in today's fast-paced",
    "game-chang",
    "it's important to note",
    "in this article, we",
    "in this article we",
    "look no further",
    "unlock the power",
    "in conclusion",
    "elevate your",
    "cutting-edge",
    "seamlessly",
)
# Рамка «не просто X, а Y» — по writing.md драматический маркер генерации.
_NOT_JUST_FRAME_RE = re.compile(r"не просто\s+[^,.!?;\n]{1,60},\s+а\s+", re.IGNORECASE)
_NOT_JUST_FRAME_EN_RE = re.compile(r"\bnot just (?:a |an |the )?[^,.!?;\n]{1,60},\s+but\s+", re.IGNORECASE)


@dataclass(frozen=True)
class BlogSource:
    path: Path
    frontmatter: dict[str, object]
    body: str
    body_line_offset: int


def _parse_source(path: Path) -> BlogSource | str:
    raw = path.read_text(encoding="utf-8")
    match = _FRONTMATTER_RE.match(raw)
    if match is None:
        return "нет YAML-шапки (--- ... ---)"
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        return f"YAML-шапка не парсится: {exc}"
    if not isinstance(meta, dict):
        return "YAML-шапка не объект"
    body = raw[match.end() :]
    line_offset = raw[: match.end()].count("\n")
    return BlogSource(path=path, frontmatter=meta, body=body, body_line_offset=line_offset)


def _line_no(text: str, index: int, offset: int) -> int:
    return offset + text[:index].count("\n") + 1


def _png_width(path: Path) -> int | None:
    try:
        with path.open("rb") as handle:
            header = handle.read(24)
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return None
    return int.from_bytes(header[16:20], "big")


def _check_stop_phrases(source: BlogSource, locale: str, errors: list[str]) -> None:
    rel = source.path.relative_to(REPO_ROOT)
    phrases = _STOP_PHRASES_EN if locale == "en" else _STOP_PHRASES_RU
    lowered = source.body.lower()
    for phrase in phrases:
        index = lowered.find(phrase.lower())
        while index != -1:
            line = _line_no(source.body, index, source.body_line_offset)
            errors.append(
                f"{rel}:{line}: стоп-фраза живого текста {phrase!r} — замените фактом (writing.md)"
            )
            index = lowered.find(phrase.lower(), index + 1)
    frame_re = _NOT_JUST_FRAME_EN_RE if locale == "en" else _NOT_JUST_FRAME_RE
    for match in frame_re.finditer(source.body):
        line = _line_no(source.body, match.start(), source.body_line_offset)
        errors.append(
            f"{rel}:{line}: риторическая рамка «не просто X, а Y» — маркер генерации (writing.md)"
        )


def _check_brand_literals(source: BlogSource, errors: list[str]) -> None:
    rel = source.path.relative_to(REPO_ROOT)
    for match in _BRAND_LITERAL_RE.finditer(source.body):
        line = _line_no(source.body, match.start(), source.body_line_offset)
        errors.append(
            f"{rel}:{line}: литерал бренда 'Linnex' — используйте '{{platformName}}' "
            f"(имена продуктов Linnex Desktop/Agent/Models/Voice допустимы)"
        )
    for match in _BRAND_DOMAIN_RE.finditer(source.body):
        line = _line_no(source.body, match.start(), source.body_line_offset)
        errors.append(f"{rel}:{line}: домен бренда {match.group(0)!r} в тексте — литералы запрещены")
    for key in ("title", "summary", "author"):
        value = source.frontmatter.get(key)
        if isinstance(value, str):
            if _BRAND_LITERAL_RE.search(value) or _BRAND_DOMAIN_RE.search(value):
                errors.append(f"{rel}: frontmatter.{key} содержит литерал бренда — используйте '{{platformName}}'")


def _parse_iso(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _check_frontmatter(source: BlogSource, errors: list[str]) -> None:
    rel = source.path.relative_to(REPO_ROOT)
    meta = source.frontmatter
    for key in _REQUIRED_FRONTMATTER:
        value = meta.get(key)
        if key == "date":
            if _parse_iso(value) is None:
                errors.append(f"{rel}: frontmatter.date обязателен (ISO-дата), получено {value!r}")
            continue
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{rel}: frontmatter.{key} обязателен и непустой")
    published = _parse_iso(meta.get("date"))
    updated = _parse_iso(meta.get("updated")) if meta.get("updated") is not None else None
    if published is None:
        errors.append(f"{rel}: frontmatter.date не ISO-дата: {meta.get('date')!r}")
    if meta.get("updated") is not None and updated is None:
        errors.append(f"{rel}: frontmatter.updated не ISO-дата: {meta.get('updated')!r}")
    if published is not None and updated is not None and updated < published:
        errors.append(f"{rel}: updated {updated} раньше date {published}")


def _image_refs(body: str) -> list[tuple[str, str, int]]:
    """(alt, src, line_index) всех inline-кадров markdown-тела."""
    refs: list[tuple[str, str, int]] = []
    for match in _MD_IMAGE_RE.finditer(body):
        alt, src = match.group(1), match.group(2)
        refs.append((alt, src, match.start()))
    return refs


def _check_images(
    source: BlogSource,
    slug: str,
    referenced: set[str],
    errors: list[str],
) -> None:
    rel = source.path.relative_to(REPO_ROOT)
    asset_dir = BLOG_ASSETS_DIR / slug
    for alt, src, index in _image_refs(source.body):
        line = _line_no(source.body, index, source.body_line_offset)
        if not alt.strip():
            errors.append(f"{rel}:{line}: пустой alt у кадра {src!r}")
        if _IMAGE_FILE_RE.fullmatch(src) is None:
            errors.append(
                f"{rel}:{line}: image src {src!r} — только имя файла кадра (frame.png) "
                f"из apps/frontend/ui/assets/images/blog/{slug}/, внешние картинки запрещены"
            )
            continue
        referenced.add(src)
        asset = asset_dir / src
        if not asset.is_file():
            errors.append(
                f"{rel}:{line}: кадр {src!r} не найден — снимите tests/ui/shots/test_blog_{slug}_shots.py "
                f"и оптимизируйте scripts.tools.blog_shots_optimize"
            )
            continue
        if src.endswith(".png"):
            width = _png_width(asset)
            if width is not None and width < _PNG_MIN_WIDTH:
                errors.append(
                    f"{rel}:{line}: кадр {src!r} шириной {width}px < {_PNG_MIN_WIDTH}px — "
                    f"переснимите в 2x (tests/ui/shots) и оптимизируйте заново"
                )
        cover = source.frontmatter.get("cover")
        if isinstance(cover, str) and cover.strip() == src:
            errors.append(
                f"{rel}:{line}: кадр {src!r} — обложка поста; она уже рендерится hero-блоком, "
                f"не дублируйте её inline в теле"
            )


def _check_post(slug: str, errors: list[str]) -> None:
    ru_path = BLOG_DIR / f"{slug}.md"
    en_path = BLOG_DIR / f"{slug}.en.md"
    ru = _parse_source(ru_path)
    if isinstance(ru, str):
        errors.append(f"{ru_path.relative_to(REPO_ROOT)}: {ru}")
        return
    en: BlogSource | None = None
    if en_path.is_file():
        parsed_en = _parse_source(en_path)
        if isinstance(parsed_en, str):
            errors.append(f"{en_path.relative_to(REPO_ROOT)}: {parsed_en}")
        else:
            en = parsed_en

    rel_ru = ru_path.relative_to(REPO_ROOT)
    draft = ru.frontmatter.get("draft") is True
    _check_frontmatter(ru, errors)
    if en is not None:
        _check_frontmatter(en, errors)

    cover = ru.frontmatter.get("cover")
    asset_dir = BLOG_ASSETS_DIR / slug
    referenced: set[str] = set()
    if not draft:
        if en is None:
            errors.append(f"{rel_ru}: у публикуемого поста нет en-версии ({slug}.en.md)")
        if not isinstance(cover, str) or not cover.strip():
            errors.append(f"{rel_ru}: у non-draft поста обязательна cover: <frame>.png")
        elif _IMAGE_FILE_RE.fullmatch(cover.strip()) is None:
            errors.append(f"{rel_ru}: cover {cover!r} — только имя файла кадра")
        elif not (asset_dir / cover.strip()).is_file():
            errors.append(f"{rel_ru}: обложка {cover!r} не найдена в {asset_dir.relative_to(REPO_ROOT)}/")
        else:
            referenced.add(cover.strip())
            en_cover = en.frontmatter.get("cover") if en is not None else None
            if isinstance(en_cover, str) and en_cover.strip() and en_cover.strip() != cover.strip():
                errors.append(
                    f"{en_path.relative_to(REPO_ROOT)}: cover {en_cover!r} расходится с ru-обложкой {cover!r}"
                )

    _check_images(ru, slug, referenced, errors)
    if en is not None:
        _check_images(en, slug, referenced, errors)
    _check_brand_literals(ru, errors)
    _check_stop_phrases(ru, "ru", errors)
    if en is not None:
        _check_brand_literals(en, errors)
        _check_stop_phrases(en, "en", errors)

    if asset_dir.is_dir():
        orphans = sorted(
            p.name
            for p in asset_dir.iterdir()
            if p.is_file() and _IMAGE_FILE_RE.fullmatch(p.name) and p.name not in referenced
        )
        for orphan in orphans:
            errors.append(
                f"{asset_dir.relative_to(REPO_ROOT)}/{orphan}: кадр не используется ни в одной локали — "
                f"вставьте в статью или удалите файл"
            )


def main() -> int:
    if not BLOG_DIR.is_dir():
        print(f"blog_canon: нет каталога {BLOG_DIR}", file=sys.stderr)
        return 1
    errors: list[str] = []
    slugs: list[str] = []
    for path in sorted(BLOG_DIR.glob("*.md")):
        if path.name.endswith(".en.md"):
            ru_name = path.name[: -len(".en.md")] + ".md"
            if not (BLOG_DIR / ru_name).is_file():
                errors.append(f"{path.relative_to(REPO_ROOT)}: en-версия без ru-источника")
            continue
        slug = path.stem
        if _SLUG_RE.fullmatch(slug) is None:
            errors.append(f"{path.relative_to(REPO_ROOT)}: slug {slug!r} не [a-z0-9-]+")
            continue
        slugs.append(slug)
    for slug in slugs:
        _check_post(slug, errors)

    # Asset-каталоги без статьи-владельца — мусор конвейера.
    if BLOG_ASSETS_DIR.is_dir():
        for asset_dir in sorted(p for p in BLOG_ASSETS_DIR.iterdir() if p.is_dir()):
            if asset_dir.name not in slugs:
                errors.append(
                    f"{asset_dir.relative_to(REPO_ROOT)}/: asset-каталог без статьи blog/{asset_dir.name}.md"
                )

    if errors:
        print("Ошибки канона блога:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("check_blog_canon: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
