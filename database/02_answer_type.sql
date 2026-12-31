-- Where an answer came from: the documents, the general knowledge of the model, or a fixed reply such as "Hello".
-- Safe to run again on a database that already has it.
ALTER TABLE questions ADD COLUMN IF NOT EXISTS answer_type text NOT NULL DEFAULT 'documents'
  CHECK (answer_type IN ('documents', 'general', 'small_talk'));
