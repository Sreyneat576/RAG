import { useEffect, useRef } from "react";

/** Asks what to do when another document has the same name but different content. */
export default function SameName({ name, newName, onChoose, onClose }) {
  const dialog = useRef(null);
  useEffect(() => {
    dialog.current.showModal();
  }, []);

  function choose(choice) {
    onChoose(choice);
    dialog.current.close();
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="same-name-title">
      <h2 id="same-name-title">This name is already used</h2>
      <p>
        <strong>{name}</strong> is already in the list, but the content is different.
      </p>
      <p>
        <strong>Replace:</strong> this is a new version. The old file is used until the new one is ready, then it goes to the trash.
      </p>
      <p>
        <strong>Keep both:</strong> this is another document. It is saved as {newName}, and the assistant uses both.
      </p>
      <div className="dialog-buttons">
        <button type="button" className="button outline" onClick={() => dialog.current.close()}>
          Cancel
        </button>
        <button type="button" className="button outline" onClick={() => choose("keep_both")}>
          Keep both
        </button>
        <button type="button" className="button primary" onClick={() => choose("replace")}>
          Replace
        </button>
      </div>
    </dialog>
  );
}
