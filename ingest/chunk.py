"""Splits a document into passages of up to 400 tokens with Docling's HybridChunker.

Run this file to see the passages without using the database:
    docker compose run --rm --no-deps ingest python chunk.py
It writes one readable file per document to data/preview.
"""

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from docling_core.transforms.chunker.hierarchical_chunker import ChunkingDocSerializer, ChunkingSerializerProvider
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.transforms.serializer.markdown import MarkdownTableSerializer
from docling_core.transforms.serializer.base import SerializationResult
from docling_core.types.doc import DoclingDocument, GroupLabel, PictureItem, TableItem, TextItem
from transformers import AutoTokenizer

from chart import as_lines
from read_file import ReadFile

MAX_TOKENS = int(os.environ.get("CHUNK_MAX_TOKENS", "400"))
HEADING_SEPARATOR = " > "
WIDE_ROW_TOKENS = MAX_TOKENS * 3 // 4  # leaves room for the headings


@dataclass
class Passage:
    chunk_no: int
    heading: str | None
    content: str
    page: int | None = None
    sheet: str | None = None
    positions: list[dict] = field(default_factory=list)
    tokens: int = 0

    @property
    def text_to_embed(self) -> str:
        """The heading and the text together: this is what search compares with the question."""
        return f"{self.heading}\n{self.content}" if self.heading else self.content


class _Tables(MarkdownTableSerializer):
    """Keeps a table as rows and columns, so a split table can repeat its column names.

    A table with very wide rows does not fit in a passage that way: it would be split between columns and lose
    its row names. Such a table is written as lines instead: "row name: column = value; column = value".
    """

    def serialize(self, *, item, doc_serializer, doc, **kwargs) -> SerializationResult:
        result = super().serialize(item=item, doc_serializer=doc_serializer, doc=doc, **kwargs)
        header, rows = self.get_header_and_body_lines(table_text=result.text)
        longest_row = max((count_tokens(row) for row in rows), default=0)
        if item.data.num_cols > 1 and count_tokens("".join(header)) + longest_row > WIDE_ROW_TOKENS:
            result.text = "\n".join(_table_as_lines(item, doc))
        return result


def _table_as_lines(table: TableItem, doc: DoclingDocument) -> list[str]:
    frame = table.export_to_dataframe(doc)
    columns = [str(c).strip() for c in frame.columns]
    lines = []
    for values in frame.itertuples(index=False, name=None):
        cells = [" ".join(str(v).split()) for v in values]
        name = cells[0]
        facts = [part for c, v in zip(columns[1:], cells[1:]) if v for part in _short_parts(f"{c} = {v}" if c else v)]
        line = ""
        for fact in facts:
            if line and count_tokens(f"{name}: {line}; {fact}") > WIDE_ROW_TOKENS:
                lines.append(f"{name}: {line}")
                line = ""
            line = f"{line}; {fact}" if line else fact
        if name or line:
            lines.append(f"{name}: {line}" if line else name)
    return lines


def _short_parts(text: str) -> list[str]:
    """Cuts a very long text at the space nearest to its middle, until every part is short enough."""
    if count_tokens(text) <= WIDE_ROW_TOKENS * 2 // 3:
        return [text]
    middle = len(text) // 2
    cut = max(text.rfind(" ", 0, middle), 0) or text.find(" ", middle)
    cut = cut if cut > 0 else middle
    return _short_parts(text[:cut].strip()) + _short_parts(text[cut:].strip())


class _TablesAsMarkdown(ChunkingSerializerProvider):

    def get_serializer(self, doc: DoclingDocument) -> ChunkingDocSerializer:
        serializer = ChunkingDocSerializer(doc=doc, table_serializer=_Tables())
        serializer.params = serializer.params.model_copy(update={"compact_tables": True})  # no padding spaces
        return serializer


@lru_cache(maxsize=1)
def _tokenizer():
    return AutoTokenizer.from_pretrained(os.environ.get("TOKENIZER_PATH", "BAAI/bge-m3"))


def count_tokens(text: str) -> int:
    return len(_tokenizer().encode(text, add_special_tokens=False))


def split(file: ReadFile) -> tuple[list[Passage], str]:
    """Returns the passages, and the full text that is shown when a Word or Excel source is opened."""
    document = file.document
    sheets = _sheet_names(document) if file.file_type == "excel" else {}
    # The sheet name is added as a heading later, so keep room for it.
    room = max((count_tokens(name) + 2 for name in sheets.values()), default=0)

    chunker = HybridChunker(
        tokenizer=HuggingFaceTokenizer(tokenizer=_tokenizer(), max_tokens=MAX_TOKENS - room),
        merge_peers=file.file_type != "excel",  # never mix tables or sheets of an Excel file
        repeat_table_header=True,
        always_emit_headings=True,  # a heading with no text below it is kept
        serializer_provider=_TablesAsMarkdown(),
    )

    passages: list[Passage] = []
    text_parts: list[str] = []
    length = 0
    last_heading = None
    split_tables: dict[str, list[tuple[Passage, TableItem]]] = {}

    def add_text(part: str) -> int:
        """Adds to the full text and returns where the part starts."""
        nonlocal length
        if text_parts:
            text_parts.append("\n\n")
            length += 2
        start = length
        text_parts.append(part)
        length += len(part)
        return start

    chunks = chunker.chunk(document)
    if file.file_type in ("pdf", "image"):
        chunks = _join_empty_headings(chunks)
    for chunk in chunks:
        headings = [h.strip() for h in (chunk.meta.headings or []) if h.strip()]
        content = chunk.text.strip()
        if not content:
            if not headings:
                continue
            content = headings[-1]
        items = chunk.meta.doc_items
        first_place = next((p for item in items for p in item.prov), None)

        sheet = sheets.get(first_place.page_no) if first_place else None
        if sheet:
            headings = [sheet, *headings]
        heading = HEADING_SEPARATOR.join(headings) or None

        if heading and heading != last_heading:
            add_text(heading)
        last_heading = heading
        start = add_text(content)

        if file.file_type == "word":
            page, positions = None, [{"start": start, "end": start + len(content)}]
        elif file.file_type == "excel":
            page, positions = None, _excel_positions(items, sheets)
            for position in positions[:1]:
                position.update(start=start, end=start + len(content))  # place in the full text
        else:
            page = first_place.page_no if first_place else None
            positions = _page_positions(items, document)

        passage = Passage(len(passages) + 1, heading, content, page, sheet, positions)
        passage.tokens = count_tokens(passage.text_to_embed)
        passages.append(passage)
        if file.file_type == "excel" and len(items) == 1 and isinstance(items[0], TableItem):
            split_tables.setdefault(items[0].self_ref, []).append((passage, items[0]))

    # Docling leaves out text that it found inside a picture, such as a flowchart or a stamp. Add it at the end.
    for heading, text, item in _text_in_pictures(document):
        start = add_text(text)
        if file.file_type in ("pdf", "image"):
            page, positions = (item.prov[0].page_no if item.prov else None), _page_positions([item], document)
        else:
            page, positions = None, [{"start": start, "end": start + len(text)}]
        passage = Passage(len(passages) + 1, heading, text, page, None, positions)
        passage.tokens = count_tokens(passage.text_to_embed)
        passages.append(passage)

    for parts in split_tables.values():
        _narrow_to_rows(parts)
    return passages, "".join(text_parts)


def _join_empty_headings(chunks) -> Iterator:
    """PDF headings have no levels, so a heading such as "IX. Loan Closing" becomes a passage with no information.

    It is added in front of the next heading instead: "IX. Loan Closing > A. Commitment Letter".
    """
    waiting = []  # headings with no text yet
    above, under = [], None
    for chunk in chunks:
        headings = chunk.meta.headings or []
        if headings and chunk.text.strip() in ("", headings[-1].strip()):
            waiting.append(chunk)
            continue
        if waiting:
            above, under = [c.meta.headings[-1] for c in waiting], headings
        if above and headings == under:
            longer = [*above, *headings]
            if count_tokens(HEADING_SEPARATOR.join(longer) + "\n" + chunk.text) <= MAX_TOKENS:
                chunk.meta.headings = longer
            else:
                yield from waiting  # no room: keep them as they were
        waiting = []
        yield chunk
    yield from waiting


def _text_in_pictures(document: DoclingDocument) -> list[tuple[str, str, PictureItem]]:
    """Heading, text and picture. The backend knows the heading "Text in a picture", so do not change it."""
    result = []
    for picture in document.pictures:
        if chart := as_lines(picture, document):
            result.append((f"Chart: {chart[0]}", chart[1], picture))
            continue
        texts = []
        for item, _ in document.iterate_items(root=picture, traverse_pictures=True):
            if isinstance(item, TextItem) and item.text.strip():
                texts += _short_parts(item.text.strip())
        block = ""
        for text in texts:
            if block and count_tokens(f"{block}\n{text}") > WIDE_ROW_TOKENS:
                result.append(("Text in a picture", block, picture))
                block = ""
            block = f"{block}\n{text}" if block else text
        if len(block) >= 20:  # a few letters from a logo are not useful
            result.append(("Text in a picture", block, picture))
    return result


def _page_positions(items, document: DoclingDocument) -> list[dict]:
    """Boxes to highlight, as parts of the page from 0 to 1, so they fit any zoom level."""
    result = []
    for item in items:
        for place in item.prov:
            size = document.pages[place.page_no].size
            box = place.bbox.to_top_left_origin(page_height=size.height)
            result.append(
                {
                    "page": place.page_no,
                    "box": [
                        round(box.l / size.width, 4),
                        round(box.t / size.height, 4),
                        round(box.r / size.width, 4),
                        round(box.b / size.height, 4),
                    ],
                }
            )
    return result


def _sheet_names(document: DoclingDocument) -> dict[int, str]:
    """Docling saves each Excel sheet as a page and as a group named after the sheet."""
    names = {}
    for group in document.groups:
        if group.label != GroupLabel.SHEET:
            continue
        for item, _ in document.iterate_items(root=group):
            for place in getattr(item, "prov", []):
                names[place.page_no] = group.name
    return names


def _excel_positions(items, sheets: dict[int, str]) -> list[dict]:
    """Excel row numbers of the whole table, as shown in Excel (the first row is 1)."""
    result = []
    for item in items:
        for place in item.prov:
            top = int(min(place.bbox.t, place.bbox.b))
            bottom = int(max(place.bbox.t, place.bbox.b))
            result.append({"sheet": sheets.get(place.page_no), "first_row": top + 1, "last_row": max(bottom, top + 1)})
    return result


def _narrow_to_rows(parts: list[tuple[Passage, TableItem]]) -> None:
    """When a table was split between rows, points each passage to its own rows.

    A very wide table is split between columns too. Then rows cannot be counted, and the whole table stays marked.
    """
    # Each part has the column names, a line below them, and then its own rows.
    counts = [sum(line.startswith("|") for line in passage.content.splitlines()) - 2 for passage, _ in parts]
    table = parts[0][1]
    if min(counts) < 1 or sum(counts) != table.data.num_rows - 1:
        return
    names_row = parts[0][0].positions[0]["first_row"]
    next_row = names_row + 1
    for (passage, _), count in zip(parts, counts):
        passage.positions[0]["first_row"] = names_row if next_row == names_row + 1 else next_row
        passage.positions[0]["last_row"] = next_row + count - 1
        next_row += count


def _write_preview(file: ReadFile, passages: list[Passage], folder: Path) -> Path:
    longest = max((p.tokens for p in passages), default=0)
    lines = [f"# {file.path.name}", "", f"{len(passages)} passages. Longest: {longest} tokens (limit {MAX_TOKENS}).", ""]
    lines += [f"**Warning:** {warning}\n" for warning in file.warnings]
    for p in passages:
        place = f", page {p.page}" if p.page else f", sheet {p.sheet}" if p.sheet else ""
        lines += [f"## Passage {p.chunk_no} ({p.tokens} tokens{place})", "", f"**Heading:** {p.heading or '(none)'}", ""]
        lines += [p.content, "", f"Highlight: `{p.positions}`", "", "---", ""]
    target = folder / f"{file.path.name}.md"
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def main() -> None:
    import sys
    import time

    from read_file import FILE_TYPES, FileRejected, read_file

    source = Path(sys.argv[1] if len(sys.argv) > 1 else "/data/documents")
    target = Path("/data/preview")
    files = [source] if source.is_file() else sorted(f for f in source.iterdir() if f.suffix.lower() in FILE_TYPES)
    if not files:
        print(f"No files to read in {source}.")
    for path in files:
        started = time.monotonic()
        try:
            file = read_file(path)
            passages, _ = split(file)
        except FileRejected as error:
            print(f"{path.name}: NOT ADDED. {error}")
            continue
        preview = _write_preview(file, passages, target)
        print(f"{path.name}: {len(passages)} passages in {time.monotonic() - started:.1f} s -> data/preview/{preview.name}")
        for warning in file.warnings:
            print(f"  Warning: {warning}")


if __name__ == "__main__":
    main()
