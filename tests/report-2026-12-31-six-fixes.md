# Fixes for six problem questions, 31 December 2026

**Claude graded the answers. A person must check them.** The 50 questions were not run again (user decision).

| # | Question | Cause | Fix | Answer now |
| --- | --- | --- | --- | --- |
| 1 | Can I accept a gift from a client? | The right passage was the closest, but came after passages from the land law | Closest passage first (`search.py`) | Yes, to strengthen business relationships, in a prudent and reasonable way. It does not mention that bribery is prohibited |
| 2 | Who is the CEO? (Khmer) | Search missed the page | The question is also translated and searched in English | Mr. Park Cheon Gil |
| 3 | What was the solvency ratio in 2023? | The chart had lost the link between numbers and years | `ingest/chart.py` links them by their place on the page, only when every year has exactly one value | 25.0% |
| 4 | What can a customer do if they are not happy with how we solved their complaint? | The model gave only the last step | A rule to name all steps | Names NBC, ABC, CMA, CAFT and the courts, but puts NBC before CMA |
| 5 | Can we use a customer's photo for a success story? | The document says "consumer" and "photograph" | Word pairs for the keyword search (`SAME_MEANING` in `search.py`) | Only with prior written consent |
| 6 | What time am I not allowed to call a customer to ask for loan payment? | The extra sentence turned the rule around | Extra sentences that forbid something with a condition are dropped | 9 pm to 6 am and holidays, unless the consumer asks |

## Checks

- Right page found, search only: 79 of 80 (77 before). Still missing: "Which banks lend money to ChokChey?"
- 7 charts in the Annual Report were updated: all 28 values compared with the page. The monthly KHQR chart is not linked, because the match is not certain.
- New wordings, right: calling on Sunday at 10 pm, permission to film a client, active clients in 2023, net worth in 2022. "What was the solvency ratio in 2021?" gives "Not found", as it should.
- New wording, not found: "A supplier gave me a present. May I keep it?"
- An answer to a Khmer or Korean question is shown only with a source, because the model once wrote only "No" about gifts. That question gives "Not found" in Khmer.
- In the live app: 1, 2, 3, the 18% question and the loans of 2025 are right.

Backup from before the chart change: `data/backups/rag-2026-12-31-005118.dump`.
