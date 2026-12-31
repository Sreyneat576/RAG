# Document titles in search, 31 December 2026

**Claude graded the answers. A person must check them**, in the last column of `results-2026-12-31-e2e-titles-final.csv`.

## What changed

1. The document title is part of every passage for search, in the vector and in the keywords (`database/07_document_title.sql`, `ingest/save.py`). All 690 saved passages were updated with `ingest/add_titles.py`. The text and the source pages are the same.
2. The model gets the best 5 passages, not 4. **This needs `PASSAGES_TO_MODEL=5` in `.env`.** With 4, the home page question about the highest interest rate gives "Not found".
3. Loose numbers from charts come last (`_is_chart` in `backend/app/search.py`). Without this, a chart gave wrong loans ($55.0 million) and clients (6,103).

## Results

The answers were tested on a temporary copy of the app with 5 passages, on the same database.

| Test | Target | 30 December | Now |
| --- | --- | --- | --- |
| Right page given to the model (80 questions, search only) | | 68 | **77** |
| Right and complete main answer | 34 of 40 | 32 | **36** |
| Also without a wrong added detail | | 30 | 34 |
| "Not found" when there is no answer | 9 of 10 | 10 | 10 |
| Typical / longest time | 30 s | 9.1 s / 24.9 s | 12.2 s / 28.9 s |

- Now right: A03, A04, A20, J02, and J03 (it uses ChokChey's job description, not the US loan policy).
- Still not right: C06 (incomplete), C09 (not found), C02 (says "No" to gifts, the document allows them within limits).
- Worse: A09, solvency ratio in 2023 (20.9%, right is 25.0%). It is only in a chart that has lost the link between numbers and years.
- Wrong added details: A14, C01.
- The two interest rate questions give 18%. Khmer: the CEO question still gives the Chief Operating Officer.
- Slower: a fifth passage is more text to read, and the graphics card was already slow. The two causes were not measured separately.
- Upload, replace, trash and restore were tested again and work. A new file gets its title.

Backup from before the change: `data/backups/rag-2026-12-30-171545.dump`. After putting back an older backup, run `docker compose exec ingest python add_titles.py`.
