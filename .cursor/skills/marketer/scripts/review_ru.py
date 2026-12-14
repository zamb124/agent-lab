"""Локальные подсказки редактору. На входе чистый текст UTF-8 без разметки."""

import argparse
import re
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

_HINTS = (
    (
        r"в современном мире|важно отметить|давайте разбер[её]мся|подводя итог",
        "Можно сразу к сути?",
    ),
    (r"осуществл[а-яё]+|в целях|в рамках|посредством|возможность осуществления", "Кто что делает?"),
    (
        r"уникальн[а-яё]+|эффективн[а-яё]+|инновационн[а-яё]+|выводит на новый уровень",
        "Чем это подтверждено?",
    ),
    (r"не просто\b[^.!?;]{1,90},\s*а|не только\b[^.!?;]{1,90},\s*но и", "Обе части нужны?"),
    (r"([а-яё]{2,})\s+\1", "Случайный повтор?"),
)
_DETAILS = re.compile(
    r"\{[\w.:-]+\}|[+−-]?\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?(?:\s*[%₽€$])?"
    r"|\b(?:около|примерно|почти|только|кроме|без|не|ни|до|от|минимум|максимум)\b",
    re.IGNORECASE,
)


def details(text: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    for match in _DETAILS.finditer(text):
        token = match.group()
        if not token.startswith("{"):
            token = "".join(token.lower().split()).replace(",", ".")
        counts[token] += 1
    return counts


def hints(text: str) -> Iterator[str]:
    for pattern, question in _HINTS:
        for match in re.finditer(rf"\b(?:{pattern})\b", text, re.IGNORECASE):
            line = text.count("\n", 0, match.start()) + 1
            yield f"Строка {line} · «{' '.join(match.group().split())}» · {question}"
    opening = ""
    consecutive = 0
    for sentence in re.split(r"(?<=[.!?…])\s+|\n+", text):
        words = re.findall(r"[а-яёa-z]+", sentence.lower())
        if not words:
            continue
        consecutive = consecutive + 1 if words[0] == opening else 1
        opening = words[0]
        if consecutive == 3:
            yield f"Три фразы подряд начинаются с «{opening}». Повтор помогает читателю?"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", nargs="?", type=Path, help="файл с правкой, по умолчанию stdin")
    parser.add_argument("--source", type=Path, help="исходник для сверки с правкой")
    args = parser.parse_args()
    draft = sys.stdin.read() if args.draft is None else args.draft.read_text(encoding="utf-8")
    if not draft.strip():
        parser.error("Пустой текст для проверки")
    notes = list(hints(draft))
    if args.source is not None:
        source = args.source.read_text(encoding="utf-8")
        if not source.strip():
            parser.error("Пустой исходник")
        before, after = details(source), details(draft)
        for label, changes in (("Исчезло", before - after), ("Появилось", after - before)):
            if changes:
                notes.append(f"{label} · {', '.join(changes.elements())} · Сверьте с источником.")
    if notes:
        print(*notes, sep="\n")
    else:
        print("Подсказок нет. Проверьте смысл и голос вручную.")


if __name__ == "__main__":
    main()
