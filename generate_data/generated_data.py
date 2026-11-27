
import csv
import random
from datetime import datetime, timedelta

random.seed(42)
NOW = datetime(2026, 11, 19, 12, 0, 0)

# 50 diverse microservices problem scenarios:
# service, problem statement, root cause, workaround, permanent fix, category

catalog = [
("API Gateway","Intermittent HTTP 504 errors during peak traffic","Gateway timeout configuration is too restrictive","Increase timeout temporarily","Optimize downstream request handling","Performance"),
("API Gateway","Incorrect routing after service discovery updates","Stale routing configuration","Restart affected gateway pods","Implement dynamic routing refresh","Configuration"),
("API Gateway","Rate-limiting rules block legitimate requests","Incorrect rate-limit thresholds","Temporarily increase rate limits","Implement adaptive rate limiting","Configuration"),
("Authentication Service","JWT token validation failures","Inconsistent signing key synchronization","Refresh signing keys","Centralize signing key rotation","Security"),
("Authentication Service","OAuth token refresh intermittently fails","Identity provider connection instability","Retry token refresh requests","Implement resilient token refresh handling","Integration"),
("Authentication Service","Login latency caused by identity provider delays","Slow external identity provider responses","Enable temporary authentication fallback","Optimize identity provider integration","Performance"),
("User Profile Service","Profile updates are not persisted consistently","Transaction handling failure","Retry failed updates","Implement reliable transaction management","Data Integrity"),
("User Profile Service","Duplicate user records created during concurrent requests","Missing idempotency controls","Remove duplicate records after validation","Implement unique constraints and idempotency","Data Integrity"),
("User Profile Service","Slow profile retrieval due to inefficient database queries","Missing database indexes","Increase application capacity","Optimize queries and add indexes","Performance"),
("Order Management Service","Orders remain stuck in processing state","Failed asynchronous event processing","Reprocess pending orders","Implement event recovery and monitoring","Messaging"),
("Order Management Service","Duplicate orders generated after client retries","Missing idempotency validation","Identify duplicate orders","Implement idempotent order creation","Application"),
("Order Management Service","Order status inconsistent across downstream services","Eventual consistency synchronization failure","Trigger order reconciliation","Implement reliable event synchronization","Data Integrity"),
("Payment Service","Payment authorization requests time out","Payment provider response latency","Retry using controlled backoff","Implement circuit breaker and timeout policies","Integration"),
("Payment Service","Duplicate payment capture events","Duplicate event consumption","Reconcile affected transactions","Implement idempotent payment processing","Data Integrity"),
("Payment Service","Payment reconciliation mismatch","Delayed settlement event processing","Run reconciliation manually","Implement automated reconciliation controls","Data Integrity"),
("Payment Service","Third-party payment provider certificate expiration","Expired integration certificate","Renew certificate","Implement certificate expiration monitoring","Security"),
("Inventory Service","Inventory quantities become inconsistent","Concurrent inventory updates","Trigger inventory reconciliation","Implement atomic inventory updates","Data Integrity"),
("Inventory Service","Stock reservation events processed out of order","Message ordering configuration issue","Replay affected reservation events","Implement ordered event processing","Messaging"),
("Inventory Service","Inventory synchronization lag during bulk updates","Insufficient event consumer capacity","Scale consumer instances","Implement adaptive consumer scaling","Performance"),
("Notification Service","Email notifications delayed by queue backlog","Notification queue consumer bottleneck","Increase consumer capacity","Optimize asynchronous notification processing","Messaging"),
("Notification Service","SMS delivery failures due to provider throttling","External SMS provider rate limits","Reduce outbound request frequency","Implement provider-aware throttling","Integration"),
("Notification Service","Duplicate notifications sent after retry execution","Retry mechanism lacks duplicate detection","Disable repeated retry for affected messages","Implement notification idempotency","Application"),
("Database Service","Connection pool exhaustion","Unclosed database connections","Recycle affected application connections","Implement connection leak detection","Database"),
("Database Service","Slow queries caused by missing indexes","Inefficient query execution plans","Optimize critical queries","Create appropriate database indexes","Performance"),
("Database Service","Database replication lag","High replication workload","Reduce non-critical database workload","Optimize replication throughput","Database"),
("Database Service","Deadlocks during concurrent order updates","Inconsistent transaction locking order","Retry failed transactions","Standardize transaction locking strategy","Database"),
("Redis Cache","Cache eviction rate unexpectedly increases","Insufficient cache memory allocation","Increase cache memory temporarily","Optimize TTL and memory allocation","Performance"),
("Redis Cache","Cache invalidation does not propagate across instances","Cache invalidation event delivery failure","Clear affected cache entries","Implement reliable invalidation events","Data Integrity"),
("Redis Cache","Redis cluster failover causes temporary unavailability","Cluster failover configuration issue","Restore healthy cluster nodes","Improve failover configuration and monitoring","Availability"),
("Message Queue","Consumer lag increases significantly","Consumer processing throughput is insufficient","Scale message consumers","Implement adaptive consumer scaling","Messaging"),
("Message Queue","Messages repeatedly enter dead-letter queues","Unprocessable messages caused by schema mismatch","Correct affected messages and replay","Implement schema validation and compatibility","Messaging"),
("Message Queue","Event ordering is inconsistent","Partitioning strategy does not preserve ordering","Replay affected events","Redesign event partitioning strategy","Messaging"),
("Kubernetes Platform","Pods repeatedly restart due to failed health checks","Incorrect liveness probe configuration","Adjust probe thresholds","Tune readiness and liveness probes","Platform"),
("Kubernetes Platform","Container memory limits cause OOMKilled events","Memory limits below workload requirements","Increase memory allocation","Optimize memory consumption and resource limits","Capacity"),
("Kubernetes Platform","Horizontal pod autoscaling fails to respond to traffic","Incorrect autoscaling metrics configuration","Scale replicas manually","Correct autoscaling metrics and thresholds","Platform"),
("Kubernetes Platform","Service-to-service DNS resolution failures","Cluster DNS instability","Restart affected DNS workloads","Improve DNS availability and monitoring","Network"),
("Search Service","Search indexing jobs fail intermittently","Indexing worker resource exhaustion","Restart indexing jobs","Optimize indexing workload processing","Performance"),
("Search Service","Search results contain stale records","Index synchronization delay","Trigger manual reindexing","Implement incremental index synchronization","Data Integrity"),
("Reporting Service","Report generation jobs exceed execution timeout","Large report queries exceed execution limits","Split large report jobs","Implement asynchronous report generation","Performance"),
("Reporting Service","Incorrect aggregation results from duplicate events","Duplicate event processing","Recalculate affected reports","Implement deduplication in aggregation pipeline","Data Integrity"),
("Configuration Service","Configuration changes are not propagated","Configuration refresh event failure","Restart affected service instances","Implement configuration refresh acknowledgements","Configuration"),
("Configuration Service","Incorrect feature flag values across environments","Environment configuration drift","Correct feature flag values","Implement centralized configuration governance","Configuration"),
("Logging Platform","Distributed trace correlation IDs are missing","Trace context propagation failure","Enable temporary correlation logging","Standardize trace context propagation","Observability"),
("Monitoring Platform","Application metrics are not reported consistently","Metrics exporter configuration failure","Restart affected exporters","Implement exporter health monitoring","Observability"),
("Service Discovery","Stale service endpoints cause connection failures","Service registration cleanup failure","Refresh service registrations","Implement endpoint health validation","Network"),
("External Integration","Third-party API rate limits disrupt processing","External provider request quotas exceeded","Reduce request frequency","Implement adaptive throttling and backoff","Integration"),
("File Storage Service","Uploaded files fail checksum validation","Incomplete upload or transfer corruption","Retry affected uploads","Implement transfer integrity verification","Storage"),
("File Storage Service","Object storage requests intermittently return 503","Object storage provider availability issue","Retry failed storage requests","Implement resilient storage access","Integration"),
("Scheduler Service","Scheduled jobs execute multiple times","Multiple scheduler instances acquire the same job","Disable duplicate executions","Implement distributed job locking","Application"),
("Scheduler Service","Background jobs are skipped after worker restarts","Job state persistence failure","Manually requeue missed jobs","Implement durable job state tracking","Availability")
]

groups = [
    "Application Support L1",
    "Microservices L2 Support",
    "Platform Engineering",
    "Database Administration",
    "DevOps SRE",
    "Network Operations",
    "Payments Support",
    "Integration Support"
]

locations = ["Toronto", "New York", "London", "Singapore", "Frankfurt", "Sydney"]
users = [f"user{i:03d}" for i in range(1, 51)]

symptoms = [
    "Requests intermittently return HTTP 500 errors.",
    "Application response time exceeds the expected threshold.",
    "Monitoring reports repeated service health check failures.",
    "Background processing jobs remain in pending state.",
    "Application logs show repeated timeout exceptions.",
    "Users report intermittent failures during transactions.",
    "Message processing latency is increasing.",
    "Service availability is degraded during peak traffic.",
    "Downstream dependencies are responding slowly.",
    "Automated monitoring has detected recurring failures."
]

impacts = [
    "Customer checkout operations are affected.",
    "Internal business users experience delays.",
    "A subset of customers cannot complete transactions.",
    "Downstream services experience processing delays.",
    "Business reporting is temporarily unavailable.",
    "Customer notifications are delayed.",
    "Service reliability is reduced."
]

problem_rows = []
incident_rows = []


# Generate 50 problem records

for i, item in enumerate(catalog):
    service, statement, cause, workaround, fix, category = item

    problem_number = f"PRB{1000000+i:07d}"
    created = NOW - timedelta(days=random.randint(15, 300))

    state = random.choice([
        "Open", "Work in Progress", "Known Error",
        "Resolved", "Closed"
    ])

    problem_rows.append({
        "number": problem_number,
        "short_description": statement,
        "description": (
            f"Recurring production issue affecting {service}. "
            f"Investigation identified {cause.lower()}. "
            f"The issue affects service reliability and requires "
            f"permanent corrective action."
        ),
        "state": state,
        "priority": random.choice([1, 2, 2, 3]),
        "impact": random.choice([1, 2, 3]),
        "urgency": random.choice([1, 2, 3]),
        "category": category,
        "subcategory": service,
        "cmdb_ci": service,
        "assignment_group": random.choice(groups),
        "assigned_to": random.choice(users),
        "opened_at": created.strftime("%Y-%m-%d %H:%M:%S"),
        "symptoms": statement,
        "root_cause_category": category,
        "root_cause": cause,
        "business_impact": random.choice(impacts),
        "affected_services": service,
        "workaround": workaround,
        "permanent_fix": fix,
        "known_error": random.choice(["true", "false"]),
        "change_required": random.choice(["true", "false"]),
        "related_change": f"CHG{1000000+i:07d}"
    })


# Generate 500 incidents, 10 per problem

for i in range(500):
    problem_index = i // 10
    problem = problem_rows[problem_index]

    service, statement, cause, workaround, fix, category = (
        catalog[problem_index]
    )

    incident_number = f"INC{1000000+i:07d}"
    created = NOW - timedelta(days=random.randint(0, 180))

    priority = random.choices(
        [1, 2, 3, 4],
        weights=[5, 20, 45, 30]
    )[0]

    state = random.choices(
        ["New", "In Progress", "On Hold", "Resolved", "Closed"],
        weights=[10, 20, 10, 35, 25]
    )[0]

    resolved = (
        created + timedelta(hours=random.randint(1, 120))
        if state in ["Resolved", "Closed"]
        else None
    )

    description = (
        f"{random.choice(symptoms)} "
        f"{random.choice(impacts)} "
        f"Investigation indicates a potential relationship "
        f"with problem {problem['number']}. "
        f"Affected component: {service}. "
        f"Technical context: {cause}."
    )

    incident_rows.append({
        "number": incident_number,
        "short_description": random.choice([
            f"{service} - Production issue",
            f"{service} - Service degradation",
            f"{service} - Intermittent failure",
            f"{service} - Performance issue",
            f"{service} - Availability alert",
            f"{service} - Recurring application error"
        ]),
        "description": description,
        "state": state,
        "active": str(state not in ["Resolved", "Closed"]).lower(),
        "impact": random.choice([1, 2, 2, 3]),
        "urgency": random.choice([1, 2, 2, 3]),
        "priority": priority,
        "category": "Software",
        "subcategory": category,
        "business_service": "Digital Commerce Platform",
        "cmdb_ci": service,
        "assignment_group": random.choice(groups),
        "assigned_to": random.choice(users),
        "caller_id": f"employee{random.randint(1, 200):03d}",
        "opened_at": created.strftime("%Y-%m-%d %H:%M:%S"),
        "contact_type": random.choice([
            "Monitoring", "Phone", "Email", "Self-service"
        ]),
        "location": random.choice(locations),
        "problem_id": problem["number"],
        "parent": "",
        "close_code": (
            random.choice([
                "Solved (Work Around)",
                "Solved (Permanently)",
                "Closed/Resolved by Caller"
            ]) if resolved else ""
        ),
        "close_notes": (
            f"Service restored. Technical issue tracked under "
            f"{problem['number']}. Workaround: {workaround}."
            if resolved else ""
        ),
        "resolved_at": (
            resolved.strftime("%Y-%m-%d %H:%M:%S")
            if resolved else ""
        ),
        "sla_breached": str(
            priority == 1 or random.random() < 0.15
        ).lower(),
        "reassignment_count": random.randint(0, 4),
        "reopen_count": random.randint(0, 2)
    })

    
    
def export_csv(filename, rows):
    with open(
        filename,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=rows[0].keys()
        )
        writer.writeheader()
        writer.writerows(rows)


export_csv("problem_data.csv", problem_rows)
export_csv("incident_data.csv", incident_rows)

# Validate record counts and relationships

assert len(problem_rows) == 50
assert len(incident_rows) == 500

for problem in problem_rows:
    linked_incidents = [
        inc for inc in incident_rows
        if inc["problem_id"] == problem["number"]
    ]
    assert len(linked_incidents) == 10

print("\nDATA GENERATION SUCCESSFUL")
print("--------------------------------")
print("Unique problems:", len(problem_rows))
print("Incidents:", len(incident_rows))
print("Unique problem statements:", len(set(
    p["short_description"] for p in problem_rows
)))
print("Incidents per problem: 10")
print("\nGenerated files:")
print("1. problem_data.csv")
print("2. incident_data.csv")
print("--------------------------------")

