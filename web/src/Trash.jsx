import { useEffect, useState } from "react";
import { api } from "./api.js";
import Confirm from "./Confirm.jsx";
import Icon from "./Icon.jsx";

export default function Trash({ chats, documents, onRestoreChat, onDeleteChats, onRestoreDocument, onDeleteDocuments, onSaveSettings, onError }) {
  const [settings, setSettings] = useState(null);
  const [deleting, setDeleting] = useState(null); // what the user is asked to confirm

  useEffect(() => {
    api.settings().then(setSettings, onError);
  }, [onError]);

  return (
    <div className="scroll page">
      <div className="page-inner">
        <div>
          <h1>Trash</h1>
          <p>Deleted documents and chats wait here. You can restore them before the date shown.</p>
        </div>

        <h2>Documents</h2>
        <List
          items={documents?.map((document) => ({ ...document, name: document.file_name }))}
          empty="No documents in the trash."
          onRestore={onRestoreDocument}
          kind="documents"
          onDelete={(items) =>
            setDeleting({
              names: items.map((item) => item.name),
              kind: "documents",
              note: "The original files are deleted too. Old answers stay in the chats, but you cannot open these sources again.",
              onYes: () => onDeleteDocuments(items.map((item) => item.id)),
            })
          }
        />

        <h2>Chats</h2>
        <List
          items={chats?.map((chat) => ({ ...chat, name: chat.title }))}
          empty="No chats in the trash."
          onRestore={onRestoreChat}
          kind="chats"
          onDelete={(items) =>
            setDeleting({ names: items.map((item) => item.name), kind: "chats", onYes: () => onDeleteChats(items.map((item) => item.id)) })
          }
        />

        <h2>Settings</h2>
        {settings && <DaysSettings saved={settings} onSave={onSaveSettings} />}
      </div>
      {deleting && <Confirm {...deleting} onClose={() => setDeleting(null)} />}
    </div>
  );
}

function DaysSettings({ saved, onSave }) {
  const [days, setDays] = useState({ documents: saved.document_trash_days, chats: saved.chat_trash_days });
  return (
    <form
      className="card settings"
      onSubmit={(event) => {
        event.preventDefault();
        onSave({ document_trash_days: Number(days.documents), chat_trash_days: Number(days.chats) });
      }}
    >
      {["documents", "chats"].map((kind) => (
        <div key={kind} className="setting">
          <label htmlFor={`${kind}-days`}>Days to keep {kind} in the trash (1 to 365)</label>
          <input
            id={`${kind}-days`}
            type="number"
            min={1}
            max={365}
            step={1}
            required
            value={days[kind]}
            onChange={(event) => setDays({ ...days, [kind]: event.target.value })}
          />
        </div>
      ))}
      <div className="setting">
        <p className="small">If you choose fewer days, older items in the trash can be deleted forever immediately.</p>
        <button type="submit" className="button primary">
          Save
        </button>
      </div>
    </form>
  );
}

function List({ items, kind, empty, onRestore, onDelete }) {
  const [chosen, setChosen] = useState(new Set()); // the ids with a check mark
  if (!items) return null;
  const selected = items.filter((item) => chosen.has(item.id)); // an item can leave the trash while it is checked

  function toggle(id) {
    const next = new Set(chosen);
    if (!next.delete(id)) next.add(id);
    setChosen(next);
  }

  return (
    <div className="card">
      {!items.length && <p className="card-row">{empty}</p>}
      {items.length > 1 && (
        <div className="card-row wraps">
          <label className="select-all">
            <input
              type="checkbox"
              checked={selected.length === items.length}
              ref={(box) => {
                if (box) box.indeterminate = selected.length > 0 && selected.length < items.length;
              }}
              onChange={() => setChosen(new Set(selected.length === items.length ? [] : items.map((item) => item.id)))}
            />
            {selected.length ? `${selected.length} of ${items.length} ${kind} selected` : `Select all ${items.length} ${kind}`}
          </label>
          <button type="button" className="button outline red" disabled={!selected.length} onClick={() => onDelete(selected)}>
            Delete selected forever
          </button>
        </div>
      )}
      {items.map((item) => (
        <div key={item.id} className="card-row wraps">
          {items.length > 1 && <input type="checkbox" aria-label={`Select ${item.name}`} checked={chosen.has(item.id)} onChange={() => toggle(item.id)} />}
          <div className="lines">
            <strong title={item.name}>{item.name}</strong>
            <span className="small">
              Will be deleted forever on{" "}
              {new Date(item.delete_forever_at).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })}
            </span>
          </div>
          <button type="button" className="button outline" onClick={() => onRestore(item.id)}>
            <Icon name="rotate-ccw" />
            Restore
          </button>
          <button type="button" className="button outline red" onClick={() => onDelete([item])}>
            Delete forever
          </button>
        </div>
      ))}
    </div>
  );
}
