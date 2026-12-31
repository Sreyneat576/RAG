"""Streamlit web page: ask questions, open the sources, add documents, and manage chats.

Text from documents, file names and model answers is not trusted. It is shown with st.text,
as_label() or escaped HTML, so it can never load a picture or run code.
"""

import html
import json
import os
import re
from datetime import datetime, timedelta, timezone

import requests
import streamlit as st

BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8000")
FILE_TYPES = ["pdf", "docx", "xlsx", "png", "jpg", "jpeg", "tif", "tiff"]
MAX_FILE_MB = 20
MAX_QUESTION_LETTERS = 1000
NOT_FOUND = "Not found"  # the same text as in backend/app/prompt.py
GENERAL_LABEL = ":material/public: **General knowledge, not from your documents.** It can be wrong, so check it before you use it."
CHAT, DOCUMENTS, TRASH = "Chat", "Documents", "Trash and settings"


# ---------- Backend ----------


class BackendError(Exception):
    """The message is written for the user. `status` is None when the backend gave no answer."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def call(method: str, path: str, timeout: int = 60, **options) -> requests.Response:
    try:
        response = requests.request(method, BACKEND_URL + path, timeout=timeout, **options)
    except requests.Timeout:
        raise BackendError("This is taking too long. The work may still be running. Please check again in a few minutes.") from None
    except requests.RequestException:
        raise BackendError("The system cannot be reached. Wait one minute and try again. If it still fails, check that Docker is running.") from None
    if not response.ok:
        raise BackendError(error_message(response), response.status_code)
    return response


def error_message(response: requests.Response) -> str:
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        detail = None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):  # 422: a list of wrong values
        return "Please check your input. " + " ".join(f"{item['loc'][-1]}: {item['msg']}." for item in detail)
    return f"The system had a problem (error {response.status_code}). Please try again."


# ---------- Safe text ----------


def as_label(text: str) -> str:
    """Buttons and messages read Markdown. This makes them show the text exactly as it is."""
    text = re.sub(r"(?=://|(?<=www)\.|@)", "\u2060", " ".join(text.split()))  # invisible letter: no web links
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)


def show_error(error: BackendError) -> None:
    st.error(as_label(str(error)))


def text_html(text: str) -> str:
    """Document text as safe HTML. Lines that start with | become a table."""
    parts, lines = [], text.split("\n")
    while lines:
        is_table = lines[0].startswith("|")
        block = []
        while lines and lines[0].startswith("|") == is_table:
            block.append(lines.pop(0))
        parts.append(table_html(block) if is_table else paragraph_html(block))
    return "".join(parts)


def paragraph_html(lines: list[str]) -> str:
    return f'<div style="white-space:pre-wrap">{html.escape(chr(10).join(lines))}</div>'


def table_html(lines: list[str]) -> str:
    rows = []
    for number, line in enumerate(lines):
        if number == 1 and re.fullmatch(r"\|[\s:|-]*-[\s:|-]*", line):  # the line under the column names
            continue
        cells = line.strip().removeprefix("|").removesuffix("|").split("|")
        # The document reader writes a | inside a cell as &#124;
        texts = [html.escape(cell.strip().replace("&#124;", "|")) for cell in cells]
        style = "border:1px solid #999;padding:4px 8px"
        rows.append("<tr>" + "".join(f'<td style="{style}">{text}</td>' for text in texts) + "</tr>")
    return f'<div style="overflow-x:auto"><table style="border-collapse:collapse">{"".join(rows)}</table></div>'


def local_date(value: str) -> str:
    """The backend sends UTC time. This shows the date on the user's PC."""
    offset = st.context.timezone_offset or 0  # minutes, negative to the east of London
    return datetime.fromisoformat(value).astimezone(timezone(timedelta(minutes=-offset))).strftime("%d %b %Y")


# ---------- Sidebar ----------


def open_chat(chat_id: int | None) -> None:
    st.session_state.page = CHAT
    st.session_state.chat_id = chat_id


def sidebar() -> None:
    with st.sidebar:
        st.title("Document assistant")
        st.radio("Page", [CHAT, DOCUMENTS, TRASH], key="page", label_visibility="collapsed")
        st.button("New chat", on_click=open_chat, args=[None], type="primary", width="stretch")
        st.subheader("Saved chats")
        chats = call("GET", "/chats").json()
        if not chats:
            st.caption("No saved chats yet.")
        for chat in chats:
            is_open = st.session_state.page == CHAT and chat["id"] == st.session_state.chat_id
            st.button(
                as_label(chat["title"]),
                key=f"chat_{chat['id']}",
                on_click=open_chat,
                args=[chat["id"]],
                icon=":material/arrow_right:" if is_open else None,
                width="stretch",
            )


def finish(message: str) -> None:
    """Loads the page again and shows the message at the top."""
    st.session_state.message = message
    st.rerun()


# ---------- Chat ----------


def chat_page() -> None:
    chat_id = st.session_state.chat_id
    chat = call("GET", f"/chats/{chat_id}").json() if chat_id else None
    if chat and chat["deleted_at"]:
        st.info("This chat is in the trash. Restore it there, or start a new chat.")
        return

    title, delete = st.columns([4, 1], vertical_alignment="center")
    title.header(as_label(chat["title"]) if chat else "New chat")
    if chat and delete.button("Move to trash", key="move_to_trash"):
        call("DELETE", f"/chats/{chat_id}")
        st.session_state.chat_id = None
        finish("The chat is in the trash. You can restore it there.")
    st.caption("Each question is answered separately. The assistant does not remember earlier questions, so write the full question each time.")

    for question in chat["questions"] if chat else []:
        show_question(question)

    left = chat["questions_left"] if chat else None
    if left == 0:
        st.info("This chat is full. Please start a new chat.")
    elif chat:
        st.caption(f"Questions left in this chat: {left}")
    text = st.chat_input("Ask a question about the documents", max_chars=MAX_QUESTION_LETTERS, disabled=left == 0)
    if text and text.strip():
        ask(text.strip())


def ask(text: str) -> None:
    with st.chat_message("user"):
        st.text(text)
    is_new = st.session_state.chat_id is None
    try:
        if is_new:
            st.session_state.chat_id = call("POST", "/chats").json()["id"]
        with st.chat_message("assistant"):
            show_answer_while_written(st.session_state.chat_id, text)
    except BackendError as error:
        # Without an answer from the backend, the question may still be running, so the chat stays.
        if is_new and st.session_state.chat_id and error.status:
            remove_empty_chat()
        show_error(error)
        return
    st.rerun()


def show_answer_while_written(chat_id: int, question: str) -> None:
    label, box = st.empty(), st.empty()
    box.caption("Searching the documents...")
    response = call("POST", f"/chats/{chat_id}/questions", timeout=300, json={"question": question}, stream=True)
    answer = ""
    try:
        for line in response.iter_lines():
            event = json.loads(line)
            if "error" in event:
                raise BackendError(event["error"], event["status"])
            if event.get("answer_type") == "general":
                label.caption(GENERAL_LABEL)
            if "text" in event:
                answer += event["text"]
                box.text(answer)
    except requests.RequestException:
        raise BackendError("The connection stopped. Open this chat again in a moment to see the answer.") from None


def remove_empty_chat() -> None:
    chat_id, st.session_state.chat_id = st.session_state.chat_id, None
    try:
        call("DELETE", f"/chats/{chat_id}")
        call("DELETE", f"/chats/{chat_id}", params={"forever": True})
    except BackendError:
        pass  # the first error is the one to show


def show_question(question: dict) -> None:
    with st.chat_message("user"):
        st.text(question["question"])
    with st.chat_message("assistant"):
        answer = question["answer"] or NOT_FOUND
        if answer == NOT_FOUND:
            st.text("Not found in the documents.")
        else:
            if question["answer_type"] == "general":
                st.caption(GENERAL_LABEL)
            st.text(answer)
        show_sources(question["sources"], found=answer != NOT_FOUND and question["answer_type"] == "documents")
        if float(question["seconds"] or 0) > 0:
            st.caption(f"Answered in {float(question['seconds']):.1f} seconds")


def show_sources(sources: list[dict], found: bool) -> None:
    cited = [source for source in sources if source["cited"]]
    if not sources:
        return
    if not found:
        with st.expander("Passages that were checked"):
            st.caption("These passages did not answer the question.")
            source_buttons(sources)
    elif cited:
        st.caption("Sources. Click to check:")
        source_buttons(cited)
    else:
        st.warning("The answer did not name its source. Check these passages before you use it:")
        source_buttons(sources)


def source_buttons(sources: list[dict]) -> None:
    for source in sources:
        label = as_label(source_name(source))
        if source["passage_id"] is None:
            st.caption(f"{label} (no longer available, because the document was deleted)")
        elif st.button(label, key=f"source_{source['question_id']}_{source['source_no']}"):
            source_dialog(source["passage_id"])


def source_name(source: dict) -> str:
    name = f"[{source['source_no']}] {source['file_name']}"
    if source["page"]:
        return f"{name}, page {source['page']}"
    if source["sheet"]:
        return f"{name}, sheet {source['sheet']}"
    if source["heading"]:
        heading = source["heading"]
        return f"{name}, {heading if len(heading) <= 80 else heading[:77] + '...'}"
    return name


# ---------- Source window ----------


@st.dialog("Source", width="large")
def source_dialog(passage_id: int) -> None:
    try:
        source = call("GET", f"/passages/{passage_id}").json()
        st.text(source["file_name"])
        if source["heading"]:
            st.text(f"Heading: {source['heading']}")
        if source["file_type"] in ("pdf", "image"):
            show_pages(source)
        else:
            show_extracted_text(source)
    except BackendError as error:
        show_error(error)
        return
    try:
        download_button(source)
    except BackendError as error:
        show_error(error)


def show_pages(source: dict) -> None:
    st.caption("The passage used for the answer is marked in yellow.")
    for page in source["pages"]:
        st.caption(f"Page {page} of {source['page_count']}")
        st.image(call("GET", f"/passages/{source['id']}/page/{page}").content, width="stretch")


def show_extracted_text(source: dict) -> None:
    if source["sheet"]:
        st.text(f"Sheet: {source['sheet']}")
    if source["rows"]:
        first, last = source["rows"]
        st.text(f"Row: {first}" if first == last else f"Rows: {first} to {last}")
    st.caption("This is text taken from the file, so it looks different from the original. The passage used for the answer is marked in yellow.")
    text = source["text"]
    passage = f'<div style="background:#fff3a3;color:#111;padding:8px;margin:8px 0">{text_html(text["passage"])}</div>'
    st.html(text_html(text["before"].strip("\n")) + passage + text_html(text["after"].strip("\n")))


def download_button(source: dict) -> None:
    file = call("GET", f"/documents/{source['document_id']}/file").content
    st.download_button("Download the original file", file, file_name=source["file_name"], on_click="ignore")


# ---------- Documents ----------


def documents_page() -> None:
    st.header("Documents")
    data = call("GET", "/documents").json()
    upload_form()
    st.subheader("Saved documents")
    show_storage(data)
    if not data["documents"]:
        st.caption("No documents yet.")
    for document in data["documents"]:
        show_document(document)


def upload_form() -> None:
    st.caption(
        f"Add one file at a time: PDF, Word (.docx), Excel (.xlsx) or a picture. The limit is {MAX_FILE_MB} MB and 100 pages. "
        "Reading a file can take several minutes. Nobody can ask questions during this time."
    )
    # A new key empties the file box after a file was added.
    key = f"file_{st.session_state.uploads}"
    file = st.file_uploader("File", type=FILE_TYPES, max_upload_size=MAX_FILE_MB, key=key)
    if not st.button("Add this document", type="primary", disabled=file is None):
        return
    try:
        with st.spinner("Reading the file. This can take several minutes. Please keep this page open..."):
            result = call("POST", "/documents", timeout=2100, files={"file": (file.name, file.getvalue())}).json()
    except BackendError as error:
        show_error(error)
        return
    st.session_state.uploads += 1
    if result.get("warnings"):
        st.session_state.warning = "Some parts cannot be used for answers. " + " ".join(result["warnings"])
    finish(f"{file.name} was added with {result['passages']} passages.")


def show_storage(data: dict) -> None:
    text = f"Storage used: {data['used_mb']} MB of {data['limit_mb']} MB ({data['percent']}%)"
    st.progress(min(data["percent"] / 100, 1.0), text=text)
    if data["warning"]:
        st.warning("The storage is almost full. When it is full, no file can be added until you delete one.")


def show_document(document: dict) -> None:
    with st.container(border=True):
        info, delete = st.columns([5, 1], vertical_alignment="center")
        info.text(document["file_name"])
        size = document["file_size_bytes"] / 1024 / 1024
        details = [f"{size:.1f} MB" if size >= 0.1 else f"{document['file_size_bytes'] / 1024:.0f} KB"]
        if document["page_count"]:
            details.append(f"pages: {document['page_count']}")
        details += [f"passages: {document['passages']}", f"added: {local_date(document['uploaded_at'])}"]
        info.caption(" | ".join(details))
        if delete.button("Delete", key=f"delete_document_{document['id']}"):
            delete_dialog(document["file_name"], f"/documents/{document['id']}", "The document was deleted.")


@st.dialog("Delete forever?")
def delete_dialog(name: str, path: str, done: str) -> None:
    st.text(name)
    st.warning("This cannot be undone.")
    if path.startswith("/documents"):
        st.caption("Old answers stay in the chats, but you cannot open this source again.")
    if st.button("Yes, delete forever", type="primary", key="confirm_delete"):
        try:
            call("DELETE", path)
        except BackendError as error:
            show_error(error)
            return
        finish(done)


# ---------- Trash and settings ----------


def trash_page() -> None:
    st.header("Trash")
    chats = call("GET", "/chats", params={"trash": True}).json()
    if not chats:
        st.caption("The trash is empty.")
    for chat in chats:
        show_deleted_chat(chat)
    st.header("Settings")
    settings_form()


def show_deleted_chat(chat: dict) -> None:
    with st.container(border=True):
        info, restore, delete = st.columns([4, 1, 1.4], vertical_alignment="center")
        info.text(chat["title"])
        info.caption(f"Will be deleted forever on {local_date(chat['delete_forever_at'])}")
        if restore.button("Restore", key=f"restore_{chat['id']}"):
            call("POST", f"/chats/{chat['id']}/restore")
            finish("The chat was restored.")
        if delete.button("Delete forever", key=f"delete_chat_{chat['id']}"):
            delete_dialog(chat["title"], f"/chats/{chat['id']}?forever=true", "The chat was deleted forever.")


def settings_form() -> None:
    saved = call("GET", "/settings").json()["trash_days"]
    with st.form("settings"):
        days = st.number_input("Days to keep chats in the trash (1 to 365)", 1, 365, saved)
        st.caption("If you choose fewer days, older chats in the trash can be deleted forever immediately.")
        if st.form_submit_button("Save"):
            call("PUT", "/settings", json={"trash_days": days})
            finish("The setting was saved.")


# ---------- Page ----------


def show_messages() -> None:
    if message := st.session_state.pop("message", None):
        st.success(as_label(message))
    if warning := st.session_state.pop("warning", None):
        st.warning(as_label(warning))


def main() -> None:
    st.set_page_config(page_title="Document assistant", page_icon=":material/description:")
    st.session_state.setdefault("page", CHAT)
    st.session_state.setdefault("chat_id", None)
    st.session_state.setdefault("uploads", 0)
    st.info("Use non-confidential documents only. Answers can be wrong: check the source before you act on an answer.")
    show_messages()
    try:
        sidebar()
        {CHAT: chat_page, DOCUMENTS: documents_page, TRASH: trash_page}[st.session_state.page]()
    except BackendError as error:
        show_error(error)
        st.button("Try again")


main()
