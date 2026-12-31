import { useState } from "react";
import Icon from "./Icon.jsx";

const MAX_CHATS = 50; // the same limit as in the backend

function dayOf(date) {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  if (date >= start) return "Today";
  start.setDate(start.getDate() - 1);
  return date >= start ? "Yesterday" : "Earlier";
}

function timeOf(date, day) {
  return day === "Earlier"
    ? date.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })
    : date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

export default function Sidebar({ lists, page, chatId, answeringChatId, onOpenChat, onOpenPage, onTrash, onHide }) {
  const [search, setSearch] = useState("");
  const words = search.trim().toLowerCase();
  const found = (lists.chats ?? []).filter((chat) => chat.title.toLowerCase().includes(words));
  const groups = Map.groupBy(found, (chat) => dayOf(new Date(chat.created_at)));

  return (
    <aside className="panel" aria-label="Chats">
      <div className="panel-top">
        <button type="button" className="button primary" onClick={() => onOpenChat(null)}>
          <Icon name="square-pen" />
          New chat
        </button>
        <button type="button" className="button outline square" aria-label="Hide chats" onClick={onHide}>
          <Icon name="panel-left-close" />
        </button>
      </div>
      <label className="search">
        <Icon name="search" />
        <input type="search" aria-label="Search chats" placeholder="Search chats…" value={search} onChange={(event) => setSearch(event.target.value)} />
      </label>

      <div className="chat-list scroll">
        {[...groups].map(([day, chats]) => (
          <section key={day}>
            <h2>{day}</h2>
            {chats.map((chat) => {
              const isOpen = page === "chat" && chat.id === chatId;
              return (
                <div key={chat.id} className={`row ${isOpen ? "on" : ""}`}>
                  <button type="button" className="open-chat" title={chat.title} aria-current={isOpen ? "page" : undefined} onClick={() => onOpenChat(chat.id)}>
                    <span className="tile">
                      <Icon name="message-circle" size={16} />
                    </span>
                    <span className="lines">
                      <strong>{chat.title}</strong>
                      <span className="small">{timeOf(new Date(chat.created_at), day)}</span>
                    </span>
                  </button>
                  <button
                    type="button"
                    className="ghost"
                    aria-label={`Move to trash: ${chat.title}`}
                    disabled={chat.id === answeringChatId}
                    onClick={() => onTrash(chat.id)}
                  >
                    <Icon name="trash-2" size={16} />
                  </button>
                </div>
              );
            })}
          </section>
        ))}
        {lists.chats && !found.length && <p className="small empty">{words ? "No chats found." : "No saved chats yet."}</p>}
      </div>

      <nav aria-label="Pages">
        <PageButton icon="files" name="Documents" count={lists.documents?.documents.length} isOpen={page === "documents"} onClick={() => onOpenPage("documents")} />
        <PageButton icon="trash-2" name="Trash and settings" count={lists.trash && lists.documents && lists.trash.length + lists.documents.trash.length} isOpen={page === "trash"} onClick={() => onOpenPage("trash")} />
        <span className="small empty">
          {lists.chats?.length ?? "…"} of {MAX_CHATS} chats
        </span>
      </nav>
    </aside>
  );
}

function PageButton({ icon, name, count, isOpen, onClick }) {
  return (
    <button type="button" className={`row page-button ${isOpen ? "on" : ""}`} aria-current={isOpen ? "page" : undefined} onClick={onClick}>
      <Icon name={icon} />
      {name}
      <span className="small">{count}</span>
    </button>
  );
}
