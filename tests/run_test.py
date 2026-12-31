"""Tests the search and the answers with the questions in the CSV files.

Run these in PowerShell, in the rag-assistant folder. The app must be running (docker compose up -d).

1. Search only, without the language model. Use it to choose RELEVANCE_CUTOFF:
    docker compose run --rm --no-deps -v ./tests:/srv/tests backend python tests/run_test.py search

2. The full test, with answers. It writes tests/results-<questions>-<model>.csv:
    docker compose run --rm --no-deps -v ./tests:/srv/tests backend python tests/run_test.py answers

Options:
    search  --file test_questions.csv     (normally tuning_questions.csv)
    answers --file tuning_questions.csv   (normally test_questions.csv)
    answers --model qwen3.5:4b            (normally the model in .env)

The questions are not saved as chats. Files cannot be added while the answers test runs.
For Word files only the file name is checked, because Word has no page numbers. A person checks the text.
"""

import argparse
import csv
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent))  # so that "app" can be imported

from app import config, llm, prompt  # noqa: E402
from app import search as app_search  # noqa: E402
from app.db import answering, connect  # noqa: E402

COLUMNS = ["id", "type", "question", "expected_answer", "expected_file", "expected_page"]
TYPES = ("ordinary", "exact", "unanswerable")
PAGE_FILES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff")
CUTOFFS = [n / 100 for n in range(30, 71, 2)]
NO_CUTOFF = float("-inf")
MAX_SECONDS = 30


# ---------- Questions ----------


def read_questions(path: Path) -> list[dict]:
    """Stops with a clear message if the file has a mistake, before the long test starts."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != COLUMNS:
                sys.exit(f"{path.name}: the first line must be: {','.join(COLUMNS)}")
            rows = [{name: (row[name] or "").strip() for name in COLUMNS} for row in reader]
    except FileNotFoundError:
        sys.exit(f"{path.name} was not found in the tests folder.")
    except UnicodeDecodeError:
        sys.exit(f"{path.name}: in Excel, save it as 'CSV UTF-8 (Comma delimited)'.")

    rows = [row for row in rows if any(row.values())]
    if not rows:
        sys.exit(f"{path.name} has no questions yet.")
    mistakes = [f"  question {row['id'] or '(no id)'}: {text}" for row in rows if (text := _mistake(row))]
    if len({row["id"] for row in rows}) < len(rows):
        mistakes.append("  two questions have the same id")
    if mistakes:
        sys.exit(f"Please correct {path.name}:\n" + "\n".join(mistakes))
    return rows


def _mistake(row: dict) -> str | None:
    if not row["id"] or not row["question"]:
        return "the id or the question is empty"
    if row["type"] not in TYPES:
        return f"the type must be one of: {', '.join(TYPES)}"
    if not answerable(row):
        return None
    file_type = Path(row["expected_file"]).suffix.lower()
    if file_type in PAGE_FILES and not re.fullmatch(r"[1-9][0-9]*", row["expected_page"]):
        return "expected_page must be a page number, such as 3"
    if file_type == ".xlsx" and not sheet_and_row(row["expected_page"]):
        return "expected_page must look like: SheetName row 12"
    if file_type not in (*PAGE_FILES, ".xlsx", ".docx"):
        return "expected_file must be a full file name, such as policy.pdf"
    return None


def answerable(row: dict) -> bool:
    return row["type"] != "unanswerable"


def is_word(row: dict) -> bool:
    return answerable(row) and row["expected_file"].lower().endswith(".docx")


def sheet_and_row(text: str) -> tuple[str, int] | None:
    match = re.fullmatch(r"(.+?)\s+row\s+([0-9]+)", text, re.IGNORECASE)
    return (match[1].strip().lower(), int(match[2])) if match else None


# ---------- Database (only reading) ----------


def check_files(questions: list[dict]) -> None:
    """A file name with a typing mistake would look like a bad search, so stop first."""
    with connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        in_database = {row["file_name"].lower() for row in db.execute("SELECT file_name FROM documents")}
    expected = {row["expected_file"] for row in questions if answerable(row)}
    missing = sorted(name for name in expected if name.lower() not in in_database)
    if missing:
        sys.exit("These expected files are not in the app. Add them, or correct the names:\n  " + "\n  ".join(missing))


def add_positions(passages: list[dict]) -> None:
    """Adds the pages or Excel rows of each passage, to compare them with the expected page."""
    with connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        rows = db.execute("SELECT id, positions FROM passages WHERE id = ANY(%s)", [[p["id"] for p in passages]]).fetchall()
    positions = {row["id"]: row["positions"] for row in rows}
    for passage in passages:
        passage["positions"] = positions.get(passage["id"], [])


# ---------- Checks ----------


def is_right(passage: dict, row: dict) -> bool:
    """The right file, and the expected page or Excel row is inside the passage."""
    if not answerable(row) or passage["file_name"].lower() != row["expected_file"].lower():
        return False
    if is_word(row):
        return True
    if row["expected_file"].lower().endswith(".xlsx"):
        sheet, number = sheet_and_row(row["expected_page"])
        return any(
            (place["sheet"] or "").strip().lower() == sheet and place["first_row"] <= number <= place["last_row"]
            for place in passage["positions"]
        )
    return any(place["page"] == int(row["expected_page"]) for place in passage["positions"])


def has_right(passages: list[dict], row: dict) -> bool:
    return any(is_right(passage, row) for passage in passages)


def best_of_one_search(found: list[dict], place: str) -> list[dict]:
    """The best 4 of only one search. place is meaning_place or keyword_place."""
    return sorted((p for p in found if p[place]), key=lambda p: p[place])[: config.PASSAGES_TO_MODEL]


def where(passage: dict) -> str:
    """For example: policy.pdf page 3, 4"""
    places = passage["positions"]
    if places and "page" in places[0]:
        return f"{passage['file_name']} page " + ", ".join(str(n) for n in sorted({p["page"] for p in places}))
    if places and "first_row" in places[0]:
        rows = ", ".join(f"{p['sheet']} rows {p['first_row']}-{p['last_row']}" for p in places)
        return f"{passage['file_name']} {rows}"
    return passage["file_name"]


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


# ---------- CSV files ----------


def safe(value) -> str:
    """Excel would read text that begins with = + - @ as a formula. A ' in front stops that."""
    text = str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r")) else text


def new_csv(path: Path):
    """Keeps an older file under another name, because a person may have filled in the last column."""
    try:
        if path.exists():
            saved = datetime.fromtimestamp(path.stat().st_mtime)
            old = path.with_name(f"{path.stem}-old-{saved:%Y%m%d-%H%M%S}.csv")
            path.replace(old)
            print(f"The earlier {path.name} was kept as {old.name}.")
        return path.open("w", encoding="utf-8-sig", newline="")
    except PermissionError:
        sys.exit(f"Close {path.name} in Excel, then start again.")


# ---------- Command: search ----------


def run_search(questions: list[dict], name: str) -> None:
    all_found: dict[str, list[dict]] = {}  # a question with an error is not in here
    for number, row in enumerate(questions, start=1):
        try:
            found = app_search.candidates(row["question"])
            add_positions(found)
            all_found[row["id"]] = found
            result = f"{len(found)} passages found"
        except Exception as error:
            result = f"FAILED: {error}"
        print(f"[{number}/{len(questions)}] {row['id']}: {result}")

    save_candidates(TESTS / f"candidates-{Path(name).stem}.csv", questions, all_found)
    print_word_passages(questions, all_found)
    print_methods(questions, all_found)
    print_cutoffs(questions, all_found)
    failed = len(questions) - len(all_found)
    if failed:
        print(f"\n{failed} questions had an error. They count as failed in every table.")


def save_candidates(path: Path, questions: list[dict], all_found: dict[str, list[dict]]) -> None:
    with new_csv(path) as file:
        writer = csv.writer(file)
        writer.writerow(["id", "type", "question", "place by meaning", "place by keyword", "similarity", "right passage", "source", "text"])
        for row in questions:
            for p in all_found.get(row["id"], []):
                right = yes_no(is_right(p, row)) if answerable(row) else "n/a"
                values = [row["id"], row["type"], row["question"], p["meaning_place"] or "", p["keyword_place"] or ""]
                values += [f"{p['similarity']:.3f}", right, where(p), p["content"]]
                writer.writerow([safe(value) for value in values])
    print(f"\nAll found passages are in tests/{path.name}")


def print_word_passages(questions: list[dict], all_found: dict[str, list[dict]]) -> None:
    for row in questions:
        if not is_word(row):
            continue
        print(f"\n--- CHECK BY A PERSON: {row['id']}: {row['question']}")
        print(f"Expected answer: {row['expected_answer']}")
        passages = [p for p in app_search.best(all_found.get(row["id"], []), NO_CUTOFF) if is_right(p, row)]
        if not passages:
            print("No passage from the right Word file is in the best 4.")
        for passage in passages:
            print(f"[{passage['file_name']} > {passage['heading'] or '(no heading)'}]\n{passage['content']}")


def print_methods(questions: list[dict], all_found: dict[str, list[dict]]) -> None:
    methods = {
        "Hybrid, no cutoff": lambda found: app_search.best(found, NO_CUTOFF),
        "Meaning only, no cutoff": lambda found: best_of_one_search(found, "meaning_place"),
        "Keyword only, no cutoff": lambda found: best_of_one_search(found, "keyword_place"),
        f"Hybrid, cutoff {config.RELEVANCE_CUTOFF:g}": lambda found: app_search.best(found),
    }
    groups = [
        [row for row in questions if row["type"] == "ordinary"],
        [row for row in questions if row["type"] == "exact"],
        [row for row in questions if answerable(row)],
    ]
    print(f"\nRight passage in the best {config.PASSAGES_TO_MODEL}")
    print(f"{'Method':<26}{'ordinary':>12}{'exact':>12}{'all':>12}")
    for method, choose in methods.items():
        cells = []
        for rows in groups:
            right = sum(has_right(choose(all_found.get(row["id"], [])), row) for row in rows)
            cells.append(f"{right} of {len(rows)}")
        print(f"{method:<26}" + "".join(f"{cell:>12}" for cell in cells))
    print_word_note(questions)


def print_cutoffs(questions: list[dict], all_found: dict[str, list[dict]]) -> None:
    good = [row for row in questions if answerable(row)]
    bad = [row for row in questions if not answerable(row)]
    print("\nCutoff table (hybrid search). Higher is better in both columns.")
    print(f"{'Cutoff':<10}{'Right passage kept':>20}{'Unanswerable: nothing left':>30}")
    for cutoff in CUTOFFS:
        kept = sum(has_right(app_search.best(all_found.get(row["id"], []), cutoff), row) for row in good)
        empty = sum(row["id"] in all_found and not app_search.best(all_found[row["id"]], cutoff) for row in bad)
        print(f"{cutoff:<10.2f}{f'{kept} of {len(good)}':>20}{f'{empty} of {len(bad)}':>30}")
    print(f"The setting now is {config.RELEVANCE_CUTOFF:g} (RELEVANCE_CUTOFF in .env).")


def print_word_note(questions: list[dict]) -> None:
    count = sum(is_word(row) for row in questions)
    if count:
        print(f"Note: {count} questions use a Word file. Only the file name was checked for them.")


# ---------- Command: answers ----------


def run_answers(questions: list[dict], name: str) -> None:
    print(f"Model: {config.LLM_MODEL}. Cutoff: {config.RELEVANCE_CUTOFF:g}. Warming up (not counted)...")
    try:
        warm_up()
    except Exception as error:
        sys.exit(f"The test cannot start. Check that the app is running and the model name is right.\n{error}")

    path = TESTS / f"results-{Path(name).stem}-{re.sub(r'[^A-Za-z0-9._-]', '-', config.LLM_MODEL)}.csv"
    results = []
    with new_csv(path) as file:
        writer = csv.writer(file)
        writer.writerow(
            ["id", "type", "question", "expected answer", "answer", "found right passage", "cited files/pages",
             "cited right source", "said not found", "seconds", "right answer? (person fills in)"]
        )  # fmt: skip
        for number, row in enumerate(questions, start=1):
            result = ask(row)
            results.append(result)
            values = [row["id"], row["type"], row["question"], row["expected_answer"], result["answer"]]
            values += [result["found"], result["sources"], result["cited"], result["not_found"], result["seconds"], ""]
            writer.writerow([safe(value) for value in values])
            file.flush()  # keeps the finished rows if the test is stopped
            start = " ".join(result["answer"].split())[:80]
            print(f"[{number}/{len(questions)}] {row['id']}: {result['seconds']} s, right passage: {result['found']}. {start}")
    print_summary(questions, results)
    print(f"\nResults: tests/{path.name}\nNext: a person opens it and fills in the last column with yes or no.")


def warm_up() -> None:
    """Loads both models. The passage is given here, because the model is not called without one."""
    app_search.candidates("Is the test ready?")
    llm.answer("Is the test ready?", [{"file_name": "warm-up", "heading": None, "content": "The test is ready."}])


def ask(row: dict) -> dict:
    started = time.monotonic()
    try:
        passages = app_search.search(row["question"])
        text, cited = llm.answer(row["question"], passages)
        seconds = round(time.monotonic() - started, 1)
        add_positions(passages)
        sources = [passages[number - 1] for number in sorted(cited)]
        # Does not apply to a question without an answer in the documents.
        found, right_source = "n/a", "n/a"
        if answerable(row):
            found, right_source = yes_no(has_right(passages, row)), yes_no(has_right(sources, row))
        return {
            "answer": text,
            "found": found,
            "sources": "; ".join(where(p) for p in sources),
            "cited": right_source,
            "not_found": yes_no(text == prompt.NOT_FOUND),
            "seconds": seconds,
            "failed": False,
        }
    except Exception as error:
        nothing = "no" if answerable(row) else "n/a"
        return {
            "answer": f"FAILED: {error}",
            "found": nothing,
            "sources": "",
            "cited": nothing,
            "not_found": "no",
            "seconds": round(time.monotonic() - started, 1),
            "failed": True,
        }


def print_summary(questions: list[dict], results: list[dict]) -> None:
    good = [r for row, r in zip(questions, results) if answerable(row)]
    bad = [r for row, r in zip(questions, results) if not answerable(row)]
    print("\nSummary")
    print_target("Right passage in the best 4", sum(r["found"] == "yes" for r in good), len(good))
    print_target("Unanswerable: said Not found", sum(r["not_found"] == "yes" for r in bad), len(bad))
    print_target("Right source cited", sum(r["cited"] == "yes" for r in good), len(good))
    in_time = sum(not r["failed"] and r["seconds"] <= MAX_SECONDS for r in results)
    print_target(f"Answered in {MAX_SECONDS} s or less", in_time, len(results))
    print(f"{'Right answer':<32}a person checks this; target: at least {at_least(len(good), 85)} of {len(good)}")

    times = [r["seconds"] for r in results if not r["failed"]]
    if times:
        print(f"\nTypical time {statistics.median(times):.1f} s, longest {max(times):.1f} s.")
    print(f"Said Not found, but the answer is in the documents: {sum(r['not_found'] == 'yes' for r in good)}")
    print(f"Questions with an error: {sum(r['failed'] for r in results)}")
    print_word_note(questions)


def at_least(total: int, percent: int) -> int:
    """90% of 40 is 36. Rounds up."""
    return -(-total * percent // 100)


def print_target(label: str, count: int, total: int) -> None:
    """The targets are 36 of 40 and 9 of 10, so 90%. This also works with fewer questions."""
    if not total:
        print(f"{label:<32}no questions of this kind")
        return
    target = at_least(total, 90)
    print(f"{label:<32}{count} of {total}; target: at least {target}. {'REACHED' if count >= target else 'NOT REACHED'}")


# ---------- Start ----------


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # shows the progress at once
    parser = argparse.ArgumentParser(description="Tests the search and the answers.")
    commands = parser.add_subparsers(dest="command", required=True)
    search_command = commands.add_parser("search", help="test the search only, without the language model")
    search_command.add_argument("--file", default="tuning_questions.csv", help="a CSV file in the tests folder")
    answers_command = commands.add_parser("answers", help="test the search and the answers")
    answers_command.add_argument("--file", default="test_questions.csv", help="a CSV file in the tests folder")
    answers_command.add_argument("--model", help="use this language model instead of the one in .env")
    options = parser.parse_args()

    questions = read_questions(TESTS / options.file)
    check_files(questions)
    if options.command == "search":
        run_search(questions, options.file)
        return
    if options.model:
        config.LLM_MODEL = options.model
    with answering() as free:  # new files wait until the test ends, because they need the same memory
        if not free:
            sys.exit("Documents are being added. Please try again in a few minutes.")
        run_answers(questions, options.file)


if __name__ == "__main__":
    main()
