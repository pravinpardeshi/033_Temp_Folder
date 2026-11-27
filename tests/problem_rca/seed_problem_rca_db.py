"""Seed a local PostgreSQL/pgvector database for the Problem RCA agent tools.

Creates the tables the agent expects (incident_data, problem_data, change_data)
and populates incident_data with Bedrock Titan embeddings so that
``search_similar_incidents`` and ``get_change_record`` work end-to-end.
"""

import csv
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import boto3
import psycopg2

OUT = Path(__file__).resolve().parent / "out"

DB = {
    "host": os.getenv("TEST_DB_HOST", "localhost"),
    "port": int(os.getenv("TEST_DB_PORT", "5432")),
    "dbname": os.getenv("TEST_DB_NAME", "problem_rca_test"),
    "user": os.getenv("TEST_DB_USER", "postgres"),
}
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL_ID", "amazon.titan-embed-text-v2:0")

client = boto3.client("bedrock-runtime", region_name=AWS_REGION)


def embed(text: str) -> list:
    response = client.invoke_model(
        modelId=EMBED_MODEL,
        body=json.dumps(
            {"inputText": text[:8000], "dimensions": 1024, "normalize": True}
        ),
    )
    return json.loads(response["body"].read())["embedding"]


def vector_literal(values: list) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in values) + "]"


def read_csv(name: str) -> list:
    with (OUT / name).open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def main() -> None:
    incidents = read_csv("grouped_incidents.csv")
    problems = read_csv("problems.csv")
    changes = read_csv("changes.csv")

    incident_content = [
        (
            f"Incident {i['number']}: {i['short_description']}. "
            f"CI: {i['cmdb_ci']}. State: {i['state']}. Priority: {i['priority']}. "
            f"{i['description']} "
            f"Resolution notes: {i.get('close_notes', '') or 'none'}"
        )
        for i in incidents
    ]
    problem_content = [
        f"Problem {p['number']}: {p['short_description']}. {p['description']}"
        for p in problems
    ]

    print(f"Embedding {len(incident_content)} incidents and {len(problem_content)} problems...")
    with ThreadPoolExecutor(max_workers=8) as pool:
        incident_vectors = list(pool.map(embed, incident_content))
        problem_vectors = list(pool.map(embed, problem_content))
    print("Embeddings complete.")

    conn = psycopg2.connect(**DB)
    try:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute("DROP TABLE IF EXISTS incident_data;")
            cur.execute("DROP TABLE IF EXISTS problem_data;")
            cur.execute("DROP TABLE IF EXISTS change_data;")
            cur.execute(
                """CREATE TABLE incident_data (
                       ticket_number VARCHAR(50) PRIMARY KEY,
                       content TEXT,
                       embedding VECTOR(1024),
                       metadata JSONB,
                       is_closed BOOLEAN DEFAULT TRUE)"""
            )
            cur.execute(
                """CREATE TABLE problem_data (
                       ticket_number VARCHAR(50) PRIMARY KEY,
                       content TEXT,
                       embedding VECTOR(1024),
                       metadata JSONB,
                       is_closed BOOLEAN DEFAULT TRUE)"""
            )
            cur.execute(
                """CREATE TABLE change_data (
                       ticket_number VARCHAR(50) PRIMARY KEY,
                       content TEXT)"""
            )
            cur.execute(
                "CREATE INDEX incident_embedding_idx ON incident_data "
                "USING hnsw (embedding vector_cosine_ops);"
            )

            for incident, content, vector in zip(incidents, incident_content, incident_vectors):
                metadata = {
                    "cmdb_ci": incident["cmdb_ci"],
                    "category": incident["subcategory"],
                    "priority": incident["priority"],
                    "state": incident["state"],
                    "resolution": incident.get("close_notes", ""),
                    "problem_id": incident["problem_id"],
                }
                cur.execute(
                    "INSERT INTO incident_data "
                    "(ticket_number, content, embedding, metadata, is_closed) "
                    "VALUES (%s, %s, %s::vector, %s, %s)",
                    (
                        incident["number"],
                        content,
                        vector_literal(vector),
                        json.dumps(metadata),
                        incident["state"].lower() in {"resolved", "closed"},
                    ),
                )

            for problem, content, vector in zip(problems, problem_content, problem_vectors):
                metadata = {
                    "cmdb_ci": problem["cmdb_ci"],
                    "category": problem["category"],
                    "root_cause": problem["root_cause"],
                    "workaround": problem["workaround"],
                    "permanent_fix": problem["permanent_fix"],
                }
                cur.execute(
                    "INSERT INTO problem_data "
                    "(ticket_number, content, embedding, metadata, is_closed) "
                    "VALUES (%s, %s, %s::vector, %s, %s)",
                    (
                        problem["number"],
                        content,
                        vector_literal(vector),
                        json.dumps(metadata),
                        problem["state"].lower() in {"resolved", "closed"},
                    ),
                )

            for change in changes:
                cur.execute(
                    "INSERT INTO change_data (ticket_number, content) VALUES (%s, %s)",
                    (change["ticket_number"], change["content"]),
                )
        conn.commit()
        with conn.cursor() as cur:
            for table in ("incident_data", "problem_data", "change_data"):
                cur.execute(f"SELECT count(*) FROM {table}")
                print(f"{table}: {cur.fetchone()[0]} rows")
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
