import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, ask } from "./api.js";
import Chat from "./Chat.jsx";
import Documents from "./Documents.jsx";
import Icon from "./Icon.jsx";
import SameName from "./SameName.jsx";
import Sidebar from "./Sidebar.jsx";
import Source from "./Source.jsx";
import Trash from "./Trash.jsx";

const isSmall = () => window.innerWidth <= 760;
const chatInAddress = () =>
  Number(window.location.hash.match(/^#chat-(\d+)$/)?.[1]) || null;

export default function App() {
  const [page, setPage] = useState("chat"); // chat, documents or trash
  const [chatId, setChatId] = useState(chatInAddress); // null: a new chat
  const [chat, setChat] = useState(null);
  const [lists, setLists] = useState({
    chats: null,
    documents: null,
    trash: null,
  });
  // The answer being written now: { chatId, question, text, answerType }. One at a time.
  const [pending, setPending] = useState(null);
  const [draft, setDraft] = useState(""); // the question being typed
  const [saving, setSaving] = useState(""); // the name of the file being saved, usually for less than a second
  const [sameName, setSameName] = useState(null); // a file waiting for the choice: replace or keep both
  const [sourceId, setSourceId] = useState(null);
  const [panelOpen, setPanelOpen] = useState(!isSmall());
  const [dark, setDark] = useState(
    () => localStorage.getItem("dark") === "yes",
  );
  const [notice, setNotice] = useState(null); // { text, kind: "ok" | "warning" | "error" }

  const openChatId = useRef(chatId);
  openChatId.current = chatId;

  const showError = useCallback((error) => {
    if (!(error instanceof ApiError)) console.error(error);
    setNotice({
      kind: "error",
      text:
        error instanceof ApiError
          ? error.message
          : "Something went wrong. Please load the page again.",
    });
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [chats, documents, trash] = await Promise.all([
        api.chats(),
        api.documents(),
        api.trash(),
      ]);
      setLists({ chats, documents, trash });
    } catch (error) {
      showError(error);
    }
  }, [showError]);

  const loadChat = useCallback(
    async (id) => {
      try {
        const loaded = await api.chat(id);
        if (openChatId.current === id) setChat(loaded);
      } catch (error) {
        if (openChatId.current !== id) return;
        if (error.status === 404) setChatId(null);
        showError(error);
      }
    },
    [showError],
  );

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Files are prepared in the background. Look at them every 2 seconds until all are finished.
  const documents = lists.documents?.documents;
  const preparing = documents?.find(
    (document) => document.status === "preparing",
  );
  const isWorking = documents?.some((document) =>
    ["waiting", "preparing"].includes(document.status),
  );
  useEffect(() => {
    if (!isWorking) return;
    const timer = setInterval(async () => {
      const now = await api.documents().catch(() => null); // try again after 2 seconds
      if (now) setLists((old) => ({ ...old, documents: now }));
    }, 2000);
    return () => clearInterval(timer);
  }, [isWorking]);

  // Tell the user when a file is finished, on every page.
  const before = useRef(new Map());
  useEffect(() => {
    if (!documents) return;
    for (const { id, file_name, status } of documents) {
      const old = before.current.get(id);
      if (!["waiting", "preparing"].includes(old?.status)) continue;
      const text = old.replaces_id
        ? `The new version of ${file_name} is ready. The old one is in the trash.`
        : `${file_name} is ready. You can ask about it now.`;
      if (status === "ready") setNotice({ kind: "ok", text });
      if (status === "failed")
        setNotice({
          kind: "error",
          text: `${file_name} could not be prepared. See the Documents page.`,
        });
    }
    before.current = new Map(
      documents.map((document) => [document.id, document]),
    );
  }, [documents]);

  useEffect(() => {
    // The address keeps the open chat, so it is still open after the page is loaded again.
    window.history.replaceState(
      null,
      "",
      chatId ? `#chat-${chatId}` : window.location.pathname,
    );
    setChat(null);
    if (chatId) loadChat(chatId);
  }, [chatId, loadChat]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("dark", dark ? "yes" : "no");
  }, [dark]);

  useEffect(() => {
    if (notice?.kind !== "ok") return;
    const timer = setTimeout(() => setNotice(null), 6000);
    return () => clearTimeout(timer);
  }, [notice]);

  function go(nextPage, nextChatId = chatId) {
    if (nextChatId !== chatId) setDraft("");
    setPage(nextPage);
    setChatId(nextChatId);
    setSourceId(null);
    if (isSmall()) setPanelOpen(false);
  }

  /** Runs a change (delete, restore, ...), then loads the lists again. */
  async function change(action, doneText) {
    try {
      await action();
      if (doneText) setNotice({ kind: "ok", text: doneText });
    } catch (error) {
      showError(error);
    }
    await refresh();
  }

  function deleteForever(ids, remove, kind) {
    const doneText =
      ids.length > 1
        ? `${ids.length} ${kind}s were deleted forever.`
        : `The ${kind} was deleted forever.`;
    return change(async () => {
      for (const id of ids) {
        await remove(id).catch((error) => {
          if (error.status !== 404) throw error; // 404: it is already gone
        });
      }
    }, doneText);
  }

  async function moveToTrash(id) {
    await change(async () => {
      await api.moveToTrash(id);
      if (openChatId.current === id) go("chat", null);
    }, "The chat is in the trash. You can restore it there.");
  }

  async function askQuestion(question) {
    setNotice(null);
    setDraft("");
    setPending({ chatId, question, text: "" });
    let id = chatId;
    try {
      if (!id) {
        id = (await api.newChat()).id;
        openChatId.current = id;
        setChatId(id);
        setPending({ chatId: id, question, text: "" });
        refresh(); // shows the new chat in the list
      }
      await ask(id, question, (event) =>
        setPending((now) => ({
          ...now,
          text: now.text + (event.text ?? ""),
          answerType: event.answer_type ?? now.answerType,
        })),
      );
      if (openChatId.current === id) await loadChat(id);
    } catch (error) {
      showError(error);
      if (openChatId.current === id) setDraft((now) => now || question); // so the user can send it again
      // Without an answer from the backend, the question may still be running, so the new chat stays.
      if (!chatId && id && error.status) {
        await api
          .moveToTrash(id)
          .then(() => api.deleteChat(id))
          .catch(() => {});
        if (openChatId.current === id) setChatId(null);
      }
    } finally {
      setPending(null);
      refresh();
    }
  }

  async function addDocument(file, sameName = "ask") {
    setSaving(file.name);
    try {
      const { file_name } = await api.addDocument(file, sameName);
      const later =
        sameName === "replace"
          ? "The old version is used until the new one is ready."
          : "It is now being prepared, and you will see a message when it is ready.";
      setNotice({ kind: "ok", text: `${file_name} is saved. ${later}` });
    } catch (error) {
      if (error.data?.same_name)
        setSameName({
          file,
          name: error.data.file_name,
          newName: error.data.new_name,
        });
      else showError(error);
    }
    setSaving("");
    refresh();
  }

  return (
    <div className="app">
      <header className="top">
        {!panelOpen && (
          <button
            type="button"
            className="button outline square"
            aria-label="Show chats"
            onClick={() => setPanelOpen(true)}
          >
            <Icon name="panel-left-open" />
          </button>
        )}
        <span className="logo">
          <Icon name="file-text" />
        </span>
        <strong>Document assistant</strong>
        <button
          type="button"
          className="button outline square theme"
          aria-label={dark ? "Use light colours" : "Use dark colours"}
          onClick={() => setDark(!dark)}
        >
          <Icon name={dark ? "sun" : "moon"} />
        </button>
      </header>

      <div className="body">
        {panelOpen && (
          <Sidebar
            lists={lists}
            page={page}
            chatId={chatId}
            answeringChatId={pending?.chatId}
            onOpenChat={(id) => go("chat", id)}
            onOpenPage={(name) => go(name)}
            onTrash={moveToTrash}
            onHide={() => setPanelOpen(false)}
          />
        )}
        <main>
          {notice && (
            <div
              className={`notice ${notice.kind}`}
              role={notice.kind === "ok" ? "status" : "alert"}
            >
              <Icon name={notice.kind === "ok" ? "check" : "triangle-alert"} />
              <span>{notice.text}</span>
              <button
                type="button"
                className="ghost"
                aria-label="Close this message"
                onClick={() => setNotice(null)}
              >
                <Icon name="x" size={16} />
              </button>
            </div>
          )}
          {page === "chat" && (
            <Chat
              key={chatId ?? "new"}
              chatId={chatId}
              chat={chat}
              pending={pending}
              preparing={preparing}
              draft={draft}
              onDraft={setDraft}
              onAsk={askQuestion}
              onOpenSource={setSourceId}
            />
          )}
          {page === "documents" && (
            <Documents
              data={lists.documents}
              saving={saving}
              onAdd={addDocument}
              onError={(text) => setNotice({ kind: "error", text })}
              onRetry={(document) =>
                change(() => api.retryDocument(document.id))
              }
              onTrash={(document) =>
                change(
                  () => api.documentToTrash(document.id),
                  "The document is in the trash. The assistant does not use it now.",
                )
              }
            />
          )}
          {page === "trash" && (
            <Trash
              chats={lists.trash}
              documents={lists.documents?.trash}
              onRestoreChat={(id) =>
                change(() => api.restore(id), "The chat was restored.")
              }
              onDeleteChats={(ids) => deleteForever(ids, api.deleteChat, "chat")}
              onRestoreDocument={(id) =>
                change(
                  () => api.restoreDocument(id),
                  "The document was restored. The assistant uses it again.",
                )
              }
              onDeleteDocuments={(ids) =>
                deleteForever(ids, api.deleteDocument, "document")
              }
              onSaveSettings={(settings) =>
                change(
                  () => api.saveSettings(settings),
                  "The setting was saved.",
                )
              }
              onError={showError}
            />
          )}
        </main>
        {sameName && (
          <SameName
            {...sameName}
            onChoose={(choice) => addDocument(sameName.file, choice)}
            onClose={() => setSameName(null)}
          />
        )}
        {page === "chat" && sourceId && (
          <Source
            key={sourceId}
            passageId={sourceId}
            onClose={() => setSourceId(null)}
          />
        )}
      </div>
    </div>
  );
}
