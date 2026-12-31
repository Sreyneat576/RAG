"""Reads PDF, Word, Excel and scanned files with Docling."""

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
from docling.datamodel.progress import PageCompletedProgress
from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption
from docling.exceptions import ConversionError
from docling_core.types.doc import DoclingDocument

log = logging.getLogger(__name__)

FILE_TYPES = {
    ".pdf": "pdf",
    ".docx": "word",
    ".xlsx": "excel",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".tif": "image",
    ".tiff": "image",
}
MAX_FILE_MB = int(os.environ.get("MAX_FILE_MB", "20"))
MAX_FILE_PAGES = int(os.environ.get("MAX_FILE_PAGES", "100"))


class FileRejected(Exception):
    """The file cannot be added. The message is written for the user."""


@dataclass
class ReadFile:
    path: Path
    file_type: str
    size_bytes: int
    page_count: int | None  # None for Word and Excel
    document: DoclingDocument
    warnings: list[str] = field(default_factory=list)  # parts of the file that were not added, for the user


@lru_cache(maxsize=1)
def _converter() -> DocumentConverter:
    options = PdfPipelineOptions(
        artifacts_path=os.environ.get("DOCLING_ARTIFACTS_PATH"),
        do_ocr=True,  # only pictures of text are read with OCR; real text is taken directly
        ocr_options=RapidOcrOptions(backend="onnxruntime", lang=["en"]),
        do_table_structure=True,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=8),
    )
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.IMAGE, InputFormat.DOCX, InputFormat.XLSX],
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=options),
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=options),
        },
    )


def _count_pdf_pages(path: Path) -> int:
    import pypdfium2

    try:
        pdf = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError as error:
        raise FileRejected("The PDF cannot be opened. It may be damaged or locked with a password.") from error
    try:
        return len(pdf)
    finally:
        pdf.close()


def read_file(path: Path, on_page: Callable[[int, int], None] | None = None) -> ReadFile:
    """on_page(ready, total) is called after each page of a PDF or scan."""
    file_type = FILE_TYPES.get(path.suffix.lower())
    if file_type is None:
        raise FileRejected(f"File type {path.suffix or '(none)'} is not supported. Use PDF, .docx, .xlsx, PNG, JPG or TIFF.")

    size = path.stat().st_size
    if size > MAX_FILE_MB * 1024 * 1024:
        raise FileRejected(f"The file is {size / 1024 / 1024:.1f} MB. The limit is {MAX_FILE_MB} MB.")

    if file_type in ("pdf", "image"):
        pages = _count_pdf_pages(path) if file_type == "pdf" else _count_pictures(path)
        if pages > MAX_FILE_PAGES:
            raise FileRejected(f"The file has {pages} pages. The limit is {MAX_FILE_PAGES} pages.")

    document = _convert(path, on_page)
    if file_type in ("word", "excel"):
        warnings = _word_warnings(path) if file_type == "word" else _excel_warnings(path)
        return ReadFile(path, file_type, size, None, document, warnings)
    with_text = {place.page_no for item, _ in document.iterate_items(traverse_pictures=True) if getattr(item, "text", "") or hasattr(item, "data") for place in item.prov}
    empty = sorted(set(document.pages) - with_text)
    warnings = [f"No text was found on page(s) {', '.join(map(str, empty))}."] if empty else []
    return ReadFile(path, file_type, size, len(document.pages), document, warnings)


def _count_pictures(path: Path) -> int:
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(path) as picture:
            return getattr(picture, "n_frames", 1)
    except (UnidentifiedImageError, OSError) as error:
        raise FileRejected("The picture cannot be opened. It may be damaged.") from error


def _word_warnings(path: Path) -> list[str]:
    import docx

    parts = [part for section in docx.Document(str(path)).sections for part in (section.header, section.footer)]
    text = " ".join(p.text for part in parts for p in part.paragraphs).strip()
    return ["The text at the top and bottom of the pages (header and footer) was not added."] if text else []


def _excel_warnings(path: Path) -> list[str]:
    import openpyxl

    values, formulas = openpyxl.load_workbook(path, data_only=True), openpyxl.load_workbook(path)
    warnings = []
    hidden = [sheet.title for sheet in values.worksheets if sheet.sheet_state != "visible"]
    if hidden:
        warnings.append(f"Hidden sheets were not added: {', '.join(hidden)}.")
    empty = sum(
        cell.data_type == "f" and values[sheet.title][cell.coordinate].value is None
        for sheet in formulas.worksheets
        for row in sheet.iter_rows()
        for cell in row
    )
    if empty:
        warnings.append(f"{empty} formula cells have no saved result, so they were read as empty. Open and save the file in Excel, then add it again.")
    return warnings


def _convert(path: Path, on_page: Callable[[int, int], None] | None) -> DoclingDocument:
    """Docling can skip pages it failed to read and still return a document, so anything but full success is refused."""

    def on_event(event) -> None:
        if on_page and isinstance(event, PageCompletedProgress):
            on_page(event.completed_pages, event.total_pages)

    try:
        result = _converter().convert(path, progress_callback=on_event)
    except ConversionError as error:
        log.error("%s: %s", path.name, error)
        raise FileRejected("The file cannot be read. It may be damaged, or its real type may be different from its name.") from error
    if result.status != ConversionStatus.SUCCESS:
        log.error("%s: %s %s", path.name, result.status, [e.error_message for e in result.errors])
        raise FileRejected("Some pages could not be read, so nothing was added. Try again, or check the file.")
    return result.document
