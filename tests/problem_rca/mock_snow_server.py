"""Minimal mock of the ServiceNOW Table API used by ProblemRCAAgent.

Only the two read paths the agent needs are implemented:

    GET /api/now/table/problem?sysparm_query=number=<PRB...>
    GET /api/now/table/incident?sysparm_query=problem_id=<sys_id>^ORDERBYopened_at

The mock reads the grouped data produced by build_problem_tickets.py so the
agent's real snow_client can be exercised unchanged.
"""

import csv
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out"


def load_dataset() -> tuple:
    with (OUT / "problems.csv").open(encoding="utf-8") as fh:
        problems = list(csv.DictReader(fh))
    with (OUT / "grouped_incidents.csv").open(encoding="utf-8-sig") as fh:
        incidents = list(csv.DictReader(fh))

    by_number = {p["number"]: p for p in problems}
    for incident in incidents:
        incident["problem_id"] = incident["problem_sys_id"]
        incident["problem_number"] = next(
            (p["number"] for p in problems if p["sys_id"] == incident["problem_sys_id"]),
            incident.get("problem_id", ""),
        )
    return problems, incidents


class _Handler(BaseHTTPRequestHandler):
    problems: list = []
    incidents: list = []
    log_path: Path = OUT / "snow_requests.log"

    def log_message(self, *_args):  # keep test output quiet
        return

    def do_GET(self):  # noqa: N802 - required by BaseHTTPRequestHandler
        parsed = urllib.parse.urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        if len(parts) < 4 or parts[:3] != ["api", "now", "table"]:
            self._send(404, {"error": "not found"})
            return

        table = parts[3]
        params = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        query = params.get("sysparm_query", "")
        limit = int(params.get("sysparm_limit", "200") or 200)

        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"{self.path}\n")

        if table == "problem":
            rows = self._problem_rows(query, limit)
        elif table == "incident":
            rows = self._incident_rows(query, limit)
        else:
            rows = []

        self._send(200, {"result": rows})

    def _problem_rows(self, query, limit):
        clauses = [c for c in query.split("^") if c]
        rows = list(self.problems)
        for clause in clauses:
            if clause.startswith("number="):
                wanted = clause.split("=", 1)[1]
                rows = [r for r in rows if r["number"] == wanted]
        return rows[:limit]

    def _incident_rows(self, query, limit):
        clauses = [c for c in query.split("^") if c]
        rows = list(self.incidents)
        for clause in clauses:
            if clause.startswith("problem_id.number="):
                wanted = clause.split("=", 1)[1]
                rows = [r for r in rows if r["problem_number"] == wanted]
            elif clause.startswith("problem_id="):
                wanted = clause.split("=", 1)[1]
                rows = [r for r in rows if r["problem_id"] == wanted]
        if "ORDERBYopened_at" in clauses:
            rows.sort(key=lambda r: r.get("opened_at", ""))
        return rows[:limit]

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start(port: int = 0) -> tuple:
    problems, incidents = load_dataset()
    _Handler.problems = problems
    _Handler.incidents = incidents
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


if __name__ == "__main__":
    srv, actual_port = start(8099)
    print(f"Mock ServiceNOW listening on http://127.0.0.1:{actual_port}")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
