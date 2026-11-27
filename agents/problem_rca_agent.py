"""Problem-ticket RCA agent.

A ServiceNOW *problem* is a collection of similar incidents. Root-causing a
problem therefore starts from the incident *set*, not from a single nearest
neighbour:

    Stage 1 (deterministic)
        problem number -> ServiceNOW problem record -> linked incidents

    Stage 2 (deterministic)
        aggregate the set: services, categories, states, time range, samples

    Stage 3 (bounded, model-directed)
        the LLM may check historical precedent in the vector store and pull a
        change record to test a "recent deployment" hypothesis. Hard caps apply.

    Stage 4 (deterministic)
        tool-free synthesis of the problem RCA.

The linkage comes from ServiceNOW, which is the system of record. If
ServiceNOW is not configured, the agent returns a clear configuration message
instead of guessing.
"""

import asyncio
import json
import re
from collections import Counter

import boto3
import psycopg2
from psycopg2 import sql

import monitoring
from . import retrieval
from .base import BaseAgent
from .reranker import BedrockReranker
from config import settings
from snow_client import SnowError, _display, snow_client

CHANGE_NUMBER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

PROBLEM_RCA_SYSTEM_PROMPT = (
    "You are a senior ServiceNOW problem management and root cause analysis "
    "(RCA) expert.\n\n"
    "You are given a problem ticket and the set of incidents linked to it in "
    "ServiceNOW. Your job is to determine the common underlying cause across "
    "the incident set, not to explain any single incident in isolation.\n\n"
    "Important discipline:\n"
    "- The linked incidents may include unrelated noise. Separate the dominant "
    "pattern from outliers.\n"
    "- Never invent a cause that the incident set does not support.\n"
    "- If the incidents do not share a plausible cause, say so.\n\n"
    "You have a small, fixed set of tools. Use them only when they would change "
    "your conclusion:\n"
    "- search_similar_incidents: check whether this class of incident (or "
    "problem) has been seen before in the historical knowledge base.\n"
    "- get_change_record: test whether a recent change or deployment in the "
    "problem window is a plausible cause.\n"
    "Do not repeat a search. Respect the tool budget.\n\n"
    "Produce a structured problem RCA with these sections:\n"
    "1. Problem summary - restate the problem and its incident set in 1-2 lines.\n"
    "2. Incident set overview - size, time range, dominant services and "
    "categories, and how many remain unresolved.\n"
    "3. Problem-level assessment - exactly one of:\n"
    "   - \"Confirmed common cause\" - the set clearly shares one cause,\n"
    "   - \"Probable common cause\" - a strong leading cause, some uncertainty,\n"
    "   - \"Insufficient evidence\" - the set does not support one cause,\n"
    "   - \"Likely novel cause\" - no historical precedent; a new deployment or "
    "change is the leading hypothesis.\n"
    "4. Most likely root cause - the single most probable common cause, with a "
    "confidence level (High / Medium / Low) and a one-line justification.\n"
    "5. Supporting evidence - cite incident numbers and the shared signals "
    "(same service, same error signature, same time window, same change).\n"
    "6. Alternative causes - other plausible causes, ranked, and why they are "
    "less likely.\n"
    "7. Recommended next steps - concrete diagnostics, remediation, and whether "
    "this should be promoted to a known error.\n\n"
    "Ground every finding in the problem record and incident set. If the set is "
    "insufficient, name the data needed to confirm the leading hypothesis."
)

PROBLEM_TOOL_CONFIG = {
    "tools": [
        {
            "toolSpec": {
                "name": "search_similar_incidents",
                "description": (
                    "Search the historical closed-incident knowledge base for "
                    "incidents matching a query. Use to check for prior "
                    "occurrences of this class of problem."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Symptom, error, service, or pattern to search.",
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
                "name": "get_change_record",
                "description": (
                    "Look up a ServiceNOW change record by change number. Use to "
                    "test whether a recent change or deployment caused the "
                    "incident pattern."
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
    def __init__(self) -> None:
        self.conn = None
        self.tool_calls = 0
        self.steps = 0


class ProblemRCAAgent(BaseAgent):
    """Root-cause analysis for a ServiceNOW problem ticket."""

    def __init__(self):
        self.table_name = settings.rca_table
        self.max_tokens = settings.PROBLEM_RCA_MAX_TOKENS
        self.max_steps = max(1, settings.PROBLEM_RCA_MAX_STEPS)
        self.max_tool_calls = max(0, settings.PROBLEM_RCA_MAX_TOOL_CALLS)
        self.sample_incidents = max(1, settings.PROBLEM_RCA_SAMPLE_INCIDENTS)
        self.evidence_max_chars = max(200, settings.PROBLEM_RCA_EVIDENCE_MAX_CHARS)
        self.model_id = settings.RCA_MODEL_ID or settings.LLM_MODEL_ID
        self.reranker = BedrockReranker()
        self.bedrock_runtime = boto3.client(
            "bedrock-runtime",
            region_name=settings.AWS_REGION,
        )
        self.rds_client = boto3.client(
            "rds",
            region_name=settings.AWS_REGION,
        )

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
    # Aggregation (deterministic)
    # ------------------------------------------------------------------

    def _aggregate(self, incidents: list) -> dict:
        services = Counter()
        categories = Counter()
        states = Counter()
        opened = []

        for incident in incidents:
            services[_display(incident.get("cmdb_ci")) or "(unassigned)"] += 1
            categories[_display(incident.get("category")) or "(uncategorised)"] += 1
            states[_display(incident.get("state")) or "(unknown)"] += 1
            when = _display(incident.get("opened_at"))
            if when:
                opened.append(when)

        unresolved_states = {"new", "in progress", "on hold", "assigned", "open"}
        unresolved = sum(
            count for state, count in states.items() if state.lower() in unresolved_states
        )

        return {
            "total": len(incidents),
            "services": services.most_common(8),
            "categories": categories.most_common(8),
            "states": states.most_common(8),
            "unresolved": unresolved,
            "earliest": min(opened) if opened else "",
            "latest": max(opened) if opened else "",
        }

    @staticmethod
    def _aggregate_markdown(aggregate: dict) -> str:
        lines = [
            f"- Linked incidents: {aggregate['total']}",
            f"- Time range: {aggregate['earliest'] or 'unknown'} → "
            f"{aggregate['latest'] or 'unknown'}",
            f"- Unresolved (by state): {aggregate['unresolved']}",
        ]
        if aggregate["services"]:
            lines.append(
                "- Top services: "
                + ", ".join(f"{name} ({n})" for name, n in aggregate["services"])
            )
        if aggregate["categories"]:
            lines.append(
                "- Categories: "
                + ", ".join(f"{name} ({n})" for name, n in aggregate["categories"])
            )
        if aggregate["states"]:
            lines.append(
                "- States: "
                + ", ".join(f"{name} ({n})" for name, n in aggregate["states"])
            )
        return "\n".join(lines)

    def _sample_lines(self, incidents: list) -> str:
        lines = []
        for incident in incidents[: self.sample_incidents]:
            number = _display(incident.get("number")) or "(no number)"
            short = _display(incident.get("short_description"))
            service = _display(incident.get("cmdb_ci")) or "-"
            state = _display(incident.get("state")) or "-"
            opened = _display(incident.get("opened_at")) or "-"
            lines.append(
                f"- {number} | {self._clip(short, 200)} | {service} | {state} | {opened}"
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Tool execution
    # ------------------------------------------------------------------

    def _execute_tool(self, name: str, args: dict, ctx: _RunContext) -> str:
        try:
            if name == "search_similar_incidents":
                query = str(args.get("query") or "").strip()
                if not query:
                    return json.dumps({"error": "query is required"})
                limit = self._clamp(args.get("limit"), 1, 10, 5)
                docs = retrieval.hybrid_search(
                    self._get_conn(ctx),
                    self.bedrock_runtime,
                    self.table_name,
                    query,
                    limit,
                    self.reranker,
                )
                return json.dumps(
                    {"query": query, "results": [self._clip(d) for d in docs]},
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
                    {
                        "found": bool(record),
                        "record": self._clip(record) if record else "",
                    },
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
            "system": [{"text": PROBLEM_RCA_SYSTEM_PROMPT}],
            "messages": messages,
            "inferenceConfig": {
                "maxTokens": self.max_tokens,
                "temperature": settings.LLM_TEMPERATURE,
            },
        }
        if use_tools:
            kwargs["toolConfig"] = PROBLEM_TOOL_CONFIG

        response = self.bedrock_runtime.converse(**kwargs)
        usage = response.get("usage") or {}
        monitoring.record_token_usage(
            model_id=self.model_id,
            input_tokens=usage.get("inputTokens", 0),
            output_tokens=usage.get("outputTokens", 0),
            agent_key="problem_rca_agent",
            operation="converse",
        )
        return response

    @staticmethod
    def _text_of(message: dict) -> str:
        return "\n".join(
            block["text"] for block in message.get("content", []) if "text" in block
        ).strip()

    def _synthesize(self, messages: list) -> str:
        final_messages = list(messages) + [
            {
                "role": "user",
                "content": [
                    {
                        "text": (
                            "Stop gathering evidence and produce the final problem "
                            "RCA now, using only the evidence above. Follow the "
                            "required markdown sections. If the incident set does "
                            "not support a common cause, state \"Insufficient "
                            "evidence\" or \"Likely novel cause\" and name the data "
                            "needed to confirm the leading hypothesis."
                        )
                    }
                ],
            }
        ]
        response = self._converse(final_messages, use_tools=False)
        return self._text_of(response["output"]["message"])

    # ------------------------------------------------------------------
    # Main flow (runs in a worker thread)
    # ------------------------------------------------------------------

    def _initial_message(self, problem: dict, incidents: list, aggregate: dict) -> str:
        fields = [
            ("Number", _display(problem.get("number"))),
            ("Short description", _display(problem.get("short_description"))),
            ("State", _display(problem.get("state"))),
            ("Priority", _display(problem.get("priority"))),
            ("Service", _display(problem.get("cmdb_ci"))),
            ("Category", _display(problem.get("category"))),
            ("Opened", _display(problem.get("opened_at"))),
            ("Known error", _display(problem.get("known_error"))),
        ]
        header = "\n".join(f"  {label}: {value or '-'}" for label, value in fields)
        description = self._clip(_display(problem.get("description")))
        if description:
            header += f"\n  Description: {description}"

        return (
            "Problem ticket from ServiceNOW:\n"
            f"{header}\n\n"
            "Incident set linked to this problem (from ServiceNOW):\n"
            f"{self._aggregate_markdown(aggregate)}\n\n"
            "Sample incidents (number | short description | service | state | opened):\n"
            f"{self._sample_lines(incidents) or '(no linked incidents found)'}\n\n"
            "Determine the common root cause across this incident set. You may "
            "check historical precedent or a change record with the available "
            "tools, then produce the structured problem RCA."
        )

    def _run(self, problem_number: str) -> str:
        if not snow_client.configured:
            return (
                "ServiceNOW is not configured, so the problem ticket cannot be "
                "retrieved. Set SNOW_INSTANCE_URL and either SNOW_TOKEN or "
                "SNOW_USERNAME/SNOW_PASSWORD."
            )

        try:
            problem = snow_client.get_problem(problem_number)
        except SnowError as exc:
            return f"Could not read problem {problem_number} from ServiceNOW: {exc}"

        if not problem:
            return (
                f"Problem {problem_number} was not found in ServiceNOW. "
                "Check the problem number and that the service account can read "
                "the problem table."
            )

        try:
            incidents = snow_client.get_problem_incidents(problem)
        except SnowError as exc:
            return f"Could not read incidents for {problem_number}: {exc}"

        aggregate = self._aggregate(incidents)
        if aggregate["total"] == 0:
            return (
                f"Problem {problem_number} has no linked incidents in ServiceNOW, "
                "so there is no incident set to analyse. Link incidents to the "
                "problem (or verify the configured link field) and retry."
            )

        ctx = _RunContext()
        try:
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"text": self._initial_message(problem, incidents, aggregate)}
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

    def _clip(self, text: str, limit: int | None = None) -> str:
        text = str(text or "").strip()
        limit = limit or self.evidence_max_chars
        if len(text) <= limit:
            return text
        return text[:limit] + " ...[truncated]"

    @staticmethod
    def _clamp(value, low: int, high: int, default: int) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return default
        return max(low, min(high, number))

    async def invoke(
        self,
        session_id: str,
        prompt: str,
        table_name: str | None = None,
    ) -> str:
        """Analyse a problem ticket; ``prompt`` is the problem number."""
        problem_number = str(prompt or "").strip()
        if not problem_number:
            return "Please provide a ServiceNOW problem number (e.g. PRB0040001)."
        return await asyncio.to_thread(self._run, problem_number)
