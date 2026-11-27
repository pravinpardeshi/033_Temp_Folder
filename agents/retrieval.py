"""Shared pgvector + full-text hybrid retrieval.

Any agent that needs "find similar closed incidents" uses this module instead
of re-implementing the SQL. Vector similarity and PostgreSQL full-text search
are fused with reciprocal rank fusion and optionally reranked with the Bedrock
Rerank API.

All functions take an open psycopg2 connection so the caller controls the
connection lifecycle (typically one connection per invocation).
"""

import json

from psycopg2 import sql

from .reranker import BedrockReranker, reciprocal_rank_fusion
from config import settings


def get_embedding(client, text: str, model_id: str | None = None) -> list:
    """Embed text with the configured Bedrock embedding model."""
    body = json.dumps({"inputText": text})
    response = client.invoke_model(
        modelId=model_id or settings.EMBEDDING_MODEL_ID,
        body=body,
    )
    return json.loads(response.get("body").read()).get("embedding")


def vector_candidates(conn, table: str, query_vector: list, limit: int) -> list:
    """Nearest neighbours by cosine distance (pgvector)."""
    vector_literal = "[" + ",".join(str(v) for v in query_vector) + "]"
    query = sql.SQL(
        "SELECT content FROM {table} ORDER BY embedding <=> %s::vector LIMIT %s"
    ).format(table=sql.Identifier(table))
    with conn.cursor() as cur:
        cur.execute(query, (vector_literal, limit))
        return [str(row[0]) for row in cur.fetchall()]


def keyword_candidates(conn, table: str, query_text: str, limit: int) -> list:
    """Lexical matches using PostgreSQL full-text search."""
    query = sql.SQL(
        "SELECT content FROM {table} "
        "WHERE to_tsvector('english', content) @@ plainto_tsquery('english', %s) "
        "ORDER BY ts_rank_cd(to_tsvector('english', content), "
        "plainto_tsquery('english', %s)) DESC "
        "LIMIT %s"
    ).format(table=sql.Identifier(table))
    with conn.cursor() as cur:
        cur.execute(query, (query_text, query_text, limit))
        return [str(row[0]) for row in cur.fetchall()]


def service_candidates(conn, table: str, service: str, limit: int) -> list:
    """Incidents mentioning a service, application, or component."""
    query = sql.SQL(
        "SELECT content FROM {table} WHERE content ILIKE %s LIMIT %s"
    ).format(table=sql.Identifier(table))
    with conn.cursor() as cur:
        cur.execute(query, (f"%{service}%", limit))
        return [str(row[0]) for row in cur.fetchall()]


def hybrid_search(
    conn,
    client,
    table: str,
    query: str,
    limit: int,
    reranker: BedrockReranker | None = None,
) -> list:
    """Vector + keyword candidates fused with RRF, then reranked."""
    reranker = reranker or BedrockReranker()
    candidate_k = max(limit, settings.HYBRID_CANDIDATE_K)

    query_vector = get_embedding(client, query)
    vector_docs = vector_candidates(conn, table, query_vector, candidate_k)

    keyword_docs = []
    if settings.HYBRID_SEARCH_ENABLED:
        try:
            keyword_docs = keyword_candidates(conn, table, query, candidate_k)
        except Exception:
            keyword_docs = []

    if keyword_docs:
        candidates = reciprocal_rank_fusion(
            [vector_docs, keyword_docs], k=settings.RRF_K
        )
    else:
        candidates = vector_docs

    return reranker.rerank(query, candidates, limit)
