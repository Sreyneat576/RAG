-- content_hash: a short code made from the content of the file. The same content always gives the same code.
-- replaces_id: this file is a new version. When it is ready, the old document goes to the trash.
-- Safe to run again on a database that already has it.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS content_hash text;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS replaces_id bigint REFERENCES documents(id) ON DELETE SET NULL;
