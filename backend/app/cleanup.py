"""Small changes to a passage before the model reads it. The saved passage and the source page stay the same."""

import re

from . import amounts

# A cash flow statement may start from the result BEFORE tax and still call it "net profit". The income statement has the
# real net profit, so this row is left out. The Annual Report 2025 gave 3,737,371 instead of 3,115,256.
CASH_FLOW_RESULT = re.compile(r"^\|\s*net\s*\(?(?:loss|profit|income)\b[^|]*\|.*\n?", re.IGNORECASE | re.MULTILINE)

# "2. Any type of bribery ..." looks like source [2] to the model, and it then showed the wrong document.
DOUBLE_NUMBER = re.compile(r"^\d+\.\s*(?=[ivx]+\)|\d+\.|\()", re.MULTILINE)
LIST_NUMBER = re.compile(r"^\d+\.\s+", re.MULTILINE)


def for_model(passage: dict) -> dict:
    text = amounts.in_full(passage["content"])
    if "cash flow" in (passage["heading"] or "").lower():
        text = CASH_FLOW_RESULT.sub("", text)
    text = LIST_NUMBER.sub("- ", DOUBLE_NUMBER.sub("", text))
    return {**passage, "content": text}
