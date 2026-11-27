"""Root cause analysis agent with *bounded* semi-autonomy.

Why semi-autonomous (and not fully autonomous)
-----------------------------------------------
"Find the root cause of a new incident" is the one intent whose *sequence* is
not knowable in advance: sometimes the vector store already holds near-identical
closed incidents, sometimes the new incident is caused by a fresh deployment and
has no historical precedent at all. A fixed pipeline under-serves the first case
and over-claims in the second.

The design keeps everything else deterministic and bounds the autonomy:

    Stage 1 (deterministic, always runs)
        embed incident -> hybrid retrieval (vector + keyword, RRF) -> rerank
        -> seed evidence

    Stage 2 (bounded, model-directed)
        The LLM may request *more* evidence through a small, fixed tool set.
        Hard caps: RCA_MAX_STEPS LLM turns and RCA_MAX_TOOL_CALLS tool calls.

    Stage 3 (deterministic)
        A final synthesis turn with NO tools produces the structured RCA.

The result is an agent that can vary its *path* while the *domain*, the action
space, and the cost envelope stay fixed and reviewable. See ``workflow_agent.md``
for the architecture rationale.
"""

import asyncio
import json
import re

import boto3
import psycopg2
from psycopg2 import sql

import monitoring
from .base import BaseAgent
from .reranker import BedrockReranker, reciprocal_rank_fusion
from config import settings

CHANGE_NUMBER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

RCA_SYSTEM_PROMPT = (
    "You are a senior ServiceNOW root cause analysis (RCA) expert.\n\n"
    "You are given a new incident and a seed set of similar closed incidents "
    "retrieved from the incident knowledge base. Your job is to determine "
    "whether the history explains this incident, and if so, the most likely "
    "root cause.\n\n"
    "You have a small, fixed set of tools for gathering additional evidence. "
    "Use them only when they would change your conclusion, for example:\n"
    "  - search_incidents to broaden, narrow, or rephrase retrieval,\n"
    "  - search_incidents_by_service to check recurring issues for a service,\n"
    "  - get_change_record to test a \"recent change / new deployment\" hypothesis.\n"
    "Do not repeat a search you have already run. Respect the tool budget.\n\n"
    "CRITICAL - the incident may have NO historical precedent (for example a "
    "brand-new code deployment). Never invent a root cause that the evidence "
    "does not support. When the history does not match, say so plainly.\n\n"
    "Produce a structured RCA with these sections:\n"
    "1. Incident summary - restate the new incident in one or two sentences.\n"
    "2. Evidence sufficiency - one of:\n"
    "   - \"Historical match\" - the closed incidents clearly explain this, or\n"
    "   - \"Partial match\" - some history is relevant but incomplete, or\n"
    "   - \"No historical precedent\" - the corpus does not explain this incident.\n"
    "3. Most likely root cause - the single most probable cause, with a confidence "
    "level (High / Medium / Low) and a one-line justification. If there is no "
    "historical precedent, state the leading hypothesis and label it unconfirmed.\n"
    "4. Supporting evidence - cite the incident identifiers or details from the "
    "context that support the conclusion. Say \"none\" when there are none.\n"
    "5. Alternative causes - other plausible causes, ranked, and why they are less "
    "likely.\n"
    "6. Recommended next steps - concrete diagnostics or remediation. For a novel "
    "cause, name the specific telemetry, deployment records, or logs needed to "
    "confirm it.\n\n"
    "Ground every finding in the retrieved context. If evidence is insufficient, "
    "say exactly what additional data would resolve it."
)

RCA_TOOL_CONFIG = {
    "tools": [
        {
            "toolSpec": {
                "name": "search_incidents",
                "description": (
                    "Hybrid (semantic + keyword) search over closed incidents. "
                    "Use to broaden, narrow, or rephrase the evidence search."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Search text describing the symptom or service.",
                            },
                            "limit": {
                                "type": "integer",
                                "description": "Maximum results, 1-10.",
                                "minimum": 1,
                                "maximum": 10,
                            },
                        },
                        "required": ["query"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "search_incidents_by_service",
                "description": (
                    "Find closed incidents mentioning a specific service, "
                    "application, or component. Use for recurring-issue checks."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "service": {
                                "type": "string",
                                "description": "Service, application, or component name.",
                            },
                            "limit": {
                                "type": "integer",
                                "description": "Maximum results, 1-10.",
                                "minimum": 1,
                                "maximum": 10,
                            },
                        },
                        "required": ["service"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "get_change_record",
                "description": (
                    "Look up a ServiceNOW change record by change number. Use to "
                    "test whether a recent change or deployment caused the incident."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "change_number": {
                                "type": "string",
                                "description": "Change number, e.g. CHG0030001.",
                            }
                        },
                        "required": ["change_number"],
                    }
                },
            }
        },
    ]
}


class _RunContext:
    """Per-invocation state.

    The agent instance is shared across concurrent requests, so no per-request
    state (connection, counters) may live on ``self``. One context is created
    per invocation and used only inside that invocation's worker thread.
    """

    def __init__(self) -> None:
        self.conn = None
        self.tool_calls = 0
        self.steps = 0


class RCAAgent(BaseAgent):
    """Semi-autonomous RCA agent over closed-incident history."""

    def __init__(self):
        self.table_name = settings.rca_table
        self.top_k = settings.RCA_TOP_K
        self.max_tokens = settings.RCA_MAX_TOKENS
        self.model_id = settings.RCA_MODEL_ID or settings.LLM_MODEL_ID
        self.max_steps = max(1, settings.RCA_MAX_STEPS)
        self.max_tool_calls = max(0, settings.RCA_MAX_TOOL_CALLS)
        self.evidence_max_chars = max(200, settings.RCA_EVIDENCE_MAX_CHARS)
        self.reranker = BedrockReranker()
        self.bedrock_runtime = boto3.client("bedrock-runtime", region_name=settings.AWS_REGION,)
        self.rds_client = boto3.client("rds", region_name=settings.AWS_REGION,)

    # ------------------------------------------------------------------
    # Database access (one connection per invocation)
    # ------------------------------------------------------------------
    def _get_conn(self, ctx: _RunContext):
        if ctx.conn is not None:
            return ctx.conn
        token = self.rds_client.generate_db_auth_token(
            DBHostname=settings.DB_HOST,
            Port=settings.DB_PORT,
            DBUsername=settings.DB_USER,
            Region=settings.AWS_REGION,
        )
        ctx.conn = psycopg2.connect(
            host=settings.DB_HOST,
            port=settings.DB_PORT,
            user=settings.DB_USER,
            password=token,
            dbname=settings.DB_NAME,
            sslmode=settings.DB_SSLMODE,
            connect_timeout=settings.DB_CONNECT_TIMEOUT,
        )
        return ctx.conn

    def _vector_candidates(self, ctx: _RunContext, query_vector: list, limit: int) -> list:
        vector_literal = "[" + ",".join(str(v) for v in query_vector) + "]"
        query = sql.SQL(
            "SELECT content FROM {table} ORDER BY embedding <=> %s::vector LIMIT %s"
        ).format(table=sql.Identifier(self.table_name))
        with self._get_conn(ctx).cursor() as cur:
            cur.execute(query, (vector_literal, limit))
            return [str(row[0]) for row in cur.fetchall()]


    def _keyword_candidates(self, ctx: _RunContext, query_text: str, limit: int) -> list:
        query = sql.SQL(
            "SELECT content FROM {table} "
            "WHERE to_tsvector('english', content) @@ plainto_tsquery('english', %s) "
            "ORDER BY ts_rank_cd(to_tsvector('english', content), "
            "plainto_tsquery('english', %s)) DESC "
            "LIMIT %s"
        ).format(table=sql.Identifier(self.table_name))
        with self._get_conn(ctx).cursor() as cur:
            cur.execute(query, (query_text, query_text, limit))
            return [str(row[0]) for row in cur.fetchall()]


    def _service_candidates(self, ctx: _RunContext, service: str, limit: int) -> list:
        query = sql.SQL(
            "SELECT content FROM {table} WHERE content ILIKE %s LIMIT %s"
        ).format(table=sql.Identifier(self.table_name))
        with self._get_conn(ctx).cursor() as cur:
            cur.execute(query, (f"%{service}%", limit))
            return [str(row[0]) for row in cur.fetchall()]


    def _change_record(self, ctx: _RunContext, change_number: str) -> str:
        if not settings.CHANGE_TABLE_NAME:
            return ""
        query = sql.SQL(
            "SELECT content FROM {table} WHERE content ILIKE %s LIMIT 1"
        ).format(table=sql.Identifier(settings.CHANGE_TABLE_NAME))
        with self._get_conn(ctx).cursor() as cur:
            cur.execute(query, (f"%{change_number}%",))
            row = cur.fetchone()
            return str(row[0]) if row else ""

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------
    def _get_embedding(self, text: str) -> list:
        body = json.dumps({"inputText": text})
        response = self.bedrock_runtime.invoke_model(
            modelId=settings.EMBEDDING_MODEL_ID,
            body=body,
        )
        response_body = json.loads(response.get("body").read())
        return response_body.get("embedding")


    def _hybrid_search(self, ctx: _RunContext, query: str, limit: int) -> list:
        """Vector + keyword candidates fused with RRF, then reranked."""
        candidate_k = max(limit, settings.HYBRID_CANDIDATE_K)
        query_vector = self._get_embedding(query)
        vector_docs = self._vector_candidates(ctx, query_vector, candidate_k)

        keyword_docs = []
        if settings.HYBRID_SEARCH_ENABLED:
            try:
                keyword_docs = self._keyword_candidates(ctx, query, candidate_k)
            except Exception:
                keyword_docs = []

        if keyword_docs:
            candidates = reciprocal_rank_fusion([vector_docs, keyword_docs], k=settings.RRF_K)
        else:
            candidates = vector_docs


        return self.reranker.rerank(query, candidates, limit)

    # ------------------------------------------------------------------
    # Tool execution
    # ------------------------------------------------------------------
    def _execute_tool(self, name: str, args: dict, ctx: _RunContext) -> str:
        try:
            if name == "search_incidents":
                query = str(args.get("query") or "").strip()
                if not query:
                    return json.dumps({"error": "query is required"})
                limit = self._clamp(args.get("limit"), 1, 10, self.top_k)
                docs = self._hybrid_search(ctx, query, limit)
                return json.dumps(
                    {"query": query, "results": [self._clip(d) for d in docs]},
                    ensure_ascii=False,
                )

            if name == "search_incidents_by_service":
                service = str(args.get("service") or "").strip()
                if not service:
                    return json.dumps({"error": "service is required"})
                limit = self._clamp(args.get("limit"), 1, 10, self.top_k)
                docs = self._service_candidates(ctx, service, limit)
                return json.dumps(
                    {"service": service, "results": [self._clip(d) for d in docs]},
                    ensure_ascii=False,
                )

            if name == "get_change_record":
                change_number = str(args.get("change_number") or "").strip()
                if not CHANGE_NUMBER_PATTERN.match(change_number):
                    return json.dumps({"error": "invalid change_number"})
                if not settings.CHANGE_TABLE_NAME:
                    return json.dumps(
                        {"found": False, "note": "change records are not configured"}
                    )
                record = self._change_record(ctx, change_number)
                return json.dumps(
                    {"found": bool(record), "record": self._clip(record) if record else ""},
                    ensure_ascii=False,
                )

            return json.dumps({"error": f"unknown tool: {name}"})
        except Exception as exc:  # noqa: BLE001 - surfaced to the model as a tool error
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})

    # ------------------------------------------------------------------
    # Converse helpers
    # ------------------------------------------------------------------
    def _converse(self, messages: list, use_tools: bool) -> dict:
        kwargs = {
            "modelId": self.model_id,
            "system": [{"text": RCA_SYSTEM_PROMPT}],
            "messages": messages,
            "inferenceConfig": {
                "maxTokens": self.max_tokens,
                "temperature": settings.LLM_TEMPERATURE,
            },
        }
        if use_tools:
            kwargs["toolConfig"] = RCA_TOOL_CONFIG

        response = self.bedrock_runtime.converse(**kwargs)

        usage = response.get("usage") or {}
        monitoring.record_token_usage(
            model_id=self.model_id,
            input_tokens=usage.get("inputTokens", 0),
            output_tokens=usage.get("outputTokens", 0),
            agent_key="rca_agent",
            operation="converse",
        )
        return response


    @staticmethod
    def _text_of(message: dict) -> str:
        return "\n".join(
            block["text"] for block in message.get("content", []) if "text" in block
        ).strip()


    def _synthesize(self, messages: list) -> str:
        """Force a final tool-free answer from the evidence gathered so far."""
        final_messages = list(messages) + [
            {
                "role": "user",
                "content": [
                    {
                        "text": (
                            "Stop gathering evidence and produce the final RCA now, "
                            "using only the evidence above. Follow the required "
                            "markdown sections. If the history does not explain the "
                            "incident, state \"No historical precedent\" and name the "
                            "data needed to confirm the leading hypothesis."
                        )
                    }
                ],
            }
        ]
        response = self._converse(final_messages, use_tools=False)
        return self._text_of(response["output"]["message"])

    # ------------------------------------------------------------------
    # Main loop (runs in a worker thread)
    # ------------------------------------------------------------------
    def _run(self, prompt: str) -> str:
        ctx = _RunContext()
        try:
            seed_docs = self._hybrid_search(ctx, prompt, self.top_k)
        except Exception as exc:  # noqa: BLE001
            return f"Error retrieving incident history: {exc}"

        try:
            evidence = "\n\n---\n\n".join(self._clip(d) for d in seed_docs)
            if not evidence:
                evidence = "(no similar closed incidents were found in the corpus)"

            messages = [
                {
                    "role": "user",
                    "content": [
                        {
                            "text": (
                                "New incident to analyse:\n"
                                f"{prompt}\n\n"
                                "Seed evidence - similar closed incidents retrieved "
                                "from the knowledge base:\n"
                                f"{evidence}\n\n"
                                "Decide whether the history explains this incident. "
                                "You may gather more evidence with the available "
                                "tools, then produce the structured RCA."
                            )
                        }
                    ],
                }
            ]

            while ctx.steps < self.max_steps:
                ctx.steps += 1
                response = self._converse(messages, use_tools=True)
                message = response["output"]["message"]
                messages.append(message)

                tool_uses = [
                    block["toolUse"]
                    for block in message.get("content", [])
                    if "toolUse" in block
                ]
                if not tool_uses:
                    answer = self._text_of(message)
                    return answer or self._synthesize(messages)

                results = []
                for tool_use in tool_uses:
                    if ctx.tool_calls >= self.max_tool_calls:
                        results.append(
                            {
                                "toolResult": {
                                    "toolUseId": tool_use["toolUseId"],
                                    "content": [
                                        {
                                            "text": (
                                                "Tool budget exhausted. Do not "
                                                "request more tools; produce the "
                                                "final RCA with the evidence you have."
                                            )
                                        }
                                    ],
                                    "status": "error",
                                }
                            }
                        )
                        continue

                    ctx.tool_calls += 1
                    output = self._execute_tool(
                        tool_use.get("name", ""),
                        tool_use.get("input") or {},
                        ctx,
                    )
                    results.append(
                        {
                            "toolResult": {
                                "toolUseId": tool_use["toolUseId"],
                                "content": [{"text": output}],
                                "status": "success",
                            }
                        }
                    )
                messages.append({"role": "user", "content": results})

            return self._synthesize(messages)
        finally:
            if ctx.conn is not None:
                try:
                    ctx.conn.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Small helpers
    # ------------------------------------------------------------------

    def _clip(self, text: str) -> str:
        text = str(text or "").strip()
        if len(text) <= self.evidence_max_chars:
            return text
        return text[: self.evidence_max_chars] + " ...[truncated]"


    @staticmethod
    def _clamp(value, low: int, high: int, default: int) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return default
        return max(low, min(high, number))


    async def invoke(self, session_id: str, prompt: str, table_name: str | None = None,) -> str:
        """Run the semi-autonomous RCA in a worker thread.

        The loop is synchronous (boto3 + psycopg2), so it is offloaded to keep
        the event loop responsive, matching the other agents.
        """
        if not str(prompt or "").strip():
            return "Please provide the new incident description to analyse."
        return await asyncio.to_thread(self._run, str(prompt))
