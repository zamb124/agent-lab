"""Форматирование записки для директора через публичный FileWriter."""

from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from docx import Document

from core.files.writer import FileWriter, WriteOptions
from core.models.i18n_models import Language

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


def test_editable_word_paragraphs() -> None:
    source = (
        "# Продажи за неделю\nСравнение с прошлой неделей\n\n"
        "- Выручка · −4%\n- Заказы · −20%\n\n"
        "## Причины\nПроверить конверсию\n\n"
        "```python\n# формула\n- сумма\n```"
    )
    result = FileWriter().build_bytes(source, "Итоги.docx", content_mode="markdown")
    doc = Document(BytesIO(result.data))
    paragraphs: list[tuple[str, str]] = []
    for paragraph in doc.paragraphs:
        style = paragraph.style
        assert style is not None and style.name is not None
        paragraphs.append((style.name, paragraph.text))
    assert paragraphs == [
        ("Heading 1", "Продажи за неделю"),
        ("Normal", "Сравнение с прошлой неделей"),
        ("List Bullet", "Выручка · −4%"),
        ("List Bullet", "Заказы · −20%"),
        ("Heading 2", "Причины"),
        ("Normal", "Проверить конверсию"),
        ("No Spacing", "# формула"),
        ("No Spacing", "- сумма"),
    ]


@pytest.mark.parametrize(("language", "tag"), [(Language.RU, "ru-RU"), (Language.EN, "en-US")])
def test_word_language(language: Language, tag: str) -> None:
    result = FileWriter(options=WriteOptions(docx_language=language)).build_bytes(
        "# Итоги", "report.docx", content_mode="markdown"
    )
    assert Document(BytesIO(result.data)).core_properties.language == tag
    with ZipFile(BytesIO(result.data)) as archive:
        styles = ElementTree.fromstring(archive.read("word/styles.xml"))
        proofing = styles.find("{*}docDefaults/{*}rPrDefault/{*}rPr/{*}lang")
        assert proofing is not None
        assert proofing.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") == tag


def test_word_links_preserve_text_addresses_and_code() -> None:
    first = "https://www.cbr.ru/press/?id=42&lang=ru"
    other = "https://example.org/path#section"
    inline = f"[Банк]({first})"
    literal = "[локальный](file:///tmp/example)"
    source = f"См. {inline} и [выпуск]({other}).\n\n{literal} `{inline}`\n\n```\n{inline}\n```"
    result = FileWriter().build_bytes(source, "Новости.docx", content_mode="markdown")
    doc = Document(BytesIO(result.data))
    main, note, code = doc.paragraphs
    assert main.text == "См. Банк и выпуск."
    assert [(link.text, link.url) for link in main.hyperlinks] == [("Банк", first), ("выпуск", other)]
    assert note.text == f"{literal} `{inline}`" and not note.hyperlinks
    assert code.text == inline and not code.hyperlinks
