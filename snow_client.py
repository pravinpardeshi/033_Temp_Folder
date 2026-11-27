"""Read-only ServiceNOW Table API client for problem tickets.

Scope is deliberately narrow:

    problem   - resolve a problem number to its record
    incident  - fetch the incidents linked to that problem

No writes, no arbitrary paths, no free-form URLs. Authentication is either an
OAuth bearer token (``SNOW_TOKEN``) or Basic auth (``SNOW_USERNAME`` /
``SNOW_PASSWORD``). Credentials are never logged.

This module only *reads*; the agent decides what to do with the records.
"""

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from config import settings

NUMBER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class SnowError(Exception):
    """Raised when ServiceNOW is unreachable or returns an error."""


class SnowClient:
    """Minimal, bounded ServiceNOW Table API reader."""

    def __init__(self) -> None:
        self.instance_url = (settings.SNOW_INSTANCE_URL or "").rstrip("/")
        self.username = settings.SNOW_USERNAME or ""
        self.password = settings.SNOW_PASSWORD or ""
        self.token = settings.SNOW_TOKEN or ""
        self.timeout = max(1.0, float(settings.SNOW_TIMEOUT))
        self.problem_table = settings.SNOW_PROBLEM_TABLE or "problem"
        self.incident_table = settings.SNOW_INCIDENT_TABLE or "incident"
        self.problem_incident_field = (
            settings.SNOW_PROBLEM_INCIDENT_FIELD or "problem_id"
        )
        self.problem_fields = settings.SNOW_PROBLEM_FIELDS
        self.incident_fields = settings.SNOW_INCIDENT_FIELDS
        self.incident_limit = max(1, int(settings.SNOW_INCIDENT_LIMIT))

    @property
    def configured(self) -> bool:
        if not self.instance_url:
            return False
        return bool(self.token or (self.username and self.password))

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------

    def _auth_header(self) -> str:
        if self.token:
            return f"Bearer {self.token}"
        raw = f"{self.username}:{self.password}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    def _get(self, table: str, params: Dict[str, Any]) -> List[dict]:
        if not self.configured:
            raise SnowError(
                "ServiceNOW is not configured. Set SNOW_INSTANCE_URL and either "
                "SNOW_TOKEN or SNOW_USERNAME/SNOW_PASSWORD."
            )

        query = urllib.parse.urlencode(
            {key: str(value) for key, value in params.items() if value is not None}
        )
        url = f"{self.instance_url}/api/now/table/{table}?{query}"
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "Authorization": self._auth_header(),
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise SnowError(f"ServiceNOW returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise SnowError(f"ServiceNOW request failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise SnowError("ServiceNOW request timed out.") from exc

        try:
            payload = json.loads(body or "{}")
        except json.JSONDecodeError as exc:
            raise SnowError("ServiceNOW returned a non-JSON response.") from exc
        result = payload.get("result")
        return result if isinstance(result, list) else []

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def get_problem(self, problem_number: str) -> Optional[dict]:
        """Resolve a problem number (e.g. PRB0040001) to its record."""
        number = str(problem_number or "").strip()
        if not NUMBER_PATTERN.match(number):
            raise SnowError("Invalid problem number.")
        rows = self._get(
            self.problem_table,
            {
                "sysparm_query": f"number={number}",
                "sysparm_fields": self.problem_fields,
                "sysparm_display_value": "true",
                "sysparm_limit": 1,
            },
        )
        return rows[0] if rows else None

    def get_problem_incidents(self, problem: dict) -> List[dict]:
        """Fetch the incidents linked to a problem record."""
        sys_id = _display(problem.get("sys_id"))
        number = _display(problem.get("number"))
        if not sys_id and not number:
            return []

        if sys_id:
            clause = f"{self.problem_incident_field}={sys_id}"
        else:
            clause = f"{self.problem_incident_field}.number={number}"

        return self._get(
            self.incident_table,
            {
                "sysparm_query": f"{clause}^ORDERBYopened_at",
                "sysparm_fields": self.incident_fields,
                "sysparm_display_value": "true",
                "sysparm_limit": self.incident_limit,
            },
        )


def _display(value: Any) -> str:
    """Normalise a ServiceNOW display/value field to a plain string."""
    if isinstance(value, dict):
        return str(value.get("display_value") or value.get("value") or "").strip()
    return str(value or "").strip()


snow_client = SnowClient()
