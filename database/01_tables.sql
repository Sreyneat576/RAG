-- Runs automatically the first time the database container starts.
-- The pilot has one user and no login, so there is no users table.

CREATE EXTENSION IF NOT EXISTS vector;

-- 1. One row per file. The original file stays in data/documents.
CREATE TABLE documents (
  id              bigserial PRIMARY KEY,
  file_name       text NOT NULL,
  file_path       text NOT NULL UNIQUE,
  file_type       text NOT NULL CHECK (file_type IN ('pdf', 'image', 'word', 'excel')),
  file_size_bytes bigint NOT NULL CHECK (file_size_bytes >= 0),  -- to check the storage limit
  page_count      int,          -- empty for Word and Excel
  extracted_text  text,         -- shown when a Word or Excel source is opened
  owner           text,
  department      text,
  version         text,
  uploaded_at     timestamptz NOT NULL DEFAULT now()
);

-- 2. One row per passage (chunk). Deleting a document deletes its passages.
CREATE TABLE passages (
  id          bigserial PRIMARY KEY,
  document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  chunk_no    int NOT NULL,
  heading     text,
  content     text NOT NULL,
  page        int,              -- first page of the passage
  sheet       text,             -- Excel sheet name
  -- Where to highlight. A list, because a passage can continue on the next page.
  --   PDF or image: [{"page": 3, "box": [left, top, right, bottom]}]   (parts of the page, 0 to 1)
  --   Word:         [{"start": 1200, "end": 1650}]   (place in extracted_text)
  --   Excel:        [{"sheet": "Rates", "first_row": 5, "last_row": 12, "start": 0, "end": 310}]
  positions   jsonb NOT NULL DEFAULT '[]',
  embedding   vector(1024) NOT NULL,  -- 1024 must match BGE-M3
  keywords    tsvector GENERATED ALWAYS AS
              (to_tsvector('english', coalesce(heading, '') || ' ' || content)) STORED,
  UNIQUE (document_id, chunk_no)
);
CREATE INDEX passages_keywords_idx ON passages USING gin (keywords);

-- 3. One row per saved chat. deleted_at is empty for a normal chat;
--    a date means the chat is in the trash.
CREATE TABLE chats (
  id         bigserial PRIMARY KEY,
  title      text NOT NULL DEFAULT 'New chat',
  created_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz
);

-- 4. One row per question, with its answer. Deleting a chat forever deletes its questions.
CREATE TABLE questions (
  id       bigserial PRIMARY KEY,
  chat_id  bigint NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
  question text NOT NULL,
  answer   text,
  seconds  numeric,             -- time to answer
  asked_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX questions_chat_idx ON questions (chat_id);

-- 5. The passages given to the model for each question.
--    If the document is deleted, passage_id becomes empty and the file name stays,
--    so the app can say that the source is no longer available.
CREATE TABLE question_sources (
  question_id bigint NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  source_no   int NOT NULL,     -- the number in the answer, such as [2]
  passage_id  bigint REFERENCES passages(id) ON DELETE SET NULL,
  file_name   text NOT NULL,
  cited       boolean NOT NULL DEFAULT false,
  PRIMARY KEY (question_id, source_no)
);
CREATE INDEX question_sources_passage_idx ON question_sources (passage_id);

-- 6. Settings the user can change on the web page. Always exactly one row.
CREATE TABLE user_settings (
  id         int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  trash_days int NOT NULL DEFAULT 30 CHECK (trash_days BETWEEN 1 AND 365)
);
INSERT INTO user_settings DEFAULT VALUES;
