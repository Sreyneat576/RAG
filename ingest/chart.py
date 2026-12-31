"""Links the numbers of a simple chart to their years, by their place on the page.

Without this, a chart is only a list of numbers: axis labels and values of several years mixed together.
A chart is changed only when every year has exactly one value. In all other cases it stays as it was: never guess.
"""

import re

from docling_core.types.doc import DoclingDocument, PictureItem, SectionHeaderItem, TextItem

YEAR = re.compile(r"(?:19|20)\d\d")
NUMBER = re.compile(r"\(?[$€]?-?\d[\d.,]*\s*[%MKB]?\)?")
CLOSE = 0.25  # how far a value may be from the middle of its year, as a part of the space between two years


def as_lines(picture: PictureItem, document: DoclingDocument) -> tuple[str, str] | None:
    """The title and a text such as "2024: 20.9%", or None when the chart is not simple enough."""
    if not picture.prov:
        return None
    page = picture.prov[0].page_no
    height = document.pages[page].size.height
    texts = [
        (item.text.strip(), item.prov[0].bbox.to_top_left_origin(page_height=height))
        for item, _ in document.iterate_items(root=picture, traverse_pictures=True)
        if isinstance(item, TextItem) and item.text.strip() and item.prov
    ]
    years = sorted(((t, _middle(b), b.t) for t, b in texts if YEAR.fullmatch(t)), key=lambda y: y[1])
    if len(years) < 3 or len({t for t, _, _ in years}) != len(years) or max(y[2] for y in years) - min(y[2] for y in years) > 5:
        return None
    if [t for t, _, _ in years] != sorted(t for t, _, _ in years):
        return None
    gaps = [b[1] - a[1] for a, b in zip(years, years[1:])]
    if max(gaps) > 1.3 * min(gaps):
        return None

    limit = CLOSE * min(gaps)
    values: dict[str, list[str]] = {t: [] for t, _, _ in years}
    for text, box in texts:
        if YEAR.fullmatch(text) or not NUMBER.fullmatch(text):
            continue
        year, middle, top = min(years, key=lambda y: abs(y[1] - _middle(box)))
        if box.b <= top and abs(middle - _middle(box)) <= limit:
            values[year].append(text)
        elif _middle(box) > years[0][1] - limit:  # not an axis label on the left, and not above a year
            return None
    if any(len(found) != 1 for found in values.values()):
        return None

    words = [t for t, _ in texts if not NUMBER.fullmatch(t) and not YEAR.fullmatch(t)]
    # The title in the chart itself, otherwise the heading above it. "(In Millions USD)" is not a title.
    title = next((t for t in words if not t.startswith("(")), None) or _title(picture, document, page, height)
    if not title:
        return None
    words = [t for t in words if t != title]
    return title, "\n".join([title, *words, *(f"{year}: {found[0]}" for year, found in values.items())])


def _title(picture: PictureItem, document: DoclingDocument, page: int, height: float) -> str | None:
    """The closest heading just above the picture."""
    box = picture.prov[0].bbox.to_top_left_origin(page_height=height)
    above = []
    for item, _ in document.iterate_items(traverse_pictures=False):
        if isinstance(item, SectionHeaderItem) and item.prov and item.prov[0].page_no == page:
            head = item.prov[0].bbox.to_top_left_origin(page_height=height)
            distance = box.t - head.t
            if 0 <= distance <= 0.12 * height and head.l < box.r and head.r > box.l:
                above.append((distance, item.text.strip()))
    return min(above)[1] if above else None


def _middle(box) -> float:
    return (box.l + box.r) / 2
