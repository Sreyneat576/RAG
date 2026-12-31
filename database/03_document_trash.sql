-- A date means the document is in the trash: it is not searched, and it can be restored.
-- Safe to run again on a database that already has it.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS deleted_at timestamptz;
