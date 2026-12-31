-- A file is saved at once and prepared in the background. Only a "ready" document can be searched.
-- status_message: why it failed, or which parts of a ready file cannot be used.
-- Safe to run again on a database that already has it.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'ready'
  CHECK (status IN ('waiting', 'preparing', 'ready', 'failed'));
ALTER TABLE documents ADD COLUMN IF NOT EXISTS status_message text;
