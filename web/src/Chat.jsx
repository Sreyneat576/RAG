import { useEffect, useRef, useState } from "react";
import Icon from "./Icon.jsx";

const MAX_LETTERS = 1000;
const NOT_FOUND = "Not found"; // the same text as in backend/app/prompt.py
const SORRY =
  "Sorry, I couldn't find this in your documents, and I don't want to guess. You can ask me again in other words, or add a document that has the answer.";
// Every example must work with the documents in the app now. Test them again when a document is added or removed.
const EXAMPLES = [
  "How many hours of training should each staff member get in a year?",
  "Can sales staff keep asking after a customer says no?",
  "What is the highest yearly interest rate for a loan in Cambodia?",
  "What is inflation?",
];

export default function Chat({ chatId, chat, pending, preparing, draft, onDraft, onAsk, onOpenSource }) {
  const list = useRef(null);
  const box = useRef(null);

  const questions = chat?.questions ?? [];
  const answering = pending && pending.chatId === chatId ? pending : null;
  const left = chat?.questions_left;
  const isEmpty = !answering && !questions.length;
  const blocked = pending
    ? "Please wait until the answer is finished."
    : preparing
      ? `${preparing.file_name} is being prepared (${preparing.percent}%). You can ask again when it is ready.`
      : chat?.deleted_at
        ? "This chat is in the trash. Restore it there, or start a new chat."
        : left === 0
          ? "This chat is full. Please start a new chat."
          : "";

  // Follow the answer while it is written, unless the user scrolled up to read.
  const follow = useRef(true);
  useEffect(() => {
    if (follow.current) list.current.scrollTop = list.current.scrollHeight;
  }, [questions.length, answering?.text]);

  useEffect(() => {
    box.current?.focus();
  }, []);

  function submit(text) {
    const question = text.trim();
    if (!question || blocked) return;
    follow.current = true;
    onAsk(question);
  }

  return (
    <>
      <div
        className="scroll thread-scroll"
        ref={list}
        onScroll={({ currentTarget: el }) => {
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
        }}
      >
        {isEmpty && (!chatId || chat) && (
          <div className="welcome">
            <div>
              <h1>How can I help today?</h1>
              <p>Ask about your documents. The answer shows its source.</p>
            </div>
            <div className="examples">
              {EXAMPLES.map((text) => (
                <button key={text} type="button" disabled={Boolean(blocked)} onClick={() => submit(text)}>
                  <Icon name="sparkles" />
                  {text}
                </button>
              ))}
            </div>
          </div>
        )}
        {!isEmpty && (
          <div className="thread">
            <h1 className="hidden">{chat?.title ?? "New chat"}</h1>
            {questions.map((question) => (
              <Turn key={question.id} question={question} onOpenSource={onOpenSource} />
            ))}
            {answering && <AnswerBeingWritten answer={answering} />}
          </div>
        )}
      </div>

      <div className="ask">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            submit(draft);
          }}
        >
          <label htmlFor="question" className="hidden">
            Your question
          </label>
          <textarea
            id="question"
            ref={box}
            rows={1}
            maxLength={MAX_LETTERS}
            placeholder="Ask a question about the documents…"
            value={draft}
            onChange={(event) => onDraft(event.target.value)}
            onKeyDown={(event) => {
              // isComposing: Enter also confirms a word while typing Korean or Khmer.
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit(draft);
              }
            }}
          />
          <button type="submit" className="button primary" disabled={Boolean(blocked) || !draft.trim()}>
            <Icon name="send" />
            Send
          </button>
        </form>
        <p className="small">
          {(!pending && blocked) ||
            "Answers can be wrong: check the source. Each question is answered separately, so write the full question."}{" "}
          {left > 0 && <span className="together">{left} questions left in this chat.</span>}
        </p>
      </div>
    </>
  );
}

function Question({ text }) {
  return (
    <div className="question">
      <p>{text}</p>
    </div>
  );
}

function AssistantName() {
  return (
    <p className="small assistant-name">
      <Icon name="sparkles" size={16} />
      Assistant
    </p>
  );
}

function GeneralLabel() {
  return (
    <p className="small general">
      <Icon name="globe" size={16} />
      <span>
        <strong>General knowledge, not from your documents.</strong> Please check important facts.
      </span>
    </p>
  );
}

function AnswerBeingWritten({ answer }) {
  return (
    <>
      <Question text={answer.question} />
      <article aria-busy="true">
        <AssistantName />
        {!answer.text && (
          <p className="waiting" role="status">
            <Icon name="loader-circle" />
            Searching the documents…
          </p>
        )}
        {answer.answerType === "general" && <GeneralLabel />}
        <p className="answer">{answer.text === NOT_FOUND ? SORRY : <PlainText text={answer.text} />}</p>
      </article>
    </>
  );
}

function Turn({ question, onOpenSource }) {
  const [copied, setCopied] = useState(false);
  const isMissing = !question.answer || question.answer === NOT_FOUND;
  const answer = isMissing ? SORRY : question.answer;
  // Sources are shown only when the answer comes from them.
  const sources = !isMissing && question.answer_type === "documents" ? question.sources : [];
  const seconds = Number(question.seconds ?? 0);

  async function copy() {
    await navigator.clipboard.writeText(answer);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <>
      <Question text={question.question} />
      <article>
        <AssistantName />
        {question.answer_type === "general" && <GeneralLabel />}
        <AnswerText text={answer} sources={sources} onOpenSource={onOpenSource} />
        <Sources sources={sources} onOpenSource={onOpenSource} />
        <div className="answer-tools">
          <button type="button" className="ghost" aria-label={copied ? "Copied" : "Copy the answer"} onClick={copy}>
            <Icon name={copied ? "check" : "copy"} />
          </button>
          {seconds > 0 && <span className="small">Answered in {seconds.toFixed(1)} seconds</span>}
        </div>
      </article>
    </>
  );
}

/** The model sometimes writes **bold** words or # headings. Everything else stays plain text. */
function PlainText({ text }) {
  return text
    .replace(/^#{1,6} +/gm, "")
    .split(/\*\*(.+?)\*\*/)
    .map((part, index) => (index % 2 ? <strong key={index}>{part}</strong> : part));
}

/** The answer as plain text. Only marks such as [1] or [1, 2] become buttons, when that source can be opened. */
function AnswerText({ text, sources, onOpenSource }) {
  const parts = text.split(/(\[\d+(?:\s*,\s*\d+)*\])/);
  return (
    <p className="answer">
      {parts.map((part, index) => {
        if (index % 2 === 0) return <PlainText key={index} text={part} />;
        return part.match(/\d+/g).map((number) => {
          const source = sources.find((item) => item.source_no === Number(number));
          return source?.passage_id ? (
            <button key={`${index}-${number}`} type="button" className="cite" aria-label={`Open source ${number}`} onClick={() => onOpenSource(source.passage_id)}>
              [{number}]
            </button>
          ) : (
            `[${number}]`
          );
        });
      })}
    </p>
  );
}

function Sources({ sources, onOpenSource }) {
  if (!sources.length) return null;
  const cited = sources.filter((source) => source.cited);
  return (
    <div className="sources">
      {!cited.length && <p className="small general">The answer did not name its source. Check these passages before you use it:</p>}
      <Chips sources={cited.length ? cited : sources} onOpenSource={onOpenSource} />
    </div>
  );
}

function Chips({ sources, onOpenSource }) {
  return (
    <div className="chips">
      {sources.map((source) => (
        <button
          key={source.source_no}
          type="button"
          className="chip"
          disabled={!source.passage_id}
          title={source.passage_id ? source.heading : "Not available, because the document is in the trash or was deleted"}
          onClick={() => onOpenSource(source.passage_id)}
        >
          <strong>{source.source_no}</strong>
          <Icon name="file-text" size={16} />
          <span>
            {source.file_name}
            {place(source)}
            {!source.passage_id && " (not available)"}
          </span>
        </button>
      ))}
    </div>
  );
}

function place({ page, sheet, heading }) {
  if (page) return ` · page ${page}`;
  if (sheet) return ` · sheet ${sheet}`;
  const last = heading?.split(" > ").at(-1);
  return last ? ` · ${last.length > 60 ? `${last.slice(0, 57)}…` : last}` : "";
}
