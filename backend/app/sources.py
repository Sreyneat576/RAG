"""Opens a source: a page picture with the passage highlighted, or the text around it."""

import io
import threading
from pathlib import Path

import pypdfium2
from PIL import Image, ImageDraw

HIGHLIGHT = (255, 221, 0, 90)
PAGE_WIDTH = 1200
one_pdf_at_a_time = threading.Lock()  # the PDF library gives wrong pages when used in parallel


def page_picture(document: dict, page: int, positions: list[dict]) -> bytes:
    picture = _open_page(Path(document["file_path"]), document["file_type"], page).convert("RGBA")
    picture = picture.resize((PAGE_WIDTH, round(picture.height * PAGE_WIDTH / picture.width)))
    layer = Image.new("RGBA", picture.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for place in positions:
        if place["page"] == page:
            left, top, right, bottom = place["box"]
            box = [left * picture.width - 4, top * picture.height - 4, right * picture.width + 4, bottom * picture.height + 4]
            draw.rectangle(box, fill=HIGHLIGHT, outline=(230, 150, 0, 255), width=2)
    result = io.BytesIO()
    Image.alpha_composite(picture, layer).convert("RGB").save(result, "PNG")
    return result.getvalue()


def _open_page(path: Path, file_type: str, page: int) -> Image.Image:
    if file_type == "image":
        picture = Image.open(path)
        picture.seek(page - 1)
        return picture
    with one_pdf_at_a_time:
        pdf = pypdfium2.PdfDocument(path)
        try:
            return pdf[page - 1].render(scale=2).to_pil().copy()
        finally:
            pdf.close()


def text_around(full_text: str, start: int, end: int, extra: int = 1500) -> dict:
    """The passage, with some text before and after it."""
    return {
        "before": ("… " if start > extra else "") + full_text[max(0, start - extra) : start],
        "passage": full_text[start:end],
        "after": full_text[end : end + extra] + (" …" if len(full_text) > end + extra else ""),
    }
