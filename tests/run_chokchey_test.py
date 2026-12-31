"""Asks every question in a CSV file through the running app, like a user, and saves the answers.

python tests/run_chokchey_test.py chokchey_questions.csv results.csv
Its own test chats are deleted at the end. A person fills in the last column of the results.
"""
import csv, json, sys, time, urllib.request
from pathlib import Path

APP = "http://127.0.0.1:8000"  # not "localhost": Windows adds 2 seconds to each call
HERE = Path(__file__).parent


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(APP + path, data, {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(request, timeout=180) as reply:
        return reply.read().decode()


rows = list(csv.DictReader(open(HERE / sys.argv[1], encoding="utf-8-sig")))
chats = []
out = []
try:
    for number, row in enumerate(rows):
        if number % 25 == 0:  # a chat can hold 30 questions
            chats.append(json.loads(call("POST", "/chats"))["id"])
        start = time.monotonic()
        error = ""
        try:
            events = [json.loads(x) for x in call("POST", f"/chats/{chats[-1]}/questions", {"question": row["question"]}).splitlines()]
            error = next((e["error"] for e in events if "error" in e), "")
        except Exception as problem:
            error = str(problem)
        seconds = round(time.monotonic() - start, 1)
        last = json.loads(call("GET", f"/chats/{chats[-1]}"))["questions"][-1] if not error else {}
        sources = [f"{s['source_no']}{'*' if s['cited'] else ''}|{s['file_name']}|p{s.get('page')}" for s in last.get("sources", [])]
        out.append({**row, "answer": last.get("answer") or f"ERROR {error}", "answer_type": last.get("answer_type", ""),
                    "sources (* = cited)": "; ".join(sources), "seconds": last.get("seconds", seconds), "grade": ""})
        print(row["id"], out[-1]["seconds"], out[-1]["answer_type"], "|", out[-1]["answer"].replace("\n", " / "), "|", [s for s in sources if "*" in s], flush=True)
finally:
    with open(HERE / sys.argv[2], "w", encoding="utf-8-sig", newline="") as f:
        if out:
            w = csv.DictWriter(f, out[0].keys()); w.writeheader(); w.writerows(out)
    for chat in chats:
        call("DELETE", f"/chats/{chat}")
        call("DELETE", f"/chats/{chat}?forever=true")
