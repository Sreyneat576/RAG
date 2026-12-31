"""Waits for the backend, and runs save.py for each uploaded file.

save.py runs as a separate program, so the memory used by Docling is free again after each file.
This port is not open outside Docker.
"""

import json
import logging
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

logging.basicConfig(level=logging.INFO)
one_file_at_a_time = threading.Lock()


MAX_SECONDS = 1800
now: dict | None = None  # the file being added: {"file_name", "step", "done", "total", "started"}


def add(file_name: str) -> dict:
    global now
    path = Path("/data/documents") / Path(file_name).name
    if not path.is_file():
        return {"ok": False, "message": "The file was not found."}
    with one_file_at_a_time:
        now = {"file_name": path.name, "step": "start", "done": 0, "total": 0, "started": time.monotonic()}
        try:
            return _run(path)
        finally:
            now = None


def _run(path: Path) -> dict:
    """save.py prints one line for each bit of progress. Its last line is the result."""
    global now
    job = subprocess.Popen([sys.executable, "save.py", "--progress", str(path)], stdout=subprocess.PIPE, text=True)
    out_of_time = threading.Event()

    def stop() -> None:
        out_of_time.set()
        job.kill()

    timer = threading.Timer(MAX_SECONDS, stop)
    timer.start()
    result = None
    try:
        for line in job.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue  # a message from a library
            if "step" in message:
                now = {**now, **message}
            elif "ok" in message:
                result = message
        code = job.wait()
    finally:
        timer.cancel()
    if code == 0 and result:
        return result
    logging.error("%s stopped with code %s", path.name, code)
    if out_of_time.is_set():
        return {"ok": False, "message": "Reading the file took more than 30 minutes, so it was stopped."}
    if code == -9:
        return {"ok": False, "message": "The PC did not have enough memory to read this file."}
    return {"ok": False, "message": "The file could not be added because of a system error. See: docker compose logs ingest"}


def progress() -> dict:
    file = now
    if not file:
        return {}
    return {**{key: file[key] for key in ("file_name", "step", "done", "total")}, "seconds": round(time.monotonic() - file["started"])}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._send(progress())

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self._send(add(request["file_name"]))

    def _send(self, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass  # the page asks for the progress every second


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8100), Handler).serve_forever()
