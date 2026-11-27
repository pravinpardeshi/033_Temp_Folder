"""End-to-end test of agents/problem_rca_agent.py against the generated data.

Starts the mock ServiceNOW Table API, points the production agent at it and at
the local pgvector store, then runs ProblemRCAAgent.invoke() for several
problems. All agent code paths (problem lookup, incident-set aggregation, the
bounded Bedrock tool loop, and final synthesis) run unchanged except for
_get_conn, which is redirected from RDS IAM auth to the local test database.
"""

import asyncio
import csv
import json
import os
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "out"
sys.path.insert(0, str(REPO))

# ---- Configure the production modules before they are imported -------------
PORT_HOLDER = {}


def configure_env(port: int) -> None:
    os.environ.update(
        {
            "AWS_REGION": os.getenv("AWS_REGION", "us-east-1"),
            "SNOW_INSTANCE_URL": f"http://127.0.0.1:{port}",
            "SNOW_TOKEN": "test-token",
            "SNOW_PROBLEM_TABLE": "problem",
            "SNOW_INCIDENT_TABLE": "incident",
            "SNOW_PROBLEM_INCIDENT_FIELD": "problem_id",
            "SNOW_INCIDENT_LIMIT": "200",
            "RCA_MODEL_ID": os.getenv(
                "RCA_MODEL_ID", "us.amazon.nova-pro-v1:0"
            ),
            "RCA_TABLE_NAME": "incident_data",
            "CHANGE_TABLE_NAME": "change_data",
            "DB_HOST": os.getenv("TEST_DB_HOST", "localhost"),
            "DB_PORT": os.getenv("TEST_DB_PORT", "5432"),
            "DB_NAME": os.getenv("TEST_DB_NAME", "problem_rca_test"),
            "DB_USER": os.getenv("TEST_DB_USER", "postgres"),
            "DB_SSLMODE": "disable",
            "HYBRID_SEARCH_ENABLED": "true",
            "RERANK_ENABLED": os.getenv("TEST_RERANK_ENABLED", "false"),
            "PROBLEM_RCA_MAX_TOKENS": "2500",
            "PROBLEM_RCA_MAX_STEPS": "5",
            "PROBLEM_RCA_MAX_TOOL_CALLS": "6",
        }
    )


def add_noisy_problem(handler) -> None:
    """Add a deliberately mixed incident set that has no common cause."""
    rng = random.Random(7)
    by_number = {p["number"]: p for p in handler.problems}
    # One incident from eight different real problems/scenarios.
    picks = rng.sample(sorted(by_number), 8)
    chosen = []
    for problem_number in picks:
        incident = next(
            i for i in handler.incidents if i["problem_number"] == problem_number
        )
        clone = dict(incident)
        clone["problem_id"] = "sys_PRB2999999"
        clone["problem_number"] = "PRB2999999"
        chosen.append(clone)
    handler.incidents.extend(chosen)
    handler.problems.append(
        {
            "sys_id": "sys_PRB2999999",
            "number": "PRB2999999",
            "short_description": "Multiple services reporting intermittent errors",
            "description": (
                "Problem raised after several unrelated alerts. The linked "
                "incidents span different services and different symptoms; no "
                "common error signature or change has been confirmed. "
                "Linked incident numbers: "
                + ", ".join(i["number"] for i in chosen)
                + "."
            ),
            "state": "Open",
            "priority": "2",
            "impact": "2",
            "urgency": "2",
            "category": "Software",
            "subcategory": "Mixed",
            "cmdb_ci": "Multiple",
            "assignment_group": "DevOps SRE",
            "assigned_to": "user001",
            "opened_at": min(i["opened_at"] for i in chosen),
            "symptoms": "mixed",
            "root_cause_category": "",
            "root_cause": "",
            "business_impact": "",
            "affected_services": "Multiple",
            "workaround": "",
            "permanent_fix": "",
            "known_error": "false",
            "change_required": "false",
            "related_change": "",
            "cluster_id": "noise",
            "incident_count": str(len(chosen)),
            "unresolved_count": "",
            "ground_truth_problem_ids": "|".join(picks),
        }
    )


def install_local_db(agent_class) -> None:
    import psycopg2

    def _get_conn(self, ctx):
        if ctx.conn is None:
            ctx.conn = psycopg2.connect(
                host=os.environ["DB_HOST"],
                port=os.environ["DB_PORT"],
                user=os.environ["DB_USER"],
                dbname=os.environ["DB_NAME"],
                sslmode="disable",
            )
        return ctx.conn

    agent_class._get_conn = _get_conn


def main() -> None:
    import mock_snow_server

    server, port = mock_snow_server.start(0)
    configure_env(port)
    add_noisy_problem(mock_snow_server._Handler)

    from agents.problem_rca_agent import ProblemRCAAgent

    install_local_db(ProblemRCAAgent)

    tool_log = []
    original_tool = ProblemRCAAgent._execute_tool

    def logged_tool(self, name, args, ctx):
        output = original_tool(self, name, args, ctx)
        tool_log.append(
            {"tool": name, "args": args, "output": output[:1200]}
        )
        return output

    ProblemRCAAgent._execute_tool = logged_tool

    targets = [
        "PRB2000001",  # Database deadlocks
        "PRB2000020",  # API Gateway timeout misconfiguration
        "PRB2000011",  # Payment provider certificate expiry
        "PRB2999999",  # Noisy mixed set - expect insufficient evidence
    ]

    results = []
    try:
        for number in targets:
            tool_log.clear()
            agent = ProblemRCAAgent()
            print(f"\n===== Running Problem RCA for {number} =====")
            answer = asyncio.run(agent.invoke("test-session", number))
            results.append(
                {
                    "problem_number": number,
                    "tool_calls": list(tool_log),
                    "answer": answer,
                }
            )
            (OUT / f"rca_{number}.md").write_text(answer, encoding="utf-8")
            print(answer)
            print(f"--- tool calls: {[t['tool'] for t in tool_log]} ---")
    finally:
        server.shutdown()

    (OUT / "run_report.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nSaved {len(results)} RCA outputs to {OUT}")


if __name__ == "__main__":
    main()
