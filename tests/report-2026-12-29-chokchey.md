# End-to-end test on ChokChey documents, 29 December 2026

**Claude wrote the questions and graded the answers. A person must check both.** Fill in the last column of `results-2026-12-29-chokchey-e2e-run2.csv`.

50 questions through the running app (Qwen3.5 4B): Annual Report 24, Code of Conduct 10, job descriptions 6, no answer 10. Sample files were in the trash; other public and personal files were still in the app.

| Test | Target | Result |
| --- | --- | --- |
| Right page given to the model | 36 of 40 | 34 |
| Right and complete answer | 34 of 40 | **29** |
| Right source cited | 36 of 40 | 32 |
| "Not found" when there is no answer | 9 of 10 | 10 |
| Typical / longest time | 30 s | 3.4 s / 10.1 s |

- 6 "Not found" (A03, A06, A20, C02, C09, J02): search missed the page every time.
- 4 not complete (A04, C01, C05, C06). 1 from the wrong document (J03, `commercial-loan-policy.pdf`).
- Run 1 gave the same results, except that C01 was complete and A11, A12, A22 were cut at 10 seconds.
- Second set by another session, `chokchey_questions.csv` (test script, not the app; it ran while another test was running, so ignore its times): 29 of 40 right, 9 of 10 "Not found". N06 gave the 2% closing fee of the US policy as ours.

## Search fixes tried on a temporary copy (search only, app not changed)

| Right page found | This set | Second set |
| --- | --- | --- |
| Now | 34 of 40 | 32 of 40 |
| Only the 4 ChokChey files | 36 | 33 |
| Document title added to each passage (vector and keywords) | **39** | **36** |
| Both | 39 | 37 |

## Other functions

Upload (Word, 16 s), same file refused, source with highlight, download, trash, restore, delete forever, web page: all work. First question after adding a file: 20.6 s and cut, because the model loads again. Khmer and Korean, 4 questions: 2 right, 1 wrong (CEO asked, COO given), 1 "Not found". "What is a balance sheet?" got "Not found" instead of a general answer.

Run again: `python tests/run_chokchey_test.py chokchey_e2e_questions.csv <results>.csv`. Only one test at a time.
