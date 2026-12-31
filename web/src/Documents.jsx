import { useRef, useState } from "react";
import Icon from "./Icon.jsx";

const FILE_TYPES = [".pdf", ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".tif", ".tiff"];
const MAX_FILE_MB = 20;
const FILES_PER_PAGE = 10;
const TYPE_NAMES = { pdf: "PDF", word: "Word", excel: "Excel", image: "Picture" };

export default function Documents({ data, saving, onAdd, onRetry, onTrash, onError }) {
  const [dragging, setDragging] = useState(false);
  const [chosenPage, setPage] = useState(1);
  const input = useRef(null);

  // The newest file is first. The last page can disappear when files are deleted.
  const all = data?.documents ?? [];
  const pages = Math.max(1, Math.ceil(all.length / FILES_PER_PAGE));
  const page = Math.min(chosenPage, pages);
  const first = (page - 1) * FILES_PER_PAGE;
  const shown = all.slice(first, first + FILES_PER_PAGE);

  function add(files) {
    if (saving || !files.length) return;
    const [file] = files;
    if (files.length > 1) return onError("Please add one file at a time.");
    if (!FILE_TYPES.some((type) => file.name.toLowerCase().endsWith(type)))
      return onError("This file type is not supported. Use PDF, .docx, .xlsx, PNG, JPG or TIFF.");
    if (file.size > MAX_FILE_MB * 1024 * 1024) return onError(`The file is over the limit of ${MAX_FILE_MB} MB.`);
    setPage(1); // the new file is at the top of the first page
    onAdd(file);
  }

  return (
    <div className="scroll page">
      <div className="page-inner">
        <div>
          <h1>Documents</h1>
          <p>The assistant searches these files. New files are prepared in the background, and questions wait during that time.</p>
        </div>

        <div
          className={`drop ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            add([...event.dataTransfer.files]);
          }}
        >
          <span className="tile big">
            <Icon name="upload" />
          </span>
          <div>
            <strong>{saving ? `Saving ${saving}…` : "Drop a file here"}</strong>
            <div className="small">PDF, Word, Excel or a scan. Up to {MAX_FILE_MB} MB and 100 pages.</div>
          </div>
          <button type="button" className="button primary" disabled={Boolean(saving)} onClick={() => input.current.click()}>
            Choose a file
          </button>
          <input
            ref={input}
            type="file"
            hidden
            aria-label="File"
            accept={FILE_TYPES.join(",")}
            onChange={(event) => {
              add([...event.target.files]);
              event.target.value = ""; // the same file can be chosen again
            }}
          />
        </div>

        {data && (
          <div className="card">
            {!data.documents.length && <p className="card-row">No documents yet.</p>}
            {shown.map((document) => (
              <div key={document.id} className="card-row">
                <span className="tile">
                  <Icon name="file-text" size={16} />
                </span>
                <div className="lines">
                  <strong title={document.file_name}>{document.file_name}</strong>
                  <span className="small">{details(document)}</span>
                  <Status document={document} onRetry={onRetry} />
                </div>
                <a className="ghost" href={`/documents/${document.id}/file`} download aria-label={`Download ${document.file_name}`}>
                  <Icon name="download" size={16} />
                </a>
                <button type="button" className="ghost" aria-label={`Move to trash: ${document.file_name}`} onClick={() => onTrash(document)}>
                  <Icon name="trash-2" size={16} />
                </button>
              </div>
            ))}
            {pages > 1 && (
              <nav className="card-row pages" aria-label="Pages of documents">
                <span className="small">
                  {first + 1} to {first + shown.length} of {all.length} files
                </span>
                <button type="button" className="button outline" disabled={page === 1} onClick={() => setPage(page - 1)}>
                  Previous
                </button>
                <span className="small" aria-live="polite">
                  Page {page} of {pages}
                </span>
                <button type="button" className="button outline" disabled={page === pages} onClick={() => setPage(page + 1)}>
                  Next
                </button>
              </nav>
            )}
            <div className="card-row small">
              {data.used_mb} MB of {data.limit_mb} MB used ({data.percent}%){data.trash.length > 0 && ", with the trash"}
              <meter min={0} max={100} high={80} value={data.percent} aria-label="Storage used" />
            </div>
          </div>
        )}
        {data?.warning && <p className="small general">The storage is almost full. When it is full, no file can be added until you delete one forever in the trash.</p>}
      </div>
    </div>
  );
}

/** Shown only while a file is not ready, or when a part of it cannot be used. */
function Status({ document, onRetry }) {
  const { status, status_message, percent, file_name, replaces_id } = document;
  const version = replaces_id ? "New version. " : "";
  if (status === "waiting") return <span className="small">{version}Waiting to be prepared</span>;
  if (status === "preparing")
    return (
      <span className="small status">
        <Icon name="loader-circle" size={16} />
        {version}Preparing {percent}%
        <progress max={100} value={percent} aria-label={`Preparing ${file_name}`} />
      </span>
    );
  if (status === "failed")
    return (
      <span className="small status red">
        <Icon name="triangle-alert" size={16} />
        <span>
          {version}Failed. {status_message}
          {replaces_id && " The old version is still used."}
        </span>
        <button type="button" className="link" onClick={() => onRetry(document)}>
          Try again
        </button>
      </span>
    );
  return status_message ? <span className="small status general">Some parts cannot be used for answers. {status_message}</span> : null;
}

function details({ file_type, page_count, file_size_bytes, passages, uploaded_at }) {
  const mb = file_size_bytes / 1024 / 1024;
  return [
    TYPE_NAMES[file_type] ?? file_type,
    page_count && `${page_count} ${page_count === 1 ? "page" : "pages"}`,
    mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.ceil(file_size_bytes / 1024)} KB`,
    passages > 0 && `${passages} passages`,
    `added ${new Date(uploaded_at).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })}`,
  ]
    .filter(Boolean)
    .join(" · ");
}
