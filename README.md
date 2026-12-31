# RAG assistant (pilot)

Answers questions from our own documents and shows the source. Everything runs on this PC.

**Status:** the pilot works from end to end. See the test results in `tests/report-2026-12-28.md`.

**Use only non-confidential documents.** The pilot has no login.

## First setup

1. Start Docker Desktop.
2. Copy `.env.example` to `.env`.
3. Open `.env` and set your own `POSTGRES_PASSWORD`.
4. Run `docker compose up -d --build`. The first time takes about 15 minutes, because it downloads Docling and its models.
5. Open http://localhost:8501

## Commands

Run these in PowerShell, in this folder.

| Task | Command |
| --- | --- |
| Start | `docker compose up -d` |
| Stop, keep the data | `docker compose down` |
| See what is running | `docker compose ps` |
| Start again after a code change | `docker compose up -d --build` |
| Read error messages | `docker compose logs --tail 50 backend ingest` |
| Add all new files in `data/documents` | `docker compose exec ingest python save.py` |
| Back up the database to `data/backups` | `docker compose exec db sh /scripts/backup.sh` |
| Put a backup back (replaces everything) | `docker compose exec db sh /scripts/restore.sh <file name>` |

A backup does not include the original files. Copy the folder `data/documents` too.

**Port problem:** if the database says "Ports are not available", the Windows PostgreSQL service is using port 5432. Stop that service, or set `DB_PORT=5434` in `.env`. The web page works with any port.

Do not use `docker compose down -v`. It deletes the database.

## Where answers come from

1. Greetings and "who are you": fixed replies in `backend/app/small_talk.py`.
2. The documents, with a source. A second step then adds one or two details from the same source.
3. If the documents do not have it: general knowledge of the model, with a label. It must not guess company rules, fees or numbers. The model first sorts the question into company or general; company questions never get a general answer.
4. Otherwise: "Not found".

An answer is never cut because of time; only its length has a limit (`LLM_MAX_ANSWER_TOKENS`). Do not ask questions while a test runs: the model answers one request at a time. After a start or a new file, wait about 30 seconds until the models are loaded.

## Check how a file is split

1. Put the file in `data/documents`.
2. Run `docker compose exec ingest python chunk.py`.
3. Open `data/preview/<file name>.md`. It shows every passage, its heading, its size and its place in the file.

This does not change the database. A file is refused when it is damaged, over 20 MB or 100 pages, or when any page cannot be read.

## See the data

In pgAdmin, add a server with host `localhost`. Use the port (`DB_PORT`), database (`POSTGRES_DB`), user (`POSTGRES_USER`) and password from your `.env` file.

The files in `database` run only when the database is empty. Later changes to them do not change an existing database.

## Tables

| Table | One row for each |
| --- | --- |
| `documents` | File, including files in the trash |
| `passages` | Chunk: text, vector and position for highlighting |
| `chats` | Saved chat, including chats in the trash |
| `questions` | Question and its answer |
| `question_sources` | Passage given to the model for a question |
| `user_settings` | One row only: days to keep deleted documents, and days to keep deleted chats |

## Folders

| Folder | What it holds |
| --- | --- |
| `database` | The tables |
| `backend` | FastAPI: search and answers. It also sends the web page |
| `ingest` | Docling: reads and splits documents |
| `web` | Web page (React). `web/dist` is the built page that the app uses |
| `old-streamlit-page` | The first web page, not used any more. Safe to delete |
| `data/documents` | Original files |
| `data/preview` | Passages to check by eye. Safe to delete |
| `data/backups` | Database backups |
| `scripts` | Backup and restore |
| `tests` | Sample files, tuning questions, test questions and the test script |

## Adding a file

The web page saves the file at once. The backend then prepares the files one by one in the background, and the Documents page shows the status:

| Status | Meaning |
| --- | --- |
| Waiting | Another file is being prepared first |
| Preparing | Reading, splitting and making it searchable. Questions wait during this time |
| (no status) | Ready: you can ask about it |
| Failed | The reason is shown. Click "Try again", or delete the file |

If the app stops, the work continues when it starts again.

**Same name:** if the content is the same too, the file is refused. If the content is different, the page asks:

- **Replace:** a new version. The old file is used until the new one is ready, then it goes to the trash.
- **Keep both:** another document. It is saved as `name (2)`.

To go back to an old version, move the new one to the trash, then restore the old one. In the folder `data/documents`, a new version can have a longer name, such as `policy.1a2b3c4d.pdf`.

## Where an answer comes from

1. The documents. The answer shows its sources.
2. If the documents do not have it: the general knowledge of the model, with a clear label and no sources. When no passage is close to the question (score below `GENERAL_FIRST_BELOW`), this step comes first, because it is faster.
3. If both have nothing, or the question is about a company rule that is not in the documents: a friendly "Sorry, I couldn't find this".

The rules and examples for the model are in `backend/app/prompt.py`.

## Change the web page

This needs Node.js on the PC. In the folder `web`:

1. `npm install` (the first time only)
2. `npm run dev` shows your changes immediately at http://localhost:5173. The app must be running.
3. `npm run build` puts the new page in the app. Load the page again in the browser.

## Test the answers

```
docker compose run --rm --no-deps -v ./tests:/srv/tests backend python tests/run_test.py search
docker compose run --rm --no-deps -v ./tests:/srv/tests backend python tests/run_test.py answers
```

The second command writes `tests/results-....csv`. A person fills in the last column. Use `--file tuning_questions.csv` when you change settings, and keep `test_questions.csv` for the final test only.

## Models

To change the language model, set `LLM_MODEL` in `.env`, then run `docker compose up -d`.

Ollama uses the models already on this PC, in the Docker volume `hrd-ai_ollama`. It belongs to the `hrd-ai` project, so do not delete that volume.
