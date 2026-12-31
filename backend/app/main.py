"""FastAPI backend: documents, chats, questions and sources. Test page: http://localhost:8000/docs"""

import hashlib
import json
import logging
import queue
import re
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import httpx
import psycopg
from fastapi import FastAPI, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import cleanup, config, llm, prompt, small_talk, sources
from .db import answering, connect
from .search import best, candidates, looks_general

DOCUMENTS = Path("/data/documents")
WEB_PAGE = Path("/web")  # the built web page, from the folder web/dist
FILE_TYPES = {
    ".pdf": "pdf", ".docx": "word", ".xlsx": "excel",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".tif": "image", ".tiff": "image",
}  # fmt: skip
MB = 1024 * 1024
log = logging.getLogger("uvicorn.error")

one_answer_at_a_time = threading.Lock()


def keep_models_ready() -> None:
    """Loads the models at the start, and again after a file was added or Ollama was restarted."""
    while True:
        try:
            if not llm.is_ready() and not _next_document() and one_answer_at_a_time.acquire(blocking=False):
                try:
                    with answering() as free:
                        if free:
                            llm.warm_up()
                            log.info("The models are ready")
                finally:
                    one_answer_at_a_time.release()
        except Exception as error:
            log.warning("The models are not ready yet: %s", error)
        time.sleep(5)


def prepare_documents() -> None:
    """The background work: prepares the uploaded files one by one. The list of files is in the database,
    so the work continues after a restart."""
    started = False
    tries: dict[int, int] = {}
    while True:
        try:
            if not started:
                with connect() as db:  # the app stopped while it was preparing these
                    db.execute("UPDATE documents SET status = 'waiting' WHERE status = 'preparing'")
                _add_missing_hashes()
                started = True
            if document := _next_document():
                _prepare(document, tries)
                continue
        except Exception:
            log.exception("The background work had a problem")
        time.sleep(2)


def _next_document() -> dict | None:
    with connect() as db:
        return db.execute(
            """SELECT id, file_path FROM documents WHERE status IN ('waiting', 'preparing') AND deleted_at IS NULL
               ORDER BY uploaded_at LIMIT 1"""
        ).fetchone()


def _prepare(document: dict, tries: dict[int, int]) -> None:
    """save.py in the ingest container does the work, and changes the status to "ready"."""
    number = document["id"]
    _set_status(number, "preparing")
    try:
        # No time limit here: the document reader has its own limit for each file.
        result = httpx.post(
            config.INGEST_URL, json={"file_name": Path(document["file_path"]).name}, timeout=httpx.Timeout(None, connect=10)
        ).json()
    except (httpx.HTTPError, ValueError) as error:
        log.warning("The document reader does not answer: %s", error)
        tries[number] = tries.get(number, 0) + 1
        if tries[number] < 3:
            _set_status(number, "waiting")
            time.sleep(10)
            return
        result = {"ok": False, "message": "The document reader is not running. Start it with: docker compose up -d"}
    tries.pop(number, None)
    if not result["ok"]:
        _set_status(number, "failed", result["message"])


def _add_missing_hashes() -> None:
    """For files that were added before the content was compared."""
    with connect() as db:
        for row in db.execute("SELECT id, file_path FROM documents WHERE content_hash IS NULL").fetchall():
            if Path(row["file_path"]).is_file():
                with open(row["file_path"], "rb") as file:
                    code = hashlib.file_digest(file, "sha256").hexdigest()
                db.execute("UPDATE documents SET content_hash = %s WHERE id = %s", [code, row["id"]])


def _set_status(document_id: int, status: str, message: str | None = None) -> None:
    with connect() as db:
        db.execute("UPDATE documents SET status = %s, status_message = %s WHERE id = %s", [status, message, document_id])


@asynccontextmanager
async def lifespan(_: FastAPI):
    for unfinished in DOCUMENTS.glob(".upload-*"):  # the app stopped during an upload
        unfinished.unlink(missing_ok=True)
    threading.Thread(target=keep_models_ready, daemon=True).start()
    threading.Thread(target=prepare_documents, daemon=True).start()
    yield


# The groups on the test page (/docs), in this order. Each address below names its group in "tags".
API_GROUPS = [
    {"name": "Documents", "description": "Add, list, download, delete and restore files"},
    {"name": "Chats", "description": "Create, open, delete and restore chats"},
    {"name": "Questions", "description": "Ask a question in a chat"},
    {"name": "Sources", "description": "Open the passage that an answer came from"},
    {"name": "Settings", "description": "Days to keep deleted documents and chats"},
    {"name": "System", "description": "Check that the app is running"},
]
app = FastAPI(title="RAG assistant", lifespan=lifespan, openapi_tags=API_GROUPS)

# There is no login, so requests sent by other web sites through the browser are refused.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def refuse_other_sites(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and urlparse(origin).hostname not in ("localhost", "127.0.0.1"):
        return JSONResponse({"detail": "Requests from other web sites are not allowed."}, 403)
    response = await call_next(request)
    if not request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "no-cache"  # always the newest page and data
    if request.url.path not in ("/docs", "/redoc"):  # the test page loads its look from the internet
        # The page can load only its own files, and no other web site can show it in a frame.
        response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/health", tags=["System"])
def health() -> dict:
    with connect() as db:
        db.execute("SELECT 1")
    return {"ok": True}


# ---------- Documents ----------


@app.get("/documents", tags=["Documents"])
def list_documents() -> dict:
    _empty_old_trash()
    with connect() as db:
        documents = db.execute(
            """SELECT d.id, d.file_name, d.file_type, d.file_size_bytes, d.page_count, d.uploaded_at, d.deleted_at, d.status, d.status_message, d.replaces_id,
                      d.deleted_at + make_interval(days => s.document_trash_days) AS delete_forever_at,
                      (SELECT count(*) FROM passages p WHERE p.document_id = d.id) AS passages
               FROM documents d, user_settings s ORDER BY d.uploaded_at DESC, d.id DESC"""
        ).fetchall()
    for document in documents:
        document["percent"] = _percent_ready() if document["status"] == "preparing" else None
    used = sum(d["file_size_bytes"] for d in documents)  # files in the trash still use space
    percent = round(100 * used / (config.MAX_STORAGE_MB * MB), 1)
    return {
        "documents": [d for d in documents if not d["deleted_at"]],
        "trash": sorted((d for d in documents if d["deleted_at"]), key=lambda d: d["deleted_at"], reverse=True),
        "used_mb": round(used / MB, 1),
        "limit_mb": config.MAX_STORAGE_MB,
        "warning": percent >= config.STORAGE_WARNING_PERCENT,
        "percent": percent,
    }


def _percent_ready() -> int:
    """How much of the work is done. Reading takes about two thirds of the time, and vectors most of the rest."""
    try:
        now = httpx.get(config.INGEST_URL, timeout=2).json()
    except (httpx.HTTPError, ValueError):
        return 0
    part = now["done"] / now["total"] if now.get("total") else 0
    first, last = {"read": (5, 65), "split": (65, 65), "vectors": (67, 98), "save": (98, 98)}.get(now.get("step"), (0, 0))
    return round(first + (last - first) * part)


@app.post("/documents", tags=["Documents"])
def add_document(file: UploadFile, same_name: Literal["ask", "replace", "keep_both"] = Form("ask")):
    """Only saves the file. prepare_documents() does the rest in the background.

    When another document has this name but different content, the answer is error 409 with "same_name": true.
    Send the file again with same_name = "replace" or "keep_both".
    """
    name = Path((file.filename or "").replace("\\", "/")).name.strip()
    if not name or name.startswith(".") or re.search(r'[<>:"|?*\x00-\x1f]', name) or len(name.encode()) > 200:
        raise HTTPException(400, "The file name is too long or has a sign that is not allowed. Please change it.")
    if Path(name).suffix.lower() not in FILE_TYPES:
        raise HTTPException(400, "This file type is not supported. Use PDF, .docx, .xlsx, PNG, JPG or TIFF.")
    if (file.size or 0) > config.MAX_FILE_MB * MB:
        raise HTTPException(400, f"The file is over the limit of {config.MAX_FILE_MB} MB.")

    upload = DOCUMENTS / f".upload-{uuid.uuid4().hex}"
    path = None
    saved = False
    try:
        code = hashlib.sha256()
        with upload.open("xb") as target:
            while part := file.file.read(MB):
                target.write(part)
                code.update(part)
        with connect() as db:
            db.execute("LOCK TABLE documents IN SHARE ROW EXCLUSIVE MODE")  # one upload at a time
            _refuse_same_content(db, code.hexdigest())
            old = _with_this_name(db, name)
            if old and same_name == "ask":
                return JSONResponse(
                    {
                        "detail": f"Another document has the name {name}, but its content is different.",
                        "same_name": True,
                        "file_name": name,
                        "new_name": _free_name(db, name),
                    },
                    409,
                )
            if old and same_name == "keep_both":
                name, old = _free_name(db, name), None
            size = upload.stat().st_size
            used = db.execute("SELECT coalesce(sum(file_size_bytes), 0) AS n FROM documents").fetchone()["n"]
            if used + size > config.MAX_STORAGE_MB * MB:
                raise HTTPException(
                    400, f"The storage limit of {config.MAX_STORAGE_MB} MB is reached. Delete a document forever in the trash first."
                )
            # Two versions have the same name in the list, but never the same name in the folder.
            path = DOCUMENTS / name
            if path.exists():
                path = DOCUMENTS / f"{path.stem}.{code.hexdigest()[:8]}{path.suffix}"
            document_id = db.execute(
                """INSERT INTO documents (file_name, file_path, file_type, file_size_bytes, status, content_hash, replaces_id)
                   VALUES (%s, %s, %s, %s, 'waiting', %s, %s) RETURNING id""",
                [name, str(path), FILE_TYPES[path.suffix.lower()], size, code.hexdigest(), old and old["id"]],
            ).fetchone()["id"]
            upload.rename(path)
        saved = True
    finally:
        upload.unlink(missing_ok=True)
        if path and not saved:
            path.unlink(missing_ok=True)
    return {"ok": True, "document_id": document_id, "file_name": name}


def _refuse_same_content(db, code: str) -> None:
    same = db.execute(
        "SELECT file_name, deleted_at FROM documents WHERE content_hash = %s ORDER BY deleted_at NULLS FIRST LIMIT 1", [code]
    ).fetchone()
    if same and same["deleted_at"]:
        raise HTTPException(409, f"This is the same file as {same['file_name']}, which is in the trash. Restore it there.")
    if same:
        raise HTTPException(409, f"This is the same file as {same['file_name']}, which is already added.")


def _with_this_name(db, name: str) -> dict | None:
    rows = db.execute(
        "SELECT id, status, replaces_id FROM documents WHERE lower(file_name) = lower(%s) AND deleted_at IS NULL", [name]
    ).fetchall()
    if any(row["replaces_id"] for row in rows):
        raise HTTPException(409, "A new version of this file is in the list, but it is not ready. Wait for it, or delete it first.")
    return rows[0] if rows else None


def _free_name(db, name: str) -> str:
    """policy.pdf becomes policy (2).pdf, or the next free number."""
    used = {row["name"] for row in db.execute("SELECT lower(file_name) AS name FROM documents")}
    file = Path(name)
    number = 2
    while (new := f"{file.stem} ({number}){file.suffix}").lower() in used or (DOCUMENTS / new).exists():
        number += 1
    return new


@app.post("/documents/{document_id}/retry", tags=["Documents"])
def retry_document(document_id: int) -> dict:
    with connect() as db:
        done = db.execute(
            "UPDATE documents SET status = 'waiting', status_message = NULL WHERE id = %s AND status = 'failed' AND deleted_at IS NULL",
            [document_id],
        ).rowcount
    if not done:
        raise HTTPException(404, "This document does not need to be prepared again.")
    return {"ok": True}


@app.delete("/documents/{document_id}", tags=["Documents"])
def delete_document(document_id: int, forever: bool = False) -> dict:
    """Moves a document to the trash. With forever=true, deletes a document that is already in the trash."""
    if forever:
        done = _delete_forever("id = %s", [document_id])
    else:
        with connect() as db:
            done = db.execute("UPDATE documents SET deleted_at = now() WHERE id = %s AND deleted_at IS NULL", [document_id]).rowcount
    if not done:
        raise HTTPException(404, "This document was not found there.")
    return {"ok": True}


@app.post("/documents/{document_id}/restore", tags=["Documents"])
def restore_document(document_id: int) -> dict:
    with connect() as db:
        db.execute("LOCK TABLE documents IN SHARE ROW EXCLUSIVE MODE")
        # Never two versions at the same time, except while the new one is being prepared.
        if db.execute(
            """SELECT 1 FROM documents this JOIN documents other ON lower(other.file_name) = lower(this.file_name)
               WHERE this.id = %s AND other.id <> this.id AND other.deleted_at IS NULL
                 AND this.replaces_id IS DISTINCT FROM other.id AND other.replaces_id IS DISTINCT FROM this.id""",
            [document_id],
        ).fetchone():
            raise HTTPException(409, "Another version of this document is in use. Move that one to the trash first, then restore this one.")
        if not db.execute("UPDATE documents SET deleted_at = NULL WHERE id = %s AND deleted_at IS NOT NULL", [document_id]).rowcount:
            raise HTTPException(404, "This document is not in the trash.")
    return {"ok": True}


def _delete_forever(condition: str, values: list) -> int:
    """Deletes documents that are in the trash, with their passages and original files."""
    with connect() as db:
        rows = db.execute(f"DELETE FROM documents WHERE deleted_at IS NOT NULL AND {condition} RETURNING file_path", values).fetchall()
    for row in rows:  # only after the database change is saved
        Path(row["file_path"]).unlink(missing_ok=True)
    return len(rows)


def _empty_old_trash() -> None:
    _delete_forever("deleted_at < now() - make_interval(days => (SELECT document_trash_days FROM user_settings))", [])


@app.get("/documents/{document_id}/file", tags=["Documents"])
def download_document(document_id: int) -> FileResponse:
    with connect() as db:
        row = db.execute("SELECT file_name, file_path FROM documents WHERE id = %s", [document_id]).fetchone()
    if not row or not Path(row["file_path"]).is_file():
        raise HTTPException(404, "The original file is not available.")
    return FileResponse(row["file_path"], filename=row["file_name"])


# ---------- Chats ----------


@app.get("/chats", tags=["Chats"])
def list_chats(trash: bool = False) -> list[dict]:
    with connect() as db:
        # Chats that were in the trash too long are deleted forever here, each time the page is opened.
        db.execute(
            """DELETE FROM chats USING user_settings s
               WHERE deleted_at < now() - make_interval(days => s.chat_trash_days)"""
        )
        return db.execute(
            """SELECT c.id, c.title, c.created_at, c.deleted_at,
                      c.deleted_at + make_interval(days => s.chat_trash_days) AS delete_forever_at
               FROM chats c, user_settings s
               WHERE (c.deleted_at IS NOT NULL) = %s
               ORDER BY coalesce(c.deleted_at, c.created_at) DESC""",
            [trash],
        ).fetchall()


def _check_chat_limit(db) -> None:
    db.execute("LOCK TABLE chats IN SHARE ROW EXCLUSIVE MODE")
    saved = db.execute("SELECT count(*) AS n FROM chats WHERE deleted_at IS NULL").fetchone()["n"]
    if saved >= config.MAX_SAVED_CHATS:
        raise HTTPException(409, f"You have {saved} saved chats, which is the limit. Delete one first.")


@app.post("/chats", tags=["Chats"])
def new_chat() -> dict:
    with connect() as db:
        _check_chat_limit(db)
        return db.execute("INSERT INTO chats DEFAULT VALUES RETURNING id, title").fetchone()


@app.get("/chats/{chat_id}", tags=["Chats"])
def open_chat(chat_id: int) -> dict:
    with connect() as db:
        chat = db.execute("SELECT id, title, deleted_at FROM chats WHERE id = %s", [chat_id]).fetchone()
        if not chat:
            raise HTTPException(404, "This chat does not exist.")
        chat["questions"] = db.execute(
            "SELECT id, question, answer, answer_type, seconds, asked_at FROM questions WHERE chat_id = %s ORDER BY id", [chat_id]
        ).fetchall()
        rows = db.execute(
            """SELECT s.question_id, s.source_no, p.id AS passage_id, s.file_name, s.cited, p.page, p.sheet, p.heading
               FROM question_sources s JOIN questions q ON q.id = s.question_id
               LEFT JOIN (SELECT p.* FROM passages p JOIN documents d ON d.id = p.document_id WHERE d.deleted_at IS NULL) p
                 ON p.id = s.passage_id
               WHERE q.chat_id = %s ORDER BY s.question_id, s.source_no""",
            [chat_id],
        ).fetchall()
    for question in chat["questions"]:
        question["sources"] = [r for r in rows if r["question_id"] == question["id"]]
    chat["questions_left"] = max(0, config.MAX_QUESTIONS_PER_CHAT - len(chat["questions"]))
    return chat


@app.delete("/chats/{chat_id}", tags=["Chats"])
def delete_chat(chat_id: int, forever: bool = False) -> dict:
    """Moves a chat to the trash. With forever=true, deletes a chat that is already in the trash."""
    with connect() as db:
        if forever:
            done = db.execute("DELETE FROM chats WHERE id = %s AND deleted_at IS NOT NULL", [chat_id]).rowcount
        else:
            done = db.execute("UPDATE chats SET deleted_at = now() WHERE id = %s AND deleted_at IS NULL", [chat_id]).rowcount
    if not done:
        raise HTTPException(404, "This chat was not found there.")
    return {"ok": True}


@app.post("/chats/{chat_id}/restore", tags=["Chats"])
def restore_chat(chat_id: int) -> dict:
    with connect() as db:
        _check_chat_limit(db)
        if not db.execute("UPDATE chats SET deleted_at = NULL WHERE id = %s AND deleted_at IS NOT NULL", [chat_id]).rowcount:
            raise HTTPException(404, "This chat is not in the trash.")
    return {"ok": True}


class Settings(BaseModel):
    """Days in the trash. A value that is not sent does not change."""

    document_trash_days: int | None = Field(None, ge=1, le=365)
    chat_trash_days: int | None = Field(None, ge=1, le=365)


@app.get("/settings", tags=["Settings"])
def get_settings() -> dict:
    with connect() as db:
        return db.execute("SELECT document_trash_days, chat_trash_days FROM user_settings").fetchone()


@app.put("/settings", tags=["Settings"])
def change_settings(settings: Settings) -> dict:
    with connect() as db:
        db.execute(
            """UPDATE user_settings SET document_trash_days = coalesce(%s, document_trash_days),
                                        chat_trash_days = coalesce(%s, chat_trash_days)""",
            [settings.document_trash_days, settings.chat_trash_days],
        )
    return {"ok": True}


# ---------- Questions and sources ----------


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


@app.post("/chats/{chat_id}/questions", tags=["Questions"])
def ask(chat_id: int, body: Question) -> StreamingResponse:
    """Sends one JSON object per line: {"text": ...} many times, {"answer_type": ...}, and {"done": true} at the end.

    The answer is written in its own thread, so it is saved even when the user closes the page.
    """
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Please write a question.")
    events: queue.Queue = queue.Queue()
    threading.Thread(target=_answer, args=[chat_id, question, events], daemon=True).start()

    first = events.get()
    if "error" in first:  # nothing was sent yet, so a normal error is still possible
        raise HTTPException(first["status"], first["error"])

    def lines() -> Iterator[str]:
        event = first
        while True:
            yield json.dumps(event) + "\n"
            if "done" in event or "error" in event:
                return
            event = events.get()

    return StreamingResponse(lines(), media_type="application/x-ndjson")


def _answer(chat_id: int, question: str, events: queue.Queue) -> None:
    try:
        with one_answer_at_a_time:
            _check_chat(chat_id)
            if fixed_reply := small_talk.reply(question, _file_names):
                events.put({"answer_type": "small_talk"})
                events.put({"text": fixed_reply})
                _save_answer(chat_id, question, fixed_reply, "small_talk", 0, [])
            else:
                with answering() as free:
                    if not free:
                        raise HTTPException(409, "A document is being prepared. Please ask again in a few minutes.")
                    _search_and_answer(chat_id, question, events)
        events.put({"done": True})
    except HTTPException as error:
        events.put({"error": error.detail, "status": error.status_code})
    except Exception:
        log.exception("The question could not be answered")
        events.put({"error": "The answer could not be created. Please try again in one minute.", "status": 503})


def _file_names() -> list[str]:
    with connect() as db:
        rows = db.execute("SELECT file_name FROM documents WHERE deleted_at IS NULL AND status = 'ready' ORDER BY file_name").fetchall()
    return [row["file_name"] for row in rows]


def _search_and_answer(chat_id: int, question: str, events: queue.Queue) -> None:
    started = time.monotonic()
    found = candidates(question, llm.to_english(question))
    # Only the text for the model changes. The saved passages and the source page stay as in the document.
    passages = prompt.fit(question, [cleanup.for_model(p) for p in best(found)])
    # First the documents, then the general knowledge of the model. The other way round when no passage is close.
    for answer_type, pieces in llm.steps(question, passages, looks_general(question, found)):
        text = ""
        for piece in pieces:
            # No time limit: an answer is never cut because the model was busy. Its length has a limit in llm.py.
            if not text:
                events.put({"answer_type": answer_type})
            text += piece
            events.put({"text": piece})
        if text:
            # The model sometimes adds the words "Not found" after a real answer.
            text = re.sub(rf"\s*{prompt.NOT_FOUND}\W*$", "", text) or text
            if answer_type == "documents" and (more := _more_details(question, text.strip(), passages)):
                events.put({"text": f" {more}"})
                text = f"{text.strip()} {more}"
            break
    else:
        answer_type, text = "documents", prompt.NOT_FOUND
        events.put({"answer_type": answer_type})
        events.put({"text": text})
    _save_answer(chat_id, question, text.strip(), answer_type, round(time.monotonic() - started, 1), passages)


def _more_details(question: str, answer: str, passages: list[dict]) -> str:
    try:
        return llm.more_details(question, answer, passages)
    except Exception as error:  # the answer is already complete without them
        log.warning("The extra details could not be written: %s", error)
        return ""


def _check_chat(chat_id: int) -> None:
    with connect() as db:
        chat = db.execute(
            """SELECT count(q.id) AS asked FROM chats c LEFT JOIN questions q ON q.chat_id = c.id
               WHERE c.id = %s AND c.deleted_at IS NULL GROUP BY c.id""",
            [chat_id],
        ).fetchone()
    if not chat:
        raise HTTPException(404, "This chat does not exist or is in the trash.")
    if chat["asked"] >= config.MAX_QUESTIONS_PER_CHAT:
        raise HTTPException(409, f"This chat has {chat['asked']} questions, which is the limit. Start a new chat.")


def _save_answer(chat_id: int, question: str, text: str, answer_type: str, seconds: float, passages: list[dict]) -> None:
    cited = llm.cited_numbers(text, len(passages)) if answer_type == "documents" else set()
    title = question if len(question) <= 60 else question[:57] + "..."
    with connect() as db:
        # The first question becomes the title of the chat.
        db.execute(
            "UPDATE chats SET title = %s WHERE id = %s AND NOT EXISTS (SELECT 1 FROM questions WHERE chat_id = %s)",
            [title, chat_id, chat_id],
        )
        try:
            row = db.execute(
                """INSERT INTO questions (chat_id, question, answer, answer_type, seconds)
                   VALUES (%s, %s, %s, %s, %s) RETURNING id""",
                [chat_id, question, text, answer_type, seconds],
            ).fetchone()
        except psycopg.errors.ForeignKeyViolation:
            raise HTTPException(404, "This chat was deleted while the answer was being written.") from None
        for number, passage in enumerate(passages, start=1):
            db.execute(
                """INSERT INTO question_sources (question_id, source_no, passage_id, file_name, cited)
                   VALUES (%s, %s, (SELECT id FROM passages WHERE id = %s), %s, %s)""",  # empty if deleted meanwhile
                [row["id"], number, passage["id"], passage["file_name"], number in cited],
            )


def _passage(passage_id: int) -> dict:
    with connect() as db:
        row = db.execute(
            """SELECT p.id, p.heading, p.content, p.page, p.sheet, p.positions, d.id AS document_id,
                      d.file_name, d.file_path, d.file_type, d.page_count, d.extracted_text
               FROM passages p JOIN documents d ON d.id = p.document_id
               WHERE p.id = %s AND d.deleted_at IS NULL""",
            [passage_id],
        ).fetchone()
    if not row:
        raise HTTPException(404, "This source is no longer available, because its document is in the trash or was deleted.")
    return row


@app.get("/passages/{passage_id}", tags=["Sources"])
def open_source(passage_id: int) -> dict:
    row = _passage(passage_id)
    keys = ("id", "document_id", "file_name", "file_type", "page_count", "heading", "content", "page", "sheet")
    result = {key: row[key] for key in keys}
    if row["file_type"] in ("pdf", "image"):
        result["pages"] = sorted({place["page"] for place in row["positions"]})
        # Where the mark starts on the first page, from 0 (top) to 1 (bottom).
        result["mark_top"] = min(p["box"][1] for p in row["positions"] if p["page"] == result["pages"][0])
    else:
        place = row["positions"][0]
        result["text"] = sources.text_around(row["extracted_text"], place["start"], place["end"])
        result["rows"] = [place["first_row"], place["last_row"]] if "first_row" in place else None
    return result


@app.get("/passages/{passage_id}/page/{page}", tags=["Sources"])
def open_source_page(passage_id: int, page: int) -> Response:
    row = _passage(passage_id)
    if row["file_type"] not in ("pdf", "image") or not 1 <= page <= row["page_count"]:
        raise HTTPException(404, "This page does not exist.")
    if not Path(row["file_path"]).is_file():
        raise HTTPException(404, "The original file is not available.")
    return Response(sources.page_picture(row, page, row["positions"]), media_type="image/png")


# ---------- Web page ----------

if WEB_PAGE.is_dir():  # last, so it cannot hide the addresses above
    app.mount("/", StaticFiles(directory=WEB_PAGE, html=True))
