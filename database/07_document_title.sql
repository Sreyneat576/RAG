-- The title of the document is part of every passage for search, because a passage such as "Article 4" does not
-- say which document it is from. save.py also puts it in the vector. The text of the passage does not change.
-- Safe to run again on a database that already has it. For old passages, run afterwards:
--   docker compose exec ingest python add_titles.py
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_schema = current_schema() AND table_name = 'passages' AND column_name = 'title') THEN
    ALTER TABLE passages ADD COLUMN title text NOT NULL DEFAULT '';
    ALTER TABLE passages DROP COLUMN keywords;
    ALTER TABLE passages ADD COLUMN keywords tsvector GENERATED ALWAYS AS
      (to_tsvector('english', title || ' ' || coalesce(heading, '') || ' ' || content)) STORED;
    CREATE INDEX passages_keywords_idx ON passages USING gin (keywords);
  END IF;
END $$;
