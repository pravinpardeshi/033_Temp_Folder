# Workflow-First Architecture: Why This Solution Does Not Need Autonomous Agents

**Status:** Decision record for the team
**Audience:** Engineering, architecture review, and stakeholders
**Decision:** Deterministic orchestration over autonomous agents, because intents are
well-defined; autonomy reserved for exploratory RCA.

---

## 1. TL;DR

Our solution serves a **well-defined set of intents** (incident Q&A, change-quality
assessment, risk assessment, monitoring summaries). For well-defined intents, a
**deterministic workflow** is the correct design — not a compromise.

Autonomous agents exist to solve one problem: **deciding at runtime what to do next
when the path is not known in advance.** Our paths *are* known. Adding autonomy would
buy us nothing and cost us predictability, testability, security surface, and money.

**A highly deterministic solution does not need autonomous agents. The current
solution is the right fit.**

> "Agentic" is not the same as "autonomous." This system is an **agentic workflow**:
> LLMs reason and generate *inside* bounded, code-defined steps, with persistent memory
> and controlled data access. It is not a set of autonomous agents that invent their own
> plans — and that is deliberate.

---

## 2. Two different things

| Concept | What it means | Do we use it? |
| --- | --- | --- |
| **Agentic workflow** | LLM reasoning inside steps whose sequence is defined in code | **Yes** |
| **Autonomous agent** | An LLM decides its own steps and tool calls at runtime | **No, by design** |

Both can legitimately be called "agentic AI." Only the second is *autonomous*.

---

## 3. Why a deterministic workflow is the right fit here

A workflow gives us properties we can defend in design review, in security review, and
under load:

- **Determinism** — same class of input follows the same path; behavior is reproducible.
- **Bounded action space** — every database query and external call is explicit. A
  reviewer can enumerate the entire action surface. The model cannot reach a tool we
  did not wire in.
- **Predictable latency and cost** — a fixed number of LLM calls per request, which makes
  capacity planning for 50–100 concurrent users tractable.
- **Auditability** — "why did it do X?" has a code answer, not a transcript-archaeology answer.
- **Testability** — we test components and routing directly; there is no emergent
  behavior to chase.
- **Security** — least-privilege, explicit tool access, no open-ended execution.

Autonomy buys exactly one capability: *runtime path selection*. When the "what to do
next" is already encoded, paying nondeterminism, latency multipliers, evaluation burden,
and a larger attack surface for a capability we do not need is a poor trade — and it
looks worse, not better, in an architecture review.

---

## 4. How this maps to our components

| Component | Nature | Correct pattern |
| --- | --- | --- |
| SNOW Q&A (`snow_agent`) | Fixed RAG pipeline: embed → retrieve → rerank → answer | Workflow |
| Change QA (`change_qa_agent`) | Fetch record → single LLM assessment | Workflow |
| Risk assessment (`/riskassessment`) | Deterministic proxy to external service | Workflow |
| Monitoring digest (`monitoring_agent`) | Pure formatting of metrics; no LLM call | Tool / report, not an agent |
| Routing (`orchestrator`) | Explicit alias → agent dispatch | Deterministic router |

Each intent is known and stable, so each is expressed as a workflow. This is intentional,
not a shortcut.

---

## 5. When autonomy *would* be justified

Autonomy earns its cost when the **sequence** is not knowable up front, even inside a
defined domain. The usual triggers:

1. **Exploratory tasks** — e.g. root-cause analysis: "find the root cause" requires an
   unknown number of queries, hypothesis → check → backtrack.
2. **Large or evolving tool sets** — where tool selection is genuinely model work.
3. **Failure recovery** — where the correct retry differs by failure mode.
4. **Open-ended or ambiguous input** — where intent→step mapping is only reliably
   model-decidable.
5. **Long-horizon tasks** — where mid-course replanning is required.

These are about **varying the path**, not varying the domain. They do not apply to our
core chat, change-QA, or risk flows.

**RCA is the one place** where semi-autonomy may be justified in the future. It is
currently out of scope (not registered) and, if enabled, should be scoped explicitly
rather than allowing autonomy to leak into the rest of the system.

---

## 6. Decision

> **Deterministic orchestration over autonomous agents, because intents are
> well-defined; autonomy reserved for exploratory RCA.**

### Options considered

1. **Autonomous multi-agent system (rejected)** — model-driven planning and tool
   selection. Rejected: no well-defined problem requires it; adds nondeterminism, cost,
   eval burden, and a larger security surface.
2. **Deterministic multi-agent workflow (adopted)** — fixed routing, fixed pipelines,
   LLM reasoning inside bounded steps, persistent memory. Fits every current intent.
3. **Hybrid, scoped autonomy (future)** — deterministic by default; introduce autonomy
   only for exploratory RCA if and when it is enabled.

### Consequences

- **Positive:** predictable cost/latency, testable behavior, auditable tool use,
  defensible security posture, simpler capacity planning.
- **Trade-off:** the system cannot handle genuinely open-ended, multi-step exploratory
  goals — accepted, since none are in scope.
- **Guardrail:** any proposal to add autonomy must name the open-ended problem it solves
  and the eval/security controls that go with it.

### Revisit triggers

Re-open this decision only if:

- RCA (or a new capability) cannot be expressed as a bounded pipeline, or
- The tool/action set grows large enough that static routing becomes unwieldy, or
- Requirements shift to open-ended investigation rather than defined queries.

---

## 7. One-line summary for the team

Well-defined intents → deterministic workflows. Autonomy is a cost we pay only when the
path itself is unknown. Today it is known, so the current solution is the correct fit.
