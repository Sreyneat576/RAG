// All requests to the backend. Every error has a message that can be shown to the user.

export class ApiError extends Error {
  /** `status` is undefined when the backend gave no answer. */
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data; // everything the backend said about the error
  }
}

const NO_ANSWER =
  "The system cannot be reached. Wait one minute and try again. If it still fails, check that Docker is running.";

async function send(method, path, body) {
  const options = { method };
  if (body instanceof FormData) options.body = body;
  else if (body) {
    options.body = JSON.stringify(body);
    options.headers = { "Content-Type": "application/json" };
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ApiError(NO_ANSWER);
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(errorMessage(data?.detail, response.status), response.status, data);
  }
  return response;
}

function errorMessage(detail, status) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return "Please check your input. " + detail.map((item) => `${item.loc.at(-1)}: ${item.msg}.`).join(" ");
  return `The system had a problem (error ${status}). Please try again.`;
}

const json = async (...request) => (await send(...request)).json();

export const api = {
  chats: () => json("GET", "/chats"),
  chat: (id) => json("GET", `/chats/${id}`),
  newChat: () => json("POST", "/chats"),
  moveToTrash: (id) => json("DELETE", `/chats/${id}`),
  trash: () => json("GET", "/chats?trash=true"),
  restore: (id) => json("POST", `/chats/${id}/restore`),
  deleteChat: (id) => json("DELETE", `/chats/${id}?forever=true`),
  documents: () => json("GET", "/documents"),
  retryDocument: (id) => json("POST", `/documents/${id}/retry`),
  documentToTrash: (id) => json("DELETE", `/documents/${id}`),
  restoreDocument: (id) => json("POST", `/documents/${id}/restore`),
  deleteDocument: (id) => json("DELETE", `/documents/${id}?forever=true`),
  passage: (id) => json("GET", `/passages/${id}`),
  settings: () => json("GET", "/settings"),
  saveSettings: (settings) => json("PUT", "/settings", settings),
  /** sameName: "ask", "replace" or "keep_both", for when another document has this name. */
  addDocument(file, sameName) {
    const form = new FormData();
    form.append("same_name", sameName);
    form.append("file", file);
    return json("POST", "/documents", form);
  },
};

/** Sends a question. Calls onEvent for each part of the answer while it is written. */
export async function ask(chatId, question, onEvent) {
  const response = await send("POST", `/chats/${chatId}/questions`, { question });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  let finished = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const lines = (waiting + value).split("\n");
      waiting = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        if (event.error) throw new ApiError(event.error, event.status);
        if (event.done) finished = true;
        else onEvent(event);
      }
    }
  } catch (error) {
    if (error instanceof ApiError) throw error;
  }
  if (!finished) throw new ApiError("The connection stopped. Open this chat again in a moment to see the answer.");
}
