"""Selection, coverage, deterministic search and safe nested traversal."""

import gzip
from collections.abc import Awaitable, Callable
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
from tarfile import SYMTYPE, TarFile, TarInfo
from zipfile import ZipFile

import pymupdf
import pytest
from docx import Document

from core.clients.llm.mock import MockLLM
from core.files.checksum import compute_content_checksum_sha256
from core.files.comparison import compare_markdown, comparison_changes, section_moves
from core.files.file_ref import FileRef
from core.files.markdown import rewrite_image_paths
from core.files.operations import (
    GrepFilesArgs,
    MarkdownSearch,
    MarkdownSource,
    read_selection,
)
from core.files.reader.archive import ArchiveBudget, read_archive
from core.files.reader.engine import read_files_to_envelope
from core.files.reader.exceptions import FileReadError
from core.files.reader.markdown import file_uri, selection_from_uri
from core.files.reader.models import ReadFileArgs
from core.files.selection import FileSelection
from core.types import JsonObject
from tests.core.files.corpus.models import FORMATS_DIR
from tests.core.files.golden.bytes import (
    docx_heading_table_list_png,
    pdf_printed_page,
    png_with_text,
)


def _zip(name: str, data: bytes) -> bytes:
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr(name, data)
    return out.getvalue()


def _file(path: Path, raw: bytes) -> FileRef:
    _ = path.write_bytes(raw)
    return FileRef(
        file_id=path.name,
        original_name=path.name,
        url=str(path),
        content_type="application/octet-stream",
        file_size=len(raw),
        checksum=compute_content_checksum_sha256(raw),
    )


def test_ambiguous_or_changed_sections_are_not_moves() -> None:
    def source(body: str) -> MarkdownSource:
        return MarkdownSource(FileSelection(file_id="file"), "file.txt", body, [0], [0], [])

    original = source("1. A\n2. B\n3. C")
    assert not section_moves(original, source("1. New\n2. A\n3. B\n4. C"))
    assert not section_moves(original, source("2. B\n3. C\n4. A\nChanged"))
    assert not section_moves(original, source("2. B\n3. C\n4. A\n5. A"))


async def test_archive_paths_and_depth(tmp_path: Path) -> None:
    root = _file(tmp_path / "root.zip", _zip("inner.zip", _zip("docs/id.txt", b"PRIVATE")))
    for depth in [0, 1, 2]:
        batch = await read_files_to_envelope(
            [root], ReadFileArgs(max_depth=depth), tool_name="read_file"
        )
        result = batch.files[0]
        assert result.success, result.error
        assert result.page_layout.unit == "entry"
        assert result.nested[0].path == ["entry-0"]
        assert not result.nested[0].bytes_b64
        assert ("PRIVATE" in result.results[0].result) == (depth == 2)
        assert result.coverage.tree_complete == (depth == 2)
        if depth:
            inner = result.nested[0].children[0]
            assert inner.ref and inner.ref.path == ["entry-0", "entry-0"]
            assert inner.bytes_b64 is None
            assert "&path=entry-0/entry-0" in result.results[0].result
            assert inner.status == ("expanded" if depth == 2 else "ref")
    ref = FileSelection(file_id="root.zip", checksum=root.checksum, path=["entry-0", "entry-0"])
    selected = await read_files_to_envelope([root], ReadFileArgs(refs=[ref]), tool_name="read_file")
    assert selected.files[0].success, selected.files[0].error
    assert selected.files[0].results[0].result == "PRIVATE"
    assert selected.files[0].file_id == root.file_id
    assert selected.files[0].path == ref.path
    assert (await read_selection(root, ref)).text == "PRIVATE"
    with pytest.raises(FileReadError, match="changed"):
        _ = await read_selection(root, ref.model_copy(update={"checksum": "stale"}))


@pytest.mark.parametrize(
    "name", ["../evil", "dir/../../outside", "/root", "C:\\dir\\bad", "a/..\\escape"]
)
def test_reject_unsafe_entry_even_in_manifest(name: str) -> None:
    with pytest.raises(FileReadError):
        _ = read_archive(_zip(name, b"x"), ArchiveBudget(), name="test.zip")


def test_archive_shared_budget() -> None:
    limits = ArchiveBudget(remaining_bytes=5)
    raw = _zip("safe.txt", b"abc")
    assert read_archive(raw, limits, name="test.zip")[0].content is None
    assert read_archive(raw, limits, name="test.zip", expand=1)[0].content == b"abc"
    with pytest.raises(FileReadError):
        _ = read_archive(raw, limits, name="test.zip", expand=1)


async def test_search_crosses_virtual_boundary_and_diff_keeps_tail(tmp_path: Path) -> None:
    original = (
        "A\n"
        + "я" * 3994
        + " СРОК оплаты 10 дней\nпередача\nсрок оплаты 30 дней\n"
        + "абв\n" * 140000
    )
    ref = FileSelection(file_id="contract.txt")
    root = _file(tmp_path / ref.file_id, original.encode())
    left = await read_selection(root, ref)
    assert left.text == original
    args = GrepFilesArgs(
        refs=[ref],
        pattern=["срок оплаты", "оплаты"],
        ignore_case=True,
        whole_word=True,
        before=1,
        after=1,
        limit=1,
    )
    search = MarkdownSearch(args)
    search.add(left)
    match = search.result.matches[0]
    assert match.line == 2 and match.page == 0
    assert match.before == ["A"] and match.after == ["передача"]
    assert search.result.next_offset == 1
    more = MarkdownSearch(args.model_copy(update={"offset": 1}))
    more.add(left)
    assert [m.line for m in more.result.matches] == [4]
    right = await read_selection(
        _file(tmp_path / ref.file_id, (original + "СРОК 90").encode()), ref
    )
    diff = compare_markdown(left, right)
    assert "+СРОК 90" in diff
    changes = comparison_changes(diff)
    assert len(changes) == 1 and "+СРОК 90" in changes[0].evidence and "140" in changes[0].address
    expression = MarkdownSearch(
        GrepFilesArgs(refs=[ref], mode="regex", pattern=r"СРОК \d+", whole_line=True)
    )
    expression.add(right)
    assert expression.result.matches[0].line == 140005
    assert expression.result.matches[0].ref.checksum != left.ref.checksum


def test_search_requires_explicit_scope_and_safe_pattern() -> None:
    with pytest.raises(ValueError):
        _ = GrepFilesArgs(pattern="test")
    with pytest.raises(ValueError):
        _ = MarkdownSearch(GrepFilesArgs(company=True, pattern="(?R)", mode="regex"))


def test_nested_uris_reject_unversioned_or_ambiguous_paths() -> None:
    selection = FileSelection(file_id="a b", checksum="hash", path=["entry-1", "p3_n2"])
    assert selection_from_uri(file_uri(selection)) == selection
    for uri in [
        "https://example.com",
        "platform-file:root?path=entry-1",
        "platform-file:root?checksum=one&checksum=two",
        "platform-file:root?extra=test",
    ]:
        with pytest.raises(ValueError):
            _ = selection_from_uri(uri)


@pytest.mark.parametrize(("text", "occurrence", "message"), [
    ("other", None, "not found"),
    ("private", 2, "exceeds"),
    ("private private", None, "matched 2 times"),
])
def test_edit_diagnostics_do_not_disclose_file_contents(text: str, occurrence: int | None, message: str) -> None:
    from core.errors.boundary import InvalidOperationArguments
    from core.files.operations import EditFileArgs

    patch = EditFileArgs(
        file_id="note", search_text="private", replacement_text="sensitive",
        occurrence=occurrence, expected_checksum="version",
    )
    with pytest.raises(InvalidOperationArguments, match=message) as error:
        _ = patch.apply(text)
    assert all(value not in str(error.value) for value in ("private", "sensitive", "other", "version"))


def test_addressed_edit_preserves_whitespace_and_first_image() -> None:
    from core.files.operations import EditFileArgs

    src = "![схема](platform-file:A)"
    text = f"{src}  \n{src}  \n"
    patch = EditFileArgs(
        file_id="x",
        search_text=src + "  ",
        replacement_text="![другая](platform-file:B)",
        expected_checksum="v1",
    )
    with pytest.raises(ValueError, match="matched 2"):
        _ = patch.apply(text)
    updated, count = patch.model_copy(update={"occurrence": 2}).apply(text)
    assert count == 1 and updated == src + "  \n![другая](platform-file:B)\n"
    with pytest.raises(ValueError, match="expected_checksum"):
        _ = EditFileArgs(file_id="x", search_text="x", replacement_text="", occurrence=1)


async def test_image_reference_assembly_and_binary_change(tmp_path: Path) -> None:
    from PIL import Image

    images: list[FileRef] = []
    for i, color in enumerate(["red", "red", "blue"]):
        stream = BytesIO()
        Image.new("RGB", (10, 10), color).save(stream, format="PNG")
        images.append(_file(tmp_path / f"scan{i}.png", stream.getvalue()))
    first = images[0]
    selected = FileSelection(file_id=first.original_name, checksum=first.checksum)
    original = await read_files_to_envelope([first], ReadFileArgs(), tool_name="read_file")
    item = original.files[0]
    assert item.success and not item.coverage.tree_complete
    assert file_uri(selected) in item.results[0].result
    assert (await read_selection(first, selected, embed_images=True)).text == item.results[0].result
    left, same, changed = [
        await read_selection(img, FileSelection(file_id=img.original_name)) for img in images
    ]
    assert not compare_markdown(left, same)
    assert left.warnings and "sha256=" in compare_markdown(left, changed)


def _tar(name: str, payload: bytes, *, symlink: bool = False) -> bytes:
    stream = BytesIO()
    with TarFile(fileobj=stream, mode="w") as package:
        member = TarInfo(name)
        if symlink:
            member.type = SYMTYPE
            member.linkname = "../private"
        else:
            member.size = len(payload)
        package.addfile(member, BytesIO(payload))
    return stream.getvalue()


@pytest.mark.parametrize("suffix", [".zip", ".tar", ".tar.gz", ".txt.gz", ".rar", ".7z"])
async def test_container_directory_and_open_member(tmp_path: Path, suffix: str) -> None:
    content = b"unique text inside"
    if suffix == ".zip":
        data = _zip("a.txt", content)
    elif suffix == ".tar.gz":
        data = gzip.compress(_tar("a.txt", content))
    else:
        data = (FORMATS_DIR / ("bundle" + suffix)).read_bytes()
    root = _file(tmp_path / ("bundle" + suffix), data)
    overview = (
        await read_files_to_envelope(
            [root], ReadFileArgs(mode="overview", budget=0), tool_name="read_file"
        )
    ).files[0]
    assert overview.success and overview.page_layout.pages_total == 1
    listed = (await read_files_to_envelope([root], ReadFileArgs(), tool_name="read_file")).files[0]
    assert listed.success and listed.page_layout.unit == "entry"
    assert "unique text" not in listed.model_dump_json()
    child = listed.nested[0].ref
    assert child and child.path == ["entry-0"] and child.checksum == root.checksum
    assert (await read_selection(root, child)).text == content.decode()
    expanded = (
        await read_files_to_envelope([root], ReadFileArgs(max_depth=1), tool_name="read_file")
    ).files[0]
    assert content.decode() in expanded.results[0].result
    assert expanded.coverage.tree_complete


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("test.tar", _tar("link", b"", symlink=True)),
        ("test.tar", _tar("../forbidden", b"private")),
        ("test.tar", b"not a package"),
        ("test.txt.gz", b"bad stream"),
        ("test.tar.gz", gzip.compress(_tar("../forbidden", b"private"))),
        pytest.param("test.7z", b"bad archive", id="broken-7z"),
        pytest.param("test.rar", b"bad archive", id="broken-rar"),
    ],
)
async def test_container_unreadable_is_not_empty(tmp_path: Path, name: str, data: bytes) -> None:
    root = _file(tmp_path / name, data)
    for mode in (ReadFileArgs(mode="overview"), ReadFileArgs()):
        result = (await read_files_to_envelope([root], mode, tool_name="read_file")).files[0]
        assert not result.success and result.error and not result.coverage.tree_complete


@pytest.mark.parametrize("suffix", [".rar", ".7z"])
def test_packed_member_respects_shared_limit(suffix: str) -> None:
    path = FORMATS_DIR / ("bundle" + suffix)
    with pytest.raises(FileReadError, match="limit"):
        read_archive(path.read_bytes(), ArchiveBudget(remaining_bytes=5), name=path.name, expand=1)


@pytest.mark.parametrize("suffix", [".ods", ".odp"])
async def test_opendocument_overview_and_content(tmp_path: Path, suffix: str) -> None:
    name = "invoice" + suffix
    ref = _file(tmp_path / name, (FORMATS_DIR / name).read_bytes())
    for args in (ReadFileArgs(mode="overview"), ReadFileArgs()):
        result = (await read_files_to_envelope([ref], args, tool_name="read_file")).files[0]
        assert result.success and result.page_layout.pages_total == 1
        assert result.page_layout.unit == ("sheet" if suffix == ".ods" else "slide")
        if args.mode != "overview":
            assert "invoice" in result.results[0].result


async def test_spreadsheet_repeats_keep_coordinates_and_bound_expansion(tmp_path: Path) -> None:
    def sheet(count: int) -> bytes:
        content = f"""<office:document-content
          xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
          xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
          xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
          <office:body><office:spreadsheet><table:table table:name="Items">
          <table:table-row><table:table-cell table:number-columns-repeated="2"/>
          <table:table-cell table:number-columns-repeated="{count}">
          <text:p>invoice<text:s text:c="2"/>42</text:p></table:table-cell>
          </table:table-row></table:table></office:spreadsheet></office:body></office:document-content>"""
        return _zip("content.xml", content.encode())

    refs = [_file(tmp_path / f"rows-{count}.ods", sheet(count)) for count in (2, 1_048_576)]
    valid, oversized = (await read_files_to_envelope(refs, ReadFileArgs(), tool_name="read_file")).files
    assert valid.success and "|  |  | invoice  42 | invoice  42 |" in valid.results[0].result
    assert not oversized.success and "limit" in (oversized.error or "")


@pytest.mark.parametrize("suffix", [".sig", ".sgn"])
async def test_signature_metadata_never_asserts_trust(tmp_path: Path, suffix: str) -> None:
    name = "invoice" + suffix
    good = _file(tmp_path / name, (FORMATS_DIR / name).read_bytes())
    bad = _file(tmp_path / ("broken" + suffix), b"not a signed container")
    parsed, invalid = (await read_files_to_envelope([good, bad], ReadFileArgs(), tool_name="read_file")).files
    assert parsed.success and "Linnex Fixture" in parsed.results[0].result
    assert "не проверены" in parsed.results[0].result
    assert not invalid.success and invalid.error


def test_gzip_respects_shared_expansion_limit() -> None:
    with pytest.raises(FileReadError, match="limit"):
        _ = read_archive(
            gzip.compress(b"sample"), ArchiveBudget(remaining_bytes=5), name="x.txt.gz", expand=1
        )


async def test_email_archive_pdf_embedded_file_uses_one_address_chain(tmp_path: Path) -> None:
    with pymupdf.open() as doc:
        page = doc.new_page()
        _ = page.insert_text((36, 36), "Invoice and delivery details of shipment")
        _ = page.insert_image(pymupdf.Rect(36, 70, 210, 120), stream=png_with_text("Proof"))
        doc.embfile_add("proof.txt", b"NESTED_PROOF")
        payload = doc.tobytes()
    msg = EmailMessage()
    msg["Subject"] = "Order"
    msg.set_content("See attached invoice.")
    msg.add_attachment(
        _zip("invoice.pdf", payload), maintype="application", subtype="zip", filename="invoice.zip"
    )
    root = _file(tmp_path / "mail.eml", msg.as_bytes())
    listing = (await read_files_to_envelope([root], ReadFileArgs(), tool_name="read_file")).files[0]
    assert listing.success and len(listing.nested) == 1
    assert listing.nested[0].original_name == "invoice.zip"
    assert "NESTED_PROOF" not in listing.model_dump_json()
    batch = await read_files_to_envelope([root], ReadFileArgs(max_depth=3), tool_name="read_file")
    result = batch.files[0]
    assert result.success, result.error
    assert "NESTED_PROOF" in result.results[0].result
    children = result.nested[0].children[0].children
    assert len(children) == 2
    image, leaf = children
    assert image.ref and image.ref != leaf.ref and image.content_type.startswith("image/")
    selected = (
        await read_files_to_envelope([root], ReadFileArgs(refs=[image.ref]), tool_name="read_file")
    ).files[0]
    assert selected.success and selected.kind == "image" and selected.path == image.ref.path
    assert leaf.ref and leaf.ref.checksum == root.checksum and len(leaf.ref.path) == 3
    assert leaf.original_name == "proof.txt"
    assert leaf.bytes_b64 is None
    reopened = (
        await read_files_to_envelope([root], ReadFileArgs(refs=[leaf.ref]), tool_name="read_file")
    ).files[0]
    assert reopened.results[0].result == "NESTED_PROOF"
    assert (await read_selection(root, leaf.ref)).text == "NESTED_PROOF"


def test_grep_line_count_occurrences_and_overlapping_context() -> None:
    ref = FileSelection(file_id="a")
    source = MarkdownSource(ref, "one.txt", "top\n0\nоплата оплата\n1\nОплата\nlast", [0], [0], [])

    def run(**kwargs) -> MarkdownSearch:
        search = MarkdownSearch(
            GrepFilesArgs(pattern="оплата", refs=[ref], ignore_case=True, **kwargs)
        )
        search.add(source)
        return search

    counted = run(output="count").result
    assert not counted.matches and counted.files[0].matching_lines == 2
    assert counted.files[0].occurrences == 3
    terms = run(output="occurrences").result.matches
    assert [(m.line, m.column) for m in terms] == [(3, 1), (3, 8), (5, 1)]
    hits = run(before=2, after=2).result.matches
    assert [
        s for hit in hits for s in [*hit.before, hit.text, *hit.after]
    ] == source.text.splitlines()
    assert run(output="exists").result.exists is True
    assert "оплата" not in run(output="exists").result.model_dump_json()
    clipped = run(max_per_file=1).result
    assert len(clipped.matches) == 1 and not clipped.complete and clipped.limited == [ref]
    assert clipped.next_offset is None
    resumed = run(output="occurrences", limit=1, offset=1).result
    assert resumed.matches[0].column == 8 and resumed.next_offset == 2


def test_grep_excludes_partial_negatives_and_empty_selection() -> None:
    ref = FileSelection(file_id="a")
    with pytest.raises(ValueError):
        _ = GrepFilesArgs(pattern="not found", refs=[], glob="*.txt")
    search = MarkdownSearch(
        GrepFilesArgs(pattern="not found", refs=[ref], output="without_matches")
    )
    search.add(MarkdownSource(ref, "one", "text", [0], [0], ["unreadable page"]))
    assert not search.result.complete and not search.result.files and search.result.exists is None
    other = FileSelection(file_id="b")
    search.add(MarkdownSource(other, "two", "other", [0], [0], []))
    assert [f.ref.file_id for f in search.result.files] == ["b"]


@pytest.mark.parametrize(
    ("pattern", "mode", "expected"),
    [
        ("[abc]", "literal", [1]),
        ("[abc]", "regex", [1, 2]),
        ("Ёж", "literal", [3, 4]),
    ],
)
def test_grep_regex_and_literal_boundaries(pattern, mode, expected) -> None:
    ref = FileSelection(file_id="a")
    search = MarkdownSearch(
        GrepFilesArgs(
            pattern=pattern, refs=[ref], mode=mode, whole_word=pattern == "Ёж", ignore_case=True
        )
    )
    search.add(
        MarkdownSource(ref, "example", "[abc]\nab\nёж\nЁж-птица\nеж\nёж2\nёжик", [0], [0], [])
    )
    assert [m.line for m in search.result.matches] == expected


async def test_search_archive_masks_and_reopen_hit(tmp_path: Path) -> None:
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr("docs/one.txt", b"found visible")
        archive.writestr("hidden/two.txt", b"found excluded")
        archive.writestr("docs/inner.zip", _zip("three.txt", b"found nested"))
        archive.writestr("other.md", b"found wrong extension")
    root = _file(tmp_path / "root.zip", out.getvalue())
    ref = FileSelection(file_id="root.zip")
    search = MarkdownSearch(
        GrepFilesArgs(
            refs=[ref], archive_depth=2, glob="*.txt", exclude=["hidden/*"], pattern="found"
        )
    )
    await search.scan(root, ref)
    result = search.result
    assert result.complete and result.searched == 2, result.skipped
    assert [hit.ref.path for hit in result.matches] == [["entry-0"], ["entry-2", "entry-0"]]
    assert [hit.text for hit in result.matches] == ["found visible", "found nested"]
    for hit in result.matches:
        assert hit.ref.checksum == root.checksum
        assert (await read_selection(root, hit.ref)).text == hit.text


def test_whole_line_and_file_boundaries() -> None:
    refs = [FileSelection(file_id=f"source-{n}") for n in range(3)]
    words = ["ёж", "ЁЖ", "Ёж-птица", "ёж2", "еж"]
    exact = MarkdownSearch(
        GrepFilesArgs(pattern="ёж", whole_line=True, refs=refs, ignore_case=True)
    )
    exact.add(MarkdownSource(refs[0], "one.txt", "\n".join(words), [0], [0], []))
    assert [match.text for match in exact.result.matches] == words[:2]
    search = MarkdownSearch(GrepFilesArgs(pattern="срок оплаты", refs=refs))
    for ref, text in zip(refs, ["срок ", "оплаты", "я" * 65533 + "срок оплаты"], strict=True):
        search.add(MarkdownSource(ref, "one.txt", text, [0], [0], []))
    assert [(hit.ref, hit.column) for hit in search.result.matches] == [(refs[2], 65534)]


async def test_search_explicit_text_pdf_and_nested_word_in_order(tmp_path: Path) -> None:
    with pymupdf.open() as doc:
        _ = doc.new_page().insert_text(
            (36, 36), "DELIVERY digital evidence from the transport register"
        )
        pdf = doc.tobytes()
    files = [
        _file(tmp_path / "one.txt", b"DELIVERY text"),
        _file(tmp_path / "two.pdf", pdf),
        _file(tmp_path / "three.zip", _zip("three.docx", docx_heading_table_list_png("DELIVERY"))),
    ]
    refs = [
        FileSelection(
            file_id=item.original_name,
            checksum=item.checksum,
            path=["entry-0"] if index == 2 else [],
        )
        for index, item in enumerate(files)
    ]
    search = MarkdownSearch(GrepFilesArgs(refs=refs, pattern="DELIVERY"))
    for item, ref in zip(files, refs, strict=True):
        await search.scan(item, ref)
    assert not search.result.skipped and search.result.searched == 3
    assert list(dict.fromkeys(hit.ref.file_id for hit in search.result.matches)) == [
        ref.file_id for ref in refs
    ]
    for hit in search.result.matches:
        assert hit.ref in refs and "DELIVERY" in hit.text


async def test_scan_blank_and_outside_are_distinct(tmp_path: Path) -> None:
    with pymupdf.open() as doc:
        _ = doc.new_page()
        blank = _file(tmp_path / "blank.pdf", doc.tobytes())
    scan = _file(tmp_path / "scan.pdf", pdf_printed_page("SCAN MARKER"))
    batch = await read_files_to_envelope([blank, scan], ReadFileArgs(), tool_name="read_file")
    empty, skipped = batch.files
    assert empty.success and empty.coverage.tree_complete and not empty.nested
    assert skipped.success and not skipped.coverage.tree_complete and skipped.nested
    assert (
        "platform-file:" in skipped.results[0].result
        and "SCAN MARKER" not in skipped.results[0].result
    )
    outside = (
        await read_files_to_envelope([blank], ReadFileArgs(page_start=1), tool_name="read_file")
    ).files[0]
    assert outside.stop_reason == "out_of_range" and not outside.coverage.scope_complete


async def test_markdown_roundtrip_keeps_structure_and_escaping(tmp_path: Path) -> None:
    body = (
        "# Title\n\n- first\n  - nested\n\n"
        "| Key | Value |\n|---|---|\n| one | a\\|b |\n\n"
        "Before [^1]\n\n![Picture](platform-file:figure?checksum=abc)\n\nAfter\n\n"
        "Literal ``a`b``\n\n```text\n# literal\n```\n\n[^1]: Footnote"
    )
    root = _file(tmp_path / "manual.md", body.encode())
    for _ in range(2):
        result = (
            await read_files_to_envelope([root], ReadFileArgs(), tool_name="read_file")
        ).files[0]
        assert result.success and "".join(page.result for page in result.results) == body


async def test_same_archive_paths_distinct_identity_and_empty_file(tmp_path: Path) -> None:
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr("same.txt", b"hello world")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("same.txt", b"")
    root = _file(tmp_path / "two.zip", out.getvalue())
    listing = (await read_files_to_envelope([root], ReadFileArgs(), tool_name="read_file")).files[0]
    assert listing.success, listing.error
    first, second = listing.nested
    assert first.original_name == second.original_name
    assert first.ref and second.ref and first.ref != second.ref
    results = (
        await read_files_to_envelope(
            [root, root],
            ReadFileArgs(refs=[first.ref, second.ref], budget=8),
            tool_name="read_file",
        )
    ).files
    assert results[0].success and results[0].continuation.has_more
    assert results[1].success and not results[1].continuation.has_more
    assert not any(item.result for item in results[1].results)


def _illustrated_word(images: list[bytes]) -> bytes:
    doc = Document()
    for n, image in enumerate(images):
        _ = doc.add_paragraph(
            f"Section {n} has a description of the illustrated accounting procedure and payment requirements."
        )
        _ = doc.add_picture(BytesIO(image))
    _ = doc.add_paragraph("END OF PROCEDURE")
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


@pytest.mark.usefixtures("office_app")
async def test_word_only_selected_image_reaches_vision(
    tmp_path: Path,
    mock_llm_with_queue: Callable[[list[str]], MockLLM],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    root = _file(
        tmp_path / "word.docx", _illustrated_word([png_with_text("one"), png_with_text("two")])
    )
    _ = mock_llm_with_queue(["SECOND_IMAGE"])
    directory = (await read_files_to_envelope([root], ReadFileArgs(), tool_name="read_file")).files[
        0
    ]
    assert directory.success, directory.error
    assert not await mock_llm_capture()
    first, second = directory.nested
    assert first.ref and second.ref and first.ref != second.ref
    assert second.ref.checksum == root.checksum and second.checksum != first.checksum
    text = directory.results[0].result
    assert (
        text.index("Section 0")
        < text.index(file_uri(first.ref))
        < text.index("Section 1")
        < text.index(file_uri(second.ref))
        < text.index("END OF PROCEDURE")
    )
    opened = (
        await read_files_to_envelope(
            [root], ReadFileArgs(refs=[second.ref], image_mode="ocr"), tool_name="read_file"
        )
    ).files[0]
    assert opened.success, opened.error
    assert opened.path == second.ref.path and "SECOND_IMAGE" in opened.results[0].result
    assert len(await mock_llm_capture()) == 1


@pytest.mark.usefixtures("office_app")
async def test_archive_word_duplicate_picture_references_and_expansion(
    tmp_path: Path,
    mock_llm_with_queue: Callable[[list[str]], MockLLM],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    picture = png_with_text("same")
    root = _file(tmp_path / "report.zip", _zip("word.docx", _illustrated_word([picture, picture])))
    _ = mock_llm_with_queue(["OCR_AND_DESCRIPTION"])
    refs = (
        await read_files_to_envelope([root], ReadFileArgs(max_depth=2), tool_name="read_file")
    ).files[0]
    assert refs.success, refs.error
    assert not await mock_llm_capture()
    first, second = refs.nested[0].children
    assert (
        first.ref and second.ref and first.ref != second.ref and first.checksum == second.checksum
    )
    text = refs.results[0].result
    assert "Section 0" in text and file_uri(first.ref) in text and file_uri(second.ref) in text
    expanded = (
        await read_files_to_envelope(
            [root], ReadFileArgs(max_depth=2, image_mode="describe"), tool_name="read_file"
        )
    ).files[0]
    assert expanded.success, expanded.error
    text = expanded.results[0].result
    assert text.count("OCR_AND_DESCRIPTION") == 2
    assert (
        text.index(file_uri(first.ref))
        < text.index("OCR_AND_DESCRIPTION")
        < text.index("Section 1")
    )
    assert (
        text.index(file_uri(second.ref))
        < text.rindex("OCR_AND_DESCRIPTION")
        < text.index("END OF PROCEDURE")
    )
    assert len(await mock_llm_capture()) == 1


@pytest.mark.timeout(150)
async def test_archive_directory_pages_keep_every_link_without_expansion(tmp_path: Path) -> None:
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for index in range(2017):
            archive.writestr(f"{index:04d}.txt", b"not extracted")
    root = _file(tmp_path / "big.zip", out.getvalue())
    start = 0
    while start < 2017:
        args = ReadFileArgs(page_start=start, budget=6000)
        result = (await read_files_to_envelope([root], args, tool_name="read_file")).files[0]
        assert result.success and result.pages_total == 2017, result.error
        assert 0 < len(result.nested) <= args.max_nested
        assert len(result.results) == len(result.nested)
        for item, page in zip(result.nested, result.results, strict=True):
            assert item.ref and item.ref.path == [f"entry-{start}"]
            assert item.status == "ref" and item.bytes_b64 is None and item.file_id is None
            assert file_uri(item.ref) in page.result and "not extracted" not in page.result
            start += 1
        if start == 2017:
            assert result.complete and not result.continuation.has_more
        else:
            assert result.truncated and result.continuation.next_page_start == start
            assert result.continuation.next_offset == 0


async def test_mixed_archive_errors_are_local_and_search_is_partial(tmp_path: Path) -> None:
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for name in ["locked", "broken", "spanned", "normal"]:
            archive.writestr(name + ".txt", "SECRET_" + name)
    # Model the three central-directory conditions without relying on external ZIP tools.
    data = bytearray(out.getvalue())
    first = data.index(b"PK\x01\x02")
    data[first + 8] |= 1
    third = data.index(b"PK\x01\x02", data.index(b"PK\x01\x02", first + 4) + 4)
    data[third + 34] = 1
    data[data.index(b"SECRET_broken")] = ord("X")
    root = _file(tmp_path / "mixed.zip", bytes(data))
    result = (
        await read_files_to_envelope([root], ReadFileArgs(max_depth=1), tool_name="read_file")
    ).files[0]
    assert result.success and result.status == "partial" and result.coverage.failed == 3, (
        result.error
    )
    assert [item.error for item in result.nested] == [
        "Encrypted ZIP entry",
        "Damaged ZIP entry",
        "Multi-volume ZIP entry",
        None,
    ]
    assert "SECRET_normal" in result.results[-1].result
    assert all("SECRET_" not in page.result for page in result.results[:-1])
    ref = FileSelection(file_id=root.original_name)
    search = MarkdownSearch(GrepFilesArgs(refs=[ref], pattern="SECRET", archive_depth=1))
    await search.scan(root, ref)
    assert not search.result.complete and len(search.result.skipped) == 3
    assert [item.text for item in search.result.matches] == ["SECRET_normal"]


async def test_email_with_same_named_archives_honors_recursive_budget(tmp_path: Path) -> None:
    mail = EmailMessage()
    mail.set_content("Two attachments")
    for body in [b"first proof", b"second proof"]:
        mail.add_attachment(
            _zip("record.txt", body), maintype="application", subtype="zip", filename="data.zip"
        )
    root = _file(tmp_path / "mail.zip", _zip("letter.eml", mail.as_bytes()))
    for depth in (1, 2, 3):
        result = (
            await read_files_to_envelope(
                [root], ReadFileArgs(max_depth=depth), tool_name="read_file"
            )
        ).files[0]
        assert result.success, result.error
        a, b = result.nested[0].children
        assert a.ref and b.ref and a.ref != b.ref and a.original_name == b.original_name
        assert ("first proof" in result.results[0].result) == (depth == 3)
        assert result.coverage.tree_complete == (depth == 3)
        if depth == 3:
            for child, expected in [(a, "first proof"), (b, "second proof")]:
                ref = child.children[0].ref
                assert ref and (await read_selection(root, ref)).text == expected


async def test_inline_mail_part_by_content_id_without_external_fetch(tmp_path: Path) -> None:
    import asyncio

    requests: list[str] = []

    def on_connect(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        requests.append("received")
        writer.close()

    async with await asyncio.start_server(on_connect, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        mail = EmailMessage()
        mail.set_content(
            f'<p>Invoice</p><img src="cid:logo@example.org"><img src="http://127.0.0.1:{port}/track">',
            subtype="html",
        )
        raw = png_with_text("Authorized logo")
        mail.add_related(raw, maintype="image", subtype="png", cid="<logo@example.org>")
        del list(mail.iter_parts())[1]["Content-Disposition"]
        root = _file(tmp_path / "invoice.eml", mail.as_bytes())
        listing = (await read_files_to_envelope([root], ReadFileArgs(), tool_name="read_file")).files[0]
        assert listing.success and "Invoice" in listing.results[0].result
        assert "track" not in listing.model_dump_json()
        assert len(listing.nested) == 1
        part = next(item for item in listing.nested if item.content_id == "logo@example.org")
        assert part.ref and part.checksum == compute_content_checksum_sha256(raw)
        assert file_uri(part.ref) in listing.results[0].result
        selected = (
            await read_files_to_envelope([root], ReadFileArgs(refs=[part.ref]), tool_name="read_file")
        ).files[0]
        assert selected.success and selected.kind == "image"
        assert requests == []


async def test_locked_corrupt_misnamed_and_blank_pdf(tmp_path: Path) -> None:
    with pymupdf.open() as doc:
        _ = doc.new_page().insert_text((40, 50), "Protected invoice total 123 units")
        locked = _file(
            tmp_path / "locked.pdf",
            doc.tobytes(encryption=pymupdf.mupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user"),
        )
        misnamed = _file(tmp_path / "invoice.txt", doc.tobytes())
    with pymupdf.open() as doc:
        _ = doc.new_page()
        blank = _file(tmp_path / "blank.pdf", doc.tobytes())
    broken = _file(tmp_path / "broken.pdf", b"%PDF-1.7\ntruncated")
    batch = await read_files_to_envelope(
        [locked, broken, misnamed, blank], ReadFileArgs(), tool_name="read_file"
    )
    protected, corrupt, readable, empty = batch.files
    assert protected.status == "partial" and not protected.coverage.scope_complete
    assert "парол" in str(protected.warnings) and "123 units" not in str(protected.results)
    assert corrupt.status == "failed" and corrupt.error and not corrupt.complete
    assert readable.kind == "pdf" and readable.mime_type == "application/pdf"
    assert readable.status == "complete" and "123 units" in readable.results[0].result
    assert empty.status == "complete" and not any(page.result.strip() for page in empty.results)
    for item in [locked, broken]:
        ref = FileSelection(file_id=item.original_name, checksum=item.checksum)
        search = MarkdownSearch(GrepFilesArgs(refs=[ref], pattern="123", output="without_matches"))
        await search.scan(item, ref)
        assert not search.result.files and not search.result.complete
        assert search.result.skipped or search.result.warnings


async def test_grep_targets_separate_name_visible_text_and_markup(tmp_path: Path) -> None:
    from core.files.operations import SearchTarget

    body = (
        "# Payment **terms**\n\n"
        "[Invoice](https://example.invalid/hidden)\n\n"
        "| Plan | Cost |\n|---|---|\n| Basic | 50 |\n\n"
        "```txt\n**literal**\n```\n"
    )
    source = _file(tmp_path / "reference.md", body.encode())
    ref = FileSelection(file_id=source.original_name)
    async def lines(target: SearchTarget, pattern: str) -> list[int]:
        search = MarkdownSearch(GrepFilesArgs(refs=[ref], target=target, pattern=pattern))
        await search.scan(source, ref)
        assert search.result.complete, search.result.skipped
        return [hit.line for hit in search.result.matches]

    assert await lines("name", "reference.md") == [1]
    assert await lines("text", "reference.md") == []
    assert await lines("text", "Payment terms") == [1]
    assert await lines("text", "Invoice") == [3]
    assert await lines("text", "hidden") == []
    assert await lines("text", "Basic") == [7]
    assert await lines("text", "**") == [10]
    assert await lines("markdown", "**") == [1, 10]
    assert await lines("markdown", "hidden") == [3]
    assert await lines("name", "Payment") == []
    source = _file(tmp_path / "reference.txt", b"**literal**")
    ref = FileSelection(file_id=source.original_name)
    assert await lines("text", "**literal**") == [1]


async def test_join_lines_preserves_phrase_addresses_across_document_blocks(tmp_path: Path) -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((36, 36), "The parties agree on the following terms of DELIVERY")
        page.insert_text((36, 75), "COSTS must be paid within thirty business days.")
        raw_pdf = pdf.tobytes()
    word = Document()
    word.add_paragraph("Terms of DELIVERY")
    word.add_paragraph("COSTS payable")
    stream = BytesIO()
    word.save(stream)
    inputs = [
        _file(tmp_path / "offer.pdf", raw_pdf),
        _file(tmp_path / "offer.docx", stream.getvalue()),
        _file(tmp_path / "terms.txt", ("я" * 600000 + "\nDELIVERY\r\nCOSTS\nDELIVERY\n\nCOSTS").encode()),
        _file(tmp_path / "first.txt", b"DELIVERY"),
        _file(tmp_path / "second.txt", b"COSTS"),
        _file(tmp_path / "unknown.zzzz", b"\x00\xff"),
    ]
    refs = [FileSelection(file_id=item.original_name, checksum=item.checksum) for item in inputs]
    search = MarkdownSearch(GrepFilesArgs(
        refs=refs, pattern="DELIVERY COSTS", join_lines=True, output="occurrences",
    ))
    for root, ref in zip(inputs, refs, strict=True):
        await search.scan(root, ref)
    result = search.result
    assert not result.complete and set(result.skipped) == {"unknown.zzzz"}, result.skipped
    assert [hit.ref for hit in result.matches] == [refs[0], refs[1], refs[2], refs[2]]
    for hit in result.matches:
        assert hit.text.splitlines()[0][hit.column - 1:] == "DELIVERY"
        assert hit.text.splitlines()[-1][:hit.end_column] == "COSTS"
        assert hit.end_line == hit.line + len(hit.text.splitlines()) - 1
        assert hit.page == hit.end_page
    assert [(hit.line, hit.end_line) for hit in result.matches[2:]] == [(2, 3), (4, 6)]
    default = MarkdownSearch(GrepFilesArgs(refs=refs, pattern="DELIVERY COSTS"))
    await default.scan(inputs[2], refs[2])
    assert default.result.complete and not default.result.matches


def test_phrase_addresses_independent_of_virtual_window_size() -> None:
    text = "Срок\r\nоплаты, Срок оплаты\nПрочее"
    ref = FileSelection(file_id="terms.txt")
    for width in range(1, len(text) + 1):
        starts = list(range(0, len(text), width))
        search = MarkdownSearch(GrepFilesArgs(
            refs=[ref], pattern="Срок оплаты", join_lines=True, output="occurrences", after=1,
        ))
        search.add(MarkdownSource(ref, ref.file_id, text, starts, list(range(len(starts))), []))
        assert search.result.complete
        first, second = search.result.matches
        assert (first.line, first.column, first.end_line, first.end_column) == (1, 1, 2, 6)
        assert (second.line, second.column, second.end_line, second.end_column) == (2, 9, 2, 19)
        assert first.page == 0 and first.end_page == 11 // width
        assert second.page == 14 // width and second.end_page == 24 // width
        assert second.after == ["Прочее"]


def test_archive_link_cycle_and_unsafe_paths_rejected() -> None:
    data = BytesIO()
    with TarFile(fileobj=data, mode="w") as package:
        for name, target in (("dir/a", "b"), ("dir/b", "a")):
            member = TarInfo(name)
            member.type = SYMTYPE
            member.linkname = target
            package.addfile(member)
    for expand in (0, 2):
        with pytest.raises(FileReadError, match="Unsupported TAR entry type"):
            _ = read_archive(data.getvalue(), ArchiveBudget(), name="links.tar", expand=expand)
        with pytest.raises(FileReadError, match="Unsafe archive entry name"):
            _ = read_archive(_zip("../file", b"secret"), ArchiveBudget(), name="bad.zip", expand=expand)


async def test_repeated_nested_selection_cannot_reset_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.files import operations
    from core.files.reader import engine

    child = _zip("value.txt", b"12345")
    root = _file(tmp_path / "package.zip", _zip("inner.zip", child))
    assert root.file_id and root.checksum
    ref = FileSelection(file_id=root.file_id, checksum=root.checksum, path=["entry-0", "entry-0"])
    monkeypatch.setattr(engine, "ArchiveBudget", lambda: ArchiveBudget(remaining_bytes=len(child) + 5))
    result = await read_files_to_envelope(
        [root, root], ReadFileArgs(refs=[ref, ref]), tool_name="read_file",
    )
    first, second = result.files
    assert first.success and first.results[0].result == "12345"
    assert not second.success and "expansion limit" in (second.error or "")
    for path in (["entry-00"], ["entry-0", "entry-０"]):
        with pytest.raises(FileReadError, match="Non-canonical"):
            _ = await read_selection(root, ref.model_copy(update={"path": path}))
    monkeypatch.setattr(operations, "ArchiveBudget", lambda: ArchiveBudget(remaining_bytes=len(child) + 4))
    for _attempt in range(2):
        with pytest.raises(FileReadError, match="expansion limit"):
            _ = await read_selection(root, ref)


def test_bundle_rewrites_only_inline_image_destinations() -> None:
    code = "```md\n![example](assets/logo.png)\n```\n\n`![example](assets/logo.png)` [open](assets/logo.png)"
    labels = '![north](<assets/logo.png> "logo"){width=100} ![south](assets/logo.png)'
    actual = rewrite_image_paths(code + "\n\n" + labels, {"assets/logo.png": "assets/new.png"})
    assert actual == code + '\n\n![north](assets/new.png "logo"){width=100} ![south](assets/new.png)'
