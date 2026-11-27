"""Group generated incidents into Problem tickets for the Problem RCA agent.

Input  : generate_data/incident_data.csv  (500 incidents produced by
         generate_data/generated_data.py)
Output : tests/problem_rca/out/problems.csv
         tests/problem_rca/out/grouped_incidents.csv
         tests/problem_rca/out/grouping_report.json

Grouping is unsupervised. Each incident is represented by its affected CI,
short description, reported symptom and the resolver's technical-context
sentence, then clustered with TF-IDF + average-link agglomerative clustering.
The generator's original ``problem_id`` is used ONLY to score the grouping; it
is never used as a clustering feature.
"""

import csv
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np
from sklearn.cluster import AgglomerativeClustering
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import adjusted_rand_score

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "generate_data" / "incident_data.csv"
OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(parents=True, exist_ok=True)

# Cosine-distance cut selected by validation against the generator's ground
# truth (ARI = 1.0, 50 clusters of 10 at this value).
DISTANCE_THRESHOLD = 0.28

CAUSE_RE = re.compile(r"Technical context:\s*(.*?)\.\s*$")
WORKAROUND_RE = re.compile(r"Workaround:\s*(.*?)\.\s*$")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def load_incidents() -> list:
    with SRC.open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def technical_context(description: str) -> str:
    match = CAUSE_RE.search(description or "")
    return match.group(1).strip() if match else ""


def first_sentence(text: str) -> str:
    parts = [p.strip() for p in SENTENCE_RE.split(text or "") if p.strip()]
    return parts[0] if parts else ""


def second_sentence(text: str) -> str:
    parts = [p.strip() for p in SENTENCE_RE.split(text or "") if p.strip()]
    return parts[1] if len(parts) > 1 else ""


def feature_text(incident: dict) -> str:
    return " ".join(
        [
            incident.get("cmdb_ci", ""),
            incident.get("short_description", ""),
            technical_context(incident.get("description", "")),
        ]
    )


def cluster(incidents: list) -> list:
    matrix = TfidfVectorizer(
        ngram_range=(1, 2), stop_words="english", min_df=1
    ).fit_transform([feature_text(i) for i in incidents]).toarray()
    labels = AgglomerativeClustering(
        n_clusters=None,
        distance_threshold=DISTANCE_THRESHOLD,
        metric="cosine",
        linkage="average",
    ).fit_predict(matrix)
    return labels.tolist()


def dominant(counter: Counter) -> str:
    return counter.most_common(1)[0][0] if counter else ""


def build_problem(cluster_id: int, incidents: list) -> dict:
    service_counts = Counter(i["cmdb_ci"] for i in incidents)
    cause_counts = Counter(technical_context(i["description"]) for i in incidents)
    symptom_counts = Counter(first_sentence(i["description"]) for i in incidents)
    impact_counts = Counter(second_sentence(i["description"]) for i in incidents)
    state_counts = Counter(i["state"] for i in incidents)
    priority_counts = Counter(i["priority"] for i in incidents)
    category = Counter(i["subcategory"] for i in incidents).most_common(1)[0][0]

    service = dominant(service_counts)
    cause = dominant(cause_counts)
    opened = sorted(i["opened_at"] for i in incidents)

    unresolved_states = {"new", "in progress", "on hold", "assigned", "open"}
    unresolved = sum(
        n for state, n in state_counts.items() if state.lower() in unresolved_states
    )

    workarounds = Counter()
    for incident in incidents:
        match = WORKAROUND_RE.search(incident.get("close_notes", "") or "")
        if match:
            workarounds[match.group(1).strip()] += 1
    workaround = dominant(workarounds)

    problem_number = f"PRB2{cluster_id:06d}"
    change_number = f"CHG2{cluster_id:06d}"
    involved = ", ".join(i["number"] for i in sorted(incidents, key=lambda x: x["opened_at"]))

    symptom_text = "; ".join(f"{s} ({n})" for s, n in symptom_counts.most_common(4))
    impact_text = "; ".join(f"{s} ({n})" for s, n in impact_counts.most_common(3))
    state_text = ", ".join(f"{s} ({n})" for s, n in state_counts.most_common())
    priority_text = ", ".join(f"P{p} ({n})" for p, n in sorted(priority_counts.items()))

    description = (
        f"Problem ticket raised for {service}. Scope: {len(incidents)} linked "
        f"incidents opened between {opened[0]} and {opened[-1]}. "
        f"Recurring symptoms across the incident set: {symptom_text}. "
        f"Business impact reported by the linked incidents: {impact_text}. "
        f"Common technical context captured by the resolver on these incidents: "
        f"{cause}. Priority mix: {priority_text}. State mix: {state_text}; "
        f"{unresolved} incident(s) remain unresolved. "
        f"Linked incident numbers: {involved}. "
        f"Related change under review: {change_number}."
    )

    return {
        "sys_id": f"sys_{problem_number}",
        "number": problem_number,
        "short_description": f"{service}: {cause}",
        "description": description,
        "state": "Open" if unresolved else "Resolved",
        "priority": min(incidents, key=lambda i: int(i["priority"]))["priority"],
        "impact": dominant(Counter(i["impact"] for i in incidents)),
        "urgency": dominant(Counter(i["urgency"] for i in incidents)),
        "category": category,
        "subcategory": service,
        "cmdb_ci": service,
        "assignment_group": dominant(Counter(i["assignment_group"] for i in incidents)),
        "assigned_to": dominant(Counter(i["assigned_to"] for i in incidents)),
        "opened_at": opened[0],
        "symptoms": symptom_text,
        "root_cause_category": category,
        "root_cause": cause,
        "business_impact": dominant(impact_counts),
        "affected_services": service,
        "workaround": workaround,
        "permanent_fix": "",
        "known_error": "true" if workaround else "false",
        "change_required": "true",
        "related_change": change_number,
        # Test-only bookkeeping.
        "cluster_id": cluster_id,
        "incident_count": len(incidents),
        "unresolved_count": unresolved,
        "ground_truth_problem_ids": "|".join(
            sorted(set(i["problem_id"] for i in incidents))
        ),
    }


def build_change_record(problem: dict) -> dict:
    """A change record whose relevance varies by root-cause class.

    Config/deployment causes get a change that is plausible to investigate;
    capacity causes get a sizing change; everything else gets a benign change
    so the agent must decide the change is NOT the cause.
    """
    cause = problem["root_cause"].lower()
    deployment_markers = (
        "config", "probe", "threshold", "routing", "autoscal", "feature flag",
        "signing", "partition", "schema", "release", "deployment",
    )
    capacity_markers = ("memory", "capacity", "consumer capacity", "index")
    if any(marker in cause for marker in deployment_markers):
        summary = (
            f"Configuration/deployment change applied to {problem['cmdb_ci']} "
            f"during the incident window: next application release and "
            f"associated service settings rolled out."
        )
        outcome = "Change completed successfully; no rollback performed."
    elif any(marker in cause for marker in capacity_markers):
        summary = (
            f"Infrastructure capacity change on {problem['cmdb_ci']} "
            f"(resource limits / pool sizing adjusted)."
        )
        outcome = "Change completed; capacity rebalanced."
    else:
        summary = (
            f"Routine documentation and monitoring-threshold update for "
            f"{problem['cmdb_ci']}."
        )
        outcome = "Change completed with no service impact expected."
    return {
        "ticket_number": problem["related_change"],
        "content": (
            f"Change {problem['related_change']} | CI: {problem['cmdb_ci']} | "
            f"Type: Normal | Planned window: {problem['opened_at']} | "
            f"Summary: {summary} | Implementation outcome: {outcome} | "
            f"Risk: Moderate | Assignment group: {problem['assignment_group']}"
        ),
    }


def main() -> None:
    incidents = load_incidents()
    labels = cluster(incidents)

    groups = {}
    for incident, label in zip(incidents, labels):
        groups.setdefault(label, []).append(incident)

    # Stable problem numbering, largest groups first.
    ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]), min(i["opened_at"] for i in kv[1])))

    problems = []
    incident_rows = []
    cluster_truth = []
    for index, (_, members) in enumerate(ordered, start=1):
        problem = build_problem(index, members)
        problems.append(problem)
        for incident in members:
            row = dict(incident)
            row["problem_id"] = problem["number"]
            row["problem_sys_id"] = problem["sys_id"]
            incident_rows.append(row)
            cluster_truth.append((problem["number"], incident["problem_id"]))

    predicted = [p for p, _ in cluster_truth]
    truth = [t for _, t in cluster_truth]
    ari = adjusted_rand_score(truth, predicted)
    sizes = Counter(problem["incident_count"] for problem in problems)
    pure = all("|" not in problem["ground_truth_problem_ids"] for problem in problems)

    with (OUT / "problems.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(problems[0].keys()))
        writer.writeheader()
        writer.writerows(problems)

    with (OUT / "grouped_incidents.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(incident_rows[0].keys()))
        writer.writeheader()
        writer.writerows(incident_rows)

    report = {
        "incidents": len(incidents),
        "problems": len(problems),
        "distance_threshold": DISTANCE_THRESHOLD,
        "cluster_size_distribution": dict(sizes),
        "adjusted_rand_score_vs_generator_truth": round(float(ari), 4),
        "all_clusters_pure_vs_generator_truth": pure,
        "sample_problem": {
            "number": problems[0]["number"],
            "short_description": problems[0]["short_description"],
            "linked_incidents": problems[0]["incident_count"],
            "description": problems[0]["description"],
        },
    }
    (OUT / "grouping_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    changes = [build_change_record(problem) for problem in problems]
    with (OUT / "changes.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["ticket_number", "content"])
        writer.writeheader()
        writer.writerows(changes)

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
