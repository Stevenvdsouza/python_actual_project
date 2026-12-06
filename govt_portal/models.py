"""Dataclasses representing portal records.

Dates and timestamps are stored as ISO 8601 strings so CSV and JSON files
remain straightforward to inspect and edit.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


def _today() -> str:
    return date.today().isoformat()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Citizen:
    """A citizen profile registered with the portal."""

    citizen_id: str
    name: str
    age: int
    gender: str
    annual_income: float
    state: str
    category: str
    occupation: str
    phone: str
    email: str
    registered_on: str = field(default_factory=_today)


@dataclass
class Scheme:
    """A government scheme and its eligibility criteria."""

    scheme_id: str
    name: str
    department: str
    description: str
    benefits: str
    deadline: str
    active: bool
    criteria: dict[str, Any]


@dataclass
class Application:
    """A citizen's application for a government scheme."""

    reference: str = ""
    citizen_id: str = ""
    scheme_id: str = ""
    status: str = "Submitted"
    submitted_on: str = field(default_factory=_today)
    updated_on: str = field(default_factory=_today)
    remarks: str = ""


@dataclass
class Grievance:
    """A public grievance submitted by a citizen."""

    reference: str = ""
    citizen_id: str = ""
    department: str = ""
    category: str = ""
    description: str = ""
    priority: str = "Medium"
    status: str = "Open"
    created_at: str = field(default_factory=_now)
    resolved_at: str | None = None
    resolution_note: str = ""
