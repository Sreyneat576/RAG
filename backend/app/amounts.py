"""Writes the amounts of KHR'000 columns in full, because the small model often leaves out the unit in the column title."""

import re
from decimal import Decimal

UNIT = re.compile(r"\bKHR\s*['’‘`]\s*000\b", re.IGNORECASE)
AMOUNT = re.compile(r"\d[\d,]*(?:\.\d+)?")
ONLY_AMOUNTS = re.compile(r"[\d,.()\s-]*\d[\d,.()\s-]*")


def in_full(text: str) -> str:
    """Changes only table columns with KHR'000 in their own title. Everything else stays the same: never guess a unit."""
    lines = text.split("\n")
    thousands: list[int] = []
    for number, line in enumerate(lines):
        if not line.startswith("|"):
            thousands = []
            continue
        cells = line.split("|")
        if number + 1 < len(lines) and re.fullmatch(r"[|\s:-]*-[|\s:-]*", lines[number + 1]):  # the column titles
            thousands = [n for n, cell in enumerate(cells) if UNIT.search(cell)]
            cells = [UNIT.sub("KHR", cell) for cell in cells]
        else:
            for n in thousands:
                if n < len(cells) and ONLY_AMOUNTS.fullmatch(cells[n]):
                    cells[n] = AMOUNT.sub(_times_1000, cells[n])
        lines[number] = "|".join(cells)
    return "\n".join(lines)


def _times_1000(amount: re.Match) -> str:
    return f"{(Decimal(amount[0].replace(',', '')) * 1000).normalize():,f}"
