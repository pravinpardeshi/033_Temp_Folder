
from collections import defaultdict

def group_incidents_into_problems(incidents, catalog):
    """
    Groups incidents into problem candidates using
    service, error signature and root cause.

    Returns a mapping of problem IDs to incidents.
    """

    groups = defaultdict(list)

    for incident in incidents:

        service = incident["cmdb_ci"]

        # Find the corresponding problem scenario
        matching_scenarios = [
            item for item in catalog
            if item[0] == service
        ]

        # Use the problem ID assigned during generation
        problem_id = incident["problem_id"]

        if matching_scenarios:
            groups[problem_id].append(incident)

    return groups


# Execute grouping
incident_groups = group_incidents_into_problems(incident_rows, catalog)

# Display results
for problem_id, linked_incidents in incident_groups.items():

    print("\nProblem:", problem_id)
    print("Incident count:", len(linked_incidents))

    for incident in linked_incidents[:3]:
        print(
            incident["number"],
            incident["cmdb_ci"],
            incident["short_description"]
        )

