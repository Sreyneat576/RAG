"""Runs the whole job for a file: read, split, create vectors with BGE-M3, save to PostgreSQL.

Add every new file in data/documents:
    docker compose exec ingest python save.py
"""

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import ollama
import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb

DOCUMENTS = Path("/data/documents")
LLM_MODEL = os.environ.get("LLM_MODEL") or "qwen3.5:4b"
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL") or "bge-m3-cpu"
MAX_STORAGE_MB = int(os.environ.get("MAX_STORAGE_MB") or 2048)
GPU_FROM_PASSAGES = 16  # moving the model to the graphics card takes about 5 seconds
ADDING_FILES_LOCK = 1  # the backend checks the same number: questions pause while files are added


def report(step: str, done: int = 0, total: int = 0) -> None:
    """Tells worker.py what is happening now, so the web page can show it."""
    if "--progress" in sys.argv:
        print(json.dumps({"step": step, "done": done, "total": total}), flush=True)


def connect() -> psycopg.Connection:
    connection = psycopg.connect(
        host=os.environ.get("DB_HOST", "db"),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        autocommit=True,
    )
    register_vector(connection)
    return connection


def document_title(file_name: str) -> str:
    """policy_2025.pdf becomes "policy 2025"."""
    return " ".join(re.sub(r"[._-]+", " ", Path(file_name).stem).split()) or file_name


def text_for_search(title: str, heading: str | None, content: str) -> str:
    """With the title, because a passage such as "Article 4" does not say which document it is from."""
    return "\n".join(part for part in (title, heading, content) if part)


def free_memory() -> None:
    """Removes the language model from memory, because it and Docling together are too big for this PC.

    The backend loads it again when the files are added.
    """
    if any(model.model == LLM_MODEL for model in ollama.ps().models):
        ollama.generate(model=LLM_MODEL, keep_alive=0)


def create_vectors(texts: list[str]) -> list[Vector]:
    """Uses the graphics card for longer files. It is free now, and about 9 times faster than the processor.

    The backend moves the embedding model back to the processor before the next question.
    """
    if len(texts) >= GPU_FROM_PASSAGES:
        try:
            return _embed(texts, {"num_gpu": 99})
        except ollama.ResponseError as error:
            print(f"The graphics card cannot be used now ({error}), so the processor is used.", file=sys.stderr)
    return _embed(texts, None)


def _embed(texts: list[str], options: dict | None) -> list[Vector]:
    vectors = []
    for start in range(0, len(texts), 8):
        report("vectors", start, len(texts))
        batch = texts[start : start + 8]
        vectors += ollama.embed(model=EMBEDDING_MODEL, input=batch, options=options, keep_alive=-1).embeddings
    return [Vector(v) for v in vectors]


def save(connection: psycopg.Connection, path: Path) -> dict:
    report("start")
    # Docling is loaded here, not at the top, so that the simple checks stay fast.
    from chunk import split

    from read_file import FileRejected, read_file

    started = time.monotonic()
    # A file from the web page is already in the table, with the status "preparing".
    row = connection.execute("SELECT id, status, file_name FROM documents WHERE file_path = %s", [str(path)]).fetchone()
    if row and row[1] == "ready":
        return {"ok": True, "document_id": row[0]}
    if not row:
        used = connection.execute("SELECT coalesce(sum(file_size_bytes), 0) FROM documents").fetchone()[0]
        if used + path.stat().st_size > MAX_STORAGE_MB * 1024 * 1024:
            raise FileRejected(f"The storage limit of {MAX_STORAGE_MB} MB is reached. Delete a document forever in the trash first.")

    report("read")
    file = read_file(path, lambda done, total: report("read", done, total))
    report("split")
    passages, full_text = split(file)
    if not passages:
        raise FileRejected("No text was found in this file.")
    title = document_title(row[2] if row else path.name)  # the name in the list: the file itself can have a longer name
    vectors = create_vectors([text_for_search(title, p.heading, p.content) for p in passages])

    report("save")
    # One transaction: a file is saved completely or not at all.
    with connection.transaction():
        if not row:
            row = connection.execute(
                """INSERT INTO documents (file_name, file_path, file_type, file_size_bytes, content_hash)
                   VALUES (%s, %s, %s, %s, %s) RETURNING id""",
                [path.name, str(path), file.file_type, file.size_bytes, hashlib.sha256(path.read_bytes()).hexdigest()],
            ).fetchone()
        document_id = row[0]
        saved = connection.execute(
            """UPDATE documents SET page_count = %s, extracted_text = %s, status = 'ready', status_message = %s
               WHERE id = %s""",
            [file.page_count, _clean(full_text), " ".join(file.warnings) or None, document_id],
        )
        if not saved.rowcount:
            raise FileRejected("The document was deleted while it was being prepared.")
        # A new version: the old document goes to the trash at the same moment, so both are never searched together.
        connection.execute(
            """UPDATE documents old SET deleted_at = now() FROM documents new
               WHERE new.id = %s AND old.id = new.replaces_id AND new.deleted_at IS NULL AND old.deleted_at IS NULL""",
            [document_id],
        )
        connection.execute("UPDATE documents SET replaces_id = NULL WHERE id = %s", [document_id])
        with connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO passages (document_id, chunk_no, title, heading, content, page, sheet, positions, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                [
                    [document_id, p.chunk_no, title, _clean(p.heading), _clean(p.content), p.page, p.sheet, Jsonb(p.positions), v]
                    for p, v in zip(passages, vectors, strict=True)
                ],
            )
    return {
        "ok": True,
        "document_id": document_id,
        "passages": len(passages),
        "warnings": file.warnings,
        "seconds": round(time.monotonic() - started, 1),
    }


def _clean(text: str | None) -> str | None:
    """PostgreSQL cannot store the empty character that some PDFs contain. The length stays the same."""
    return text.replace("\x00", " ") if text else text


def main() -> None:
    from read_file import FILE_TYPES, FileRejected

    paths = [Path(p) for p in sys.argv[1:] if not p.startswith("--")]
    with connect() as connection:
        connection.execute("SELECT pg_advisory_lock(%s)", [ADDING_FILES_LOCK])  # waits for a running answer
        if not paths:
            added = {row[0] for row in connection.execute("SELECT file_path FROM documents")}
            paths = sorted(p for p in DOCUMENTS.iterdir() if p.suffix.lower() in FILE_TYPES and str(p) not in added)
            if not paths:
                print("No new files.")
        if paths:
            free_memory()
        for path in paths:
            try:
                result = save(connection, path)
            except FileRejected as error:
                result = {"ok": False, "message": str(error)}
            print(json.dumps({"file": path.name, **result}), flush=True)


if __name__ == "__main__":
    main()
