"""CommonMark with the platform table and strikethrough extensions."""

from markdown_it import MarkdownIt


def markdown_parser(
    *, html: bool = False, linkify: bool = False, breaks: bool = False
) -> MarkdownIt:
    parser = MarkdownIt("commonmark", {"html": html, "linkify": linkify, "breaks": breaks})
    _ = parser.enable(["table", "strikethrough"])
    if linkify:
        _ = parser.enable("linkify")
    return parser


def visible_text(markdown: str) -> str:
    """Preserve line addresses and literal code while excluding markup and link destinations."""
    lines = [""] * (markdown.count("\n") + 1)
    row: int | None = None
    for token in markdown_parser().parse(markdown):
        if token.type == "tr_open" and token.map:
            row = token.map[0]
        elif token.type == "tr_close":
            row = None
        elif token.type in ("fence", "code_block") and token.map:
            first = token.map[0] + int(token.type == "fence")
            for line, value in enumerate(token.content.splitlines(), first):
                if line < len(lines):
                    lines[line] = value
        elif token.type == "inline":
            if row is not None:
                index = row
            elif token.map:
                index = token.map[0]
            else:
                continue
            if row is not None and lines[index]:
                lines[index] += "\t"
            for item in token.children or []:
                if item.type in ("softbreak", "hardbreak"):
                    index += 1
                elif item.type in ("text", "code_inline", "image") and index < len(lines):
                    lines[index] += item.content
    return "\n".join(lines)
