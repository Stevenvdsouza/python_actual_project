"""Grievance submission, queueing, processing, and resolution workflows."""

import heapq
import re
import threading
from collections import deque
from datetime import date, datetime
from typing import Protocol

from .exceptions import (
    InvalidStatusTransitionError,
    RecordNotFoundError,
    ValidationError,
)
from .models import Citizen, Grievance


class _RecordRepository(Protocol):
    """Repository operations needed to read citizen and grievance records."""

    def get(self, identifier: str) -> object: ...

    def list(self) -> list[object]: ...


class _GrievanceRepository(_RecordRepository, Protocol):
    """Repository operations needed to persist grievance changes."""

    def add(self, record: Grievance) -> Grievance: ...

    def update(self, identifier: str, **changes: str) -> Grievance: ...


class _ActivityLog(Protocol):
    """Append-only activity log interface."""

    def append(self, message: str) -> None: ...


class GrievanceManager:
    """Manage grievance state and the open-grievance processing queues."""

    DEPARTMENTS = frozenset(
        {
            "Health",
            "Education",
            "Water Supply",
            "Electricity",
            "Transport",
            "Social Welfare",
        }
    )
    PRIORITY_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    PRIORITY_LEVELS = ("Critical", "High", "Medium", "Low")

    _PRIORITY_KEYWORDS = (
        ("Critical", re.compile(r"\burgent\b|\bemergency\b|\bmedical\b|\bno\s+water\b|\bfire\b", re.IGNORECASE)),
        ("High", re.compile(r"\bdelayed?\b|\bnot\s+received\b|\bdenied\b", re.IGNORECASE)),
        ("Low", re.compile(r"\bsuggestion\b|\bfeedback\b", re.IGNORECASE)),
    )

    def __init__(
        self,
        grievance_repo: _GrievanceRepository,
        citizen_repo: _RecordRepository,
        log: _ActivityLog,
    ) -> None:
        self.grievance_repo = grievance_repo
        self.citizen_repo = citizen_repo
        self.log = log
        self.valid_departments = self.DEPARTMENTS
        self.intake_queue: deque[str] = deque()
        self.priority_queue: list[tuple[int, int, str]] = []
        self.index: dict[str, Grievance] = {}
        self._sequence = 0
        self._lock = threading.RLock()
        self._rebuild_queues()

    @classmethod
    def suggest_priority(cls, description: str) -> str:
        """Suggest priority from description keywords, or default to Medium."""
        for priority, pattern in cls._PRIORITY_KEYWORDS:
            if pattern.search(description):
                return priority
        return "Medium"

    def submit(
        self,
        citizen_id: str,
        department: str,
        category: str,
        description: str,
        priority: str | None = None,
    ) -> Grievance:
        """Validate and persist a new grievance, then enqueue it as Open."""
        with self._lock:
            citizen = self.citizen_repo.get(citizen_id)
            if not isinstance(citizen, Citizen):
                raise TypeError("Citizen repository returned an unexpected record.")
            if department not in self.valid_departments:
                raise ValidationError(
                    f"Department must be one of: {', '.join(sorted(self.valid_departments))}."
                )
            if priority is None:
                priority = self.suggest_priority(description)
            if priority not in self.PRIORITY_RANK:
                raise ValidationError(
                    "Priority must be Critical, High, Medium, or Low."
                )

            grievance = self.grievance_repo.add(
                Grievance(
                    citizen_id=citizen_id,
                    department=department,
                    category=category,
                    description=description,
                    priority=priority,
                    status="Open",
                )
            )
            self.index[grievance.reference] = grievance
            self._enqueue(grievance)
            self.log.append(
                f"Grievance {grievance.reference} submitted by {citizen_id} "
                f"to {department} with {priority} priority."
            )
            return grievance

    def next_grievance(self) -> Grievance | None:
        """Start work on and return the highest-priority open grievance."""
        with self._lock:
            while self.priority_queue:
                _, _, reference = heapq.heappop(self.priority_queue)
                grievance = self.index.get(reference)
                if grievance is None or grievance.status != "Open":
                    continue
                try:
                    updated = self.grievance_repo.update(
                        reference, status="In Progress"
                    )
                except Exception:
                    self._restore_open_queue(grievance)
                    raise
                self._remove_from_intake(reference)
                self.index[reference] = updated
                self.log.append(f"Grievance {reference} moved to In Progress.")
                return updated
            return None

    def peek_queue(self, limit: int) -> list[Grievance]:
        """Return the next grievances in processing order without removing them."""
        if limit < 0:
            raise ValueError("limit must not be negative.")
        with self._lock:
            ordered = sorted(self.priority_queue)
            result: list[Grievance] = []
            for _, _, reference in ordered:
                grievance = self.index.get(reference)
                if grievance is not None and grievance.status == "Open":
                    result.append(grievance)
                    if len(result) == limit:
                        break
            return result

    def queue_counts(self) -> dict[str, int]:
        """Return the number of open grievances at each priority."""
        with self._lock:
            counts = {priority: 0 for priority in self.PRIORITY_LEVELS}
            for grievance in self.index.values():
                if grievance.status == "Open":
                    counts[grievance.priority] += 1
            return counts

    def resolve(self, reference: str, note: str) -> Grievance:
        """Resolve an in-progress grievance and record its resolution note."""
        with self._lock:
            grievance = self._get_grievance(reference)
            if grievance.status != "In Progress":
                raise InvalidStatusTransitionError(
                    f"Cannot resolve a grievance with status {grievance.status!r}."
                )
            updated = self.grievance_repo.update(
                reference,
                status="Resolved",
                resolved_at=datetime.now().isoformat(timespec="seconds"),
                resolution_note=note,
            )
            self.index[reference] = updated
            self.log.append(f"Grievance {reference} resolved. Note: {note}")
            return updated

    def close(self, reference: str) -> Grievance:
        """Close a resolved grievance."""
        with self._lock:
            grievance = self._get_grievance(reference)
            if grievance.status != "Resolved":
                raise InvalidStatusTransitionError(
                    f"Cannot close a grievance with status {grievance.status!r}."
                )
            updated = self.grievance_repo.update(reference, status="Closed")
            self.index[reference] = updated
            self.log.append(f"Grievance {reference} closed.")
            return updated

    def escalate_overdue(self, days: int = 7) -> list[Grievance]:
        """Raise the priority of overdue open grievances by one level."""
        if days < 0:
            raise ValueError("days must not be negative.")
        today = date.today()
        escalated: list[Grievance] = []
        with self._lock:
            for grievance in list(self.index.values()):
                if grievance.status != "Open":
                    continue
                created_date = date.fromisoformat(grievance.created_at[:10])
                if (today - created_date).days <= days:
                    continue
                current_rank = self.PRIORITY_RANK[grievance.priority]
                if current_rank == 0:
                    continue
                next_priority = self.PRIORITY_LEVELS[current_rank - 1]
                updated = self.grievance_repo.update(
                    grievance.reference, priority=next_priority
                )
                self.index[grievance.reference] = updated
                self.log.append(
                    f"Grievance {grievance.reference} escalated from "
                    f"{grievance.priority} to {next_priority}."
                )
                escalated.append(updated)
            if escalated:
                self._rebuild_queues()
        return escalated

    def _get_grievance(self, reference: str) -> Grievance:
        grievance = self.index.get(reference)
        if grievance is not None:
            return grievance
        record = self.grievance_repo.get(reference)
        if not isinstance(record, Grievance):
            raise TypeError("Grievance repository returned an unexpected record.")
        self.index[reference] = record
        return record

    def _enqueue(self, grievance: Grievance) -> None:
        sequence = self._sequence
        self._sequence += 1
        self.intake_queue.append(grievance.reference)
        heapq.heappush(
            self.priority_queue,
            (
                self.PRIORITY_RANK[grievance.priority],
                sequence,
                grievance.reference,
            ),
        )

    def _rebuild_queues(self) -> None:
        """Reload records and queue Open grievances in repository order."""
        records = self.grievance_repo.list()
        if any(not isinstance(record, Grievance) for record in records):
            raise TypeError("Grievance repository returned an unexpected record.")
        self.index = {record.reference: record for record in records}
        self.intake_queue.clear()
        self.priority_queue.clear()
        self._sequence = 0
        for grievance in records:
            if grievance.status == "Open":
                self._enqueue(grievance)

    def _restore_open_queue(self, grievance: Grievance) -> None:
        """Restore a popped item if its status update fails."""
        sequence = self._sequence
        self._sequence += 1
        self.intake_queue.appendleft(grievance.reference)
        heapq.heappush(
            self.priority_queue,
            (
                self.PRIORITY_RANK[grievance.priority],
                sequence,
                grievance.reference,
            ),
        )

    def _remove_from_intake(self, reference: str) -> None:
        try:
            self.intake_queue.remove(reference)
        except ValueError:
            pass
