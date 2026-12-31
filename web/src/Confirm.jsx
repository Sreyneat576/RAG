import { useEffect, useRef } from "react";

const NAMES_SHOWN = 5;

/** Asks before one or more things are deleted forever. kind: "documents" or "chats". */
export default function Confirm({ names, kind, note, onYes, onClose }) {
  const dialog = useRef(null);
  useEffect(() => {
    dialog.current.showModal();
  }, []);
  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="confirm-title">
      <h2 id="confirm-title">{names.length > 1 ? `Delete ${names.length} ${kind} forever?` : "Delete forever?"}</h2>
      <ul className="names">
        {names.slice(0, NAMES_SHOWN).map((name, index) => (
          <li key={index}>{name}</li>
        ))}
        {names.length > NAMES_SHOWN && <li>and {names.length - NAMES_SHOWN} more</li>}
      </ul>
      <p>This cannot be undone. {note}</p>
      <div className="dialog-buttons">
        <button type="button" className="button outline" onClick={() => dialog.current.close()}>
          Cancel
        </button>
        <button
          type="button"
          className="button danger"
          onClick={() => {
            onYes();
            dialog.current.close();
          }}
        >
          Delete forever
        </button>
      </div>
    </dialog>
  );
}
