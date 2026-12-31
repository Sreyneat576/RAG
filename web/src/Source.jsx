import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import Icon from "./Icon.jsx";

/** The document beside the chat, with the passage marked in yellow. */
export default function Source({ passageId, onClose }) {
  const [source, setSource] = useState(null);
  const [error, setError] = useState("");
  const area = useRef(null);
  const mark = useRef(null);

  useEffect(() => {
    let current = true;
    api.passage(passageId).then(
      (data) => current && setSource(data),
      (problem) => current && setError(problem.message),
    );
    const onKey = (event) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      current = false;
      window.removeEventListener("keydown", onKey);
    };
  }, [passageId]);

  useEffect(() => {
    if (source?.text) mark.current.scrollIntoView({ block: "start" });
  }, [source]);

  return (
    <aside className="viewer" aria-label="Source">
      <div className="viewer-top">
        <div className="lines">
          <strong title={source?.file_name}>{source?.file_name ?? "Source"}</strong>
          <span className="small">{source && describe(source)}</span>
        </div>
        <button type="button" className="button outline square" aria-label="Close the source" onClick={onClose}>
          <Icon name="x" />
        </button>
      </div>

      <div className="scroll viewer-area" ref={area}>
        {error && <p role="alert">{error}</p>}
        {!source && !error && <p className="small">Opening the document…</p>}
        {source?.pages?.map((page, index) => (
          <figure key={page}>
            <figcaption className="small">
              Page {page} of {source.page_count}
            </figcaption>
            <a href={`/passages/${source.id}/page/${page}`} target="_blank" rel="noreferrer" title="Open this page in full size">
              <img
                src={`/passages/${source.id}/page/${page}`}
                alt={`Page ${page} of ${source.file_name}, with the passage marked in yellow`}
                onLoad={({ currentTarget: image }) => {
                  // Go to the yellow mark on the first page.
                  if (index === 0) area.current.scrollTop = image.offsetTop + source.mark_top * image.height - 80;
                }}
                onError={() => setError("The page cannot be shown. The original file may be missing.")}
              />
            </a>
          </figure>
        ))}
        {source?.text && (
          <div className="paper">
            <DocumentText text={source.text.before} />
            <div className="marked" ref={mark}>
              <DocumentText text={source.text.passage} />
            </div>
            <DocumentText text={source.text.after} />
          </div>
        )}
      </div>

      {source && (
        <div className="viewer-bottom">
          <span className="small">
            The passage used for the answer is marked in yellow.
            {source.text && " This is text taken from the file, so it looks different from the original."}
          </span>
          <a className="button outline" href={`/documents/${source.document_id}/file`} download>
            <Icon name="download" />
            Download
          </a>
        </div>
      )}
    </aside>
  );
}

function describe({ sheet, rows, heading }) {
  const parts = [];
  if (sheet) parts.push(`Sheet ${sheet}`);
  if (rows) parts.push(rows[0] === rows[1] ? `row ${rows[0]}` : `rows ${rows[0]} to ${rows[1]}`);
  if (heading) parts.push(heading);
  return parts.join(" · ");
}

/** Text from a document. Lines that start with | become a table. React shows it as text, so it can never run code. */
function DocumentText({ text }) {
  const blocks = [];
  for (const line of text.replace(/^\n+|\n+$/g, "").split("\n")) {
    const isTable = line.startsWith("|");
    if (blocks.at(-1)?.isTable !== isTable) blocks.push({ isTable, lines: [] });
    blocks.at(-1).lines.push(line);
  }
  return blocks.map(({ isTable, lines }, index) => (
    <Fragment key={index}>{isTable ? <Table lines={lines} /> : <div className="document-text">{lines.join("\n")}</div>}</Fragment>
  ));
}

function Table({ lines }) {
  const rows = lines
    .filter((line, index) => !(index === 1 && /^\|[\s:|-]*-[\s:|-]*$/.test(line))) // the line under the column names
    // The document reader writes a | inside a cell as &#124;
    .map((line) => line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim().replaceAll("&#124;", "|")));
  return (
    <div className="table-box">
      <table>
        <tbody>
          {rows.map((cells, row) => (
            <tr key={row}>
              {cells.map((cell, column) => (
                <td key={column}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
