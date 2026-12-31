-- Documents and chats each have their own number of days in the trash. Both start with the old shared number.
-- Safe to run again on a database that already has it.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_schema = current_schema() AND table_name = 'user_settings' AND column_name = 'trash_days') THEN
    ALTER TABLE user_settings RENAME COLUMN trash_days TO chat_trash_days;
    ALTER TABLE user_settings ADD COLUMN document_trash_days int NOT NULL DEFAULT 30 CHECK (document_trash_days BETWEEN 1 AND 365);
    UPDATE user_settings SET document_trash_days = chat_trash_days;
  END IF;
END $$;
