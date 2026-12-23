"""CommonMark with the platform table and strikethrough extensions."""

from typing import NamedTuple
from urllib.parse import parse_qsl, unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline, image, link
from markdown_it.token import Token
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.anchors.index import slugify, unique_slug
from mdit_py_plugins.attrs import attrs_plugin
from mdit_py_plugins.footnote import footnote_plugin


def markdown_parser(
    *, html: bool = False, linkify: bool = False, breaks: bool = False, footnotes: bool = False,
    anchors: bool = False,
) -> MarkdownIt:
    parser = MarkdownIt("commonmark", {"html": html, "linkify": linkify, "breaks": breaks})
    _ = parser.enable(["table", "strikethrough"])
    _ = parser.use(attrs_plugin, after=("image",), allowed=("width",))
    if anchors:
        _ = parser.use(anchors_plugin, max_level=6)
    if footnotes:
        _ = parser.use(footnote_plugin)
    if linkify:
        _ = parser.enable("linkify")
    return parser


class _ImageDestination(NamedTuple):
    start: int
    stop: int


def _located_image(state: StateInline, silent: bool) -> bool:
    start = state.pos
    if not image(state, silent):
        return False
    if not silent:
        token = state.tokens[-1]
        opening = start + len(token.content) + 3
        if state.src[opening:opening + 1] == "(":
            left = opening + 1
            while left < state.pos and state.src[left].isspace():
                left += 1
            destination = state.md.helpers.parseLinkDestination(state.src, left, state.pos)
            if destination.ok:
                token.meta["destination"] = _ImageDestination(left, destination.pos)
    return True


_Edits = dict[int, list[tuple[int, int, str]]]


def _edit_inline(
    edits: _Edits, lines: list[str], token: Token, left: int, right: int, value: str,
) -> None:
    assert token.map
    row = token.map[0] + token.content.count("\n", 0, left)
    raw = token.content[left:right]
    line_start = token.content.rfind("\n", 0, left) + 1
    prefix = token.content[line_start:left]
    offset = lines[row].find(prefix + raw)
    if offset < 0 or "\n" in raw:
        raise ValueError("Cannot relocate a multiline Markdown link safely")
    pos = offset + len(prefix)
    edits.setdefault(row, []).append((pos, pos + len(raw), value))


def _apply_edits(lines: list[str], edits: _Edits) -> None:
    for row, changes in edits.items():
        for pos, stop, value in sorted(changes, reverse=True):
            lines[row] = lines[row][:pos] + value + lines[row][stop:]


def rewrite_image_paths(markdown: str, destinations: dict[str, str]) -> str:
    """Change only parsed inline images. Preserve code samples, links, titles and attributes."""
    if not destinations:
        return markdown
    parser = markdown_parser(footnotes=True)
    parser.inline.ruler.at("image", _located_image)
    lines = markdown.splitlines(keepends=True)
    edits: _Edits = {}
    for block in parser.parse(markdown):
        if block.type != "inline" or not block.map:
            continue
        for node in block.children or []:
            if node.type != "image" or not isinstance(span := node.meta.get("destination"), _ImageDestination):
                continue
            target = destinations.get(str(node.attrGet("src")))
            if target is not None:
                _edit_inline(edits, lines, block, span.start, span.stop, target)
    _apply_edits(lines, edits)
    return "".join(lines)


def _private_link(href: str) -> bool:
    url = urlsplit(href)
    if url.scheme == "platform-file" or url.username or "/files/download/" in url.path:
        return True
    return any(
        name.lower() in {"signature", "x-amz-signature", "x-goog-signature", "token", "access_token", "sig"}
        for name, _ in parse_qsl(url.query, keep_blank_values=True)
    )


def portable_tokens(parser: MarkdownIt, markdown: str) -> list[Token]:
    """Keep the label of file and signed links without exporting an access grant."""
    tokens = parser.parse(markdown)
    for token in tokens:
        if token.type != "inline" or not token.children:
            continue
        private = ""
        for child in token.children:
            if child.type == "link_open":
                href = child.attrGet("href")
                if isinstance(href, str) and _private_link(href):
                    private = href
                    child.hidden = True
            elif private and child.type == "link_close":
                child.hidden = True
                private = ""
            elif private and child.type == "text" and child.content == private:
                child.content = "[Link omitted]"
    return tokens


def _note_number(token: Token) -> str:
    index = token.meta.get("id")
    if not isinstance(index, int):
        raise ValueError("Missing footnote number")
    return f"[{index + 1}]"


def visible_text(markdown: str, *, for_export: bool = False) -> str:
    """Preserve line addresses and literal code. TXT exports retain public image links."""
    lines = [""] * (markdown.count("\n") + 1)
    row: int | None = None
    parser = markdown_parser(footnotes=for_export)
    tokens = portable_tokens(parser, markdown) if for_export else parser.parse(markdown)
    if for_export and not any(
        item.type in {"image", "footnote_ref", "link_open"}
        for token in tokens for item in token.children or []
    ):
        return markdown
    note = ""
    for token in tokens:
        if token.type == "footnote_open":
            note = _note_number(token) + " "
        elif token.type == "footnote_close":
            note = ""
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
            if note:
                lines[index] += note
                note = ""
            if row is not None and lines[index]:
                lines[index] += "\t"
            for item in token.children or []:
                if item.type in ("softbreak", "hardbreak"):
                    index += 1
                elif item.type == "footnote_ref" and index < len(lines):
                    lines[index] += _note_number(item)
                elif item.type in ("text", "code_inline", "image") and index < len(lines):
                    if item.type == "image" and for_export:
                        src = item.attrGet("src")
                        if isinstance(src, str) and src.startswith(("https://", "http://")) and not _private_link(src):
                            lines[index] += f"![{item.content}]({src})"
                        else:
                            lines[index] += f"[Image: {item.content}]" if item.content else "[Image]"
                    else:
                        lines[index] += item.content
    return "\n".join(lines)


class _LinkSpan(NamedTuple):
    start: int
    label_end: int
    stop: int


def _located_link(state: StateInline, silent: bool) -> bool:
    """Keep exact source offsets from CommonMark, including reference-style links."""
    start, index = state.pos, len(state.tokens)
    if not link(state, silent):
        return False
    if not silent:
        opened = next(item for item in state.tokens[index:] if item.type == "link_open")
        href = opened.attrGet("href")
        if isinstance(href, str) and href.startswith("#"):
            label_end = state.md.helpers.parseLinkLabel(state, start, True)
            opened.meta["span"] = _LinkSpan(start, label_end, state.pos)
    return True


def markdown_part(text: str, anchors: set[str], *, section: str | None = None) -> str:
    """Extract a heading subtree and keep fragment links local to this copy."""
    if section is None and "#" not in text and "---" not in text and "===" not in text:
        return text
    parser = markdown_parser(anchors=True)
    parser.inline.ruler.at("link", _located_link)
    tokens = parser.parse(text)
    lines = text.splitlines(keepends=True)
    start, end = 0, len(lines)
    headings = [token for token in tokens if token.type == "heading_open" and token.map]
    if section is not None:
        slug = unquote(section[1:]) if section.startswith("#") else slugify(section)
        matches = [item for item in headings if item.attrGet("id") == slug]
        if not slug or not matches:
            raise ValueError(f"Markdown section not found: {section}")
        heading = matches[0]
        assert heading.map
        start = heading.map[0]
        end = next((
            item.map[0] for item in headings
            if item.map and item.map[0] > start and item.tag <= heading.tag
        ), end)

    targets: dict[str, str] = {}
    for index, token in enumerate(tokens):
        if token.type != "heading_open" or not token.map or not start <= token.map[0] < end:
            continue
        title = "".join(
            node.content for node in tokens[index + 1].children or [] if node.type in ("text", "code_inline")
        )
        targets[str(token.attrGet("id"))] = unique_slug(slugify(title), anchors)

    if section is None and all(source == target for source, target in targets.items()):
        return text
    edits: _Edits = {}
    for token in tokens:
        if token.type != "inline" or not token.map or not start <= token.map[0] < end:
            continue
        for node in token.children or []:
            if node.type != "link_open" or not isinstance(span := node.meta.get("span"), _LinkSpan):
                continue
            left, label_end, right = span
            label = token.content[left + 1:label_end]
            target = targets.get(unquote(str(node.attrGet("href"))[1:]))
            value = f"[{label}](#{target})" if target else f"{label} (вне выбранного раздела)"
            _edit_inline(edits, lines, token, left, right, value)
    _apply_edits(lines, edits)
    return "".join(lines[start:end]).rstrip("\r\n")
