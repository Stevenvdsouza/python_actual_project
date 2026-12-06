"""Tests for grievance submission, queueing, and lifecycle."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from govt_portal.exceptions import (
    InvalidStatusTransitionError,
    RecordNotFoundError,
    ValidationError,
)
from govt_portal.grievances import GrievanceManager
from govt_portal.models import Citizen, Grievance
from govt_portal.storage import (
    CitizenRepository,
    GrievanceRepository,
    TextLog,
)


@pytest.fixture
def citizen() -> Citizen:
    return Citizen(
        citizen_id="CIT00012345",
        name="Asha Patel",
        age=30,
        gender="Female",
        annual_income=250000,
        state="Maharashtra",
        category="OBC",
        occupation="Teacher",
        phone="9876543210",
        email="asha@example.in",
    )


@pytest.fixture
def repos(tmp_path, citizen):
    citizen_repo = CitizenRepository(tmp_path / "citizens.csv")
    citizen_repo.add(citizen)
    grievance_repo = GrievanceRepository(tmp_path / "grievances.json")
    log = TextLog(tmp_path / "activity_log.txt")
    return grievance_repo, citizen_repo, log, tmp_path


@pytest.fixture
def manager(repos):
    grievance_repo, citizen_repo, log, _ = repos
    return GrievanceManager(grievance_repo, citizen_repo, log)


def _submit(manager, description, priority=None):
    return manager.submit(
        "CIT00012345",
        "Health",
        "Service",
        description,
        priority=priority,
    )


def test_keyword_priority_suggestions(manager):
    assert _submit(manager, "Emergency medical support needed").priority == "Critical"
    assert _submit(manager, "No water at home").priority == "Critical"
    assert _submit(manager, "My application is delayed").priority == "High"
    assert _submit(manager, "Suggestion for service improvement").priority == "Low"
    assert _submit(manager, "Please review my case").priority == "Medium"


def test_queue_processes_priority_then_fifo_among_equals(manager):
    low_first = _submit(manager, "Suggestion about service")
    high_first = _submit(manager, "Delayed service")
    high_second = _submit(manager, "Not received")
    critical = _submit(manager, "Emergency")

    assert [item.reference for item in manager.peek_queue(10)] == [
        critical.reference,
        high_first.reference,
        high_second.reference,
        low_first.reference,
    ]
    assert manager.queue_counts() == {
        "Critical": 1,
        "High": 2,
        "Medium": 0,
        "Low": 1,
    }

    assert manager.next_grievance().reference == critical.reference
    assert manager.next_grievance().reference == high_first.reference
    assert manager.next_grievance().reference == high_second.reference
    assert [item.reference for item in manager.peek_queue(10)] == [
        low_first.reference
    ]


def test_peek_does_not_pop_and_limit_is_respected(manager):
    first = _submit(manager, "General concern", "Medium")
    second = _submit(manager, "Another concern", "Medium")
    assert [item.reference for item in manager.peek_queue(1)] == [first.reference]
    assert [item.reference for item in manager.peek_queue(10)] == [
        first.reference,
        second.reference,
    ]


def test_status_flow_resolution_and_closure_are_logged(manager, repos):
    grievance = _submit(manager, "Water supply issue", "High")
    with pytest.raises(InvalidStatusTransitionError):
        manager.resolve(grievance.reference, "Resolved")
    with pytest.raises(InvalidStatusTransitionError):
        manager.close(grievance.reference)

    processing = manager.next_grievance()
    assert processing is not None
    assert processing.status == "In Progress"
    resolved = manager.resolve(grievance.reference, "Service restored.")
    assert resolved.status == "Resolved"
    assert resolved.resolved_at is not None
    assert resolved.resolution_note == "Service restored."
    closed = manager.close(grievance.reference)
    assert closed.status == "Closed"
    assert manager.queue_counts() == {
        "Critical": 0,
        "High": 0,
        "Medium": 0,
        "Low": 0,
    }

    log_path = repos[3] / "activity_log.txt"
    log_text = log_path.read_text(encoding="utf-8")
    assert "submitted" in log_text
    assert "In Progress" in log_text
    assert "resolved" in log_text
    assert "closed" in log_text


def test_escalate_overdue_moves_open_item_up_one_priority(manager, repos):
    grievance = _submit(manager, "Regular service concern", "Low")
    aged = replace(
        grievance,
        created_at=(date.today() - timedelta(days=10)).isoformat(),
    )
    repos[0].update(grievance.reference, aged)
    manager = GrievanceManager(repos[0], repos[1], repos[2])

    escalated = manager.escalate_overdue(days=7)
    assert len(escalated) == 1
    assert escalated[0].priority == "Medium"
    assert manager.peek_queue(1)[0].priority == "Medium"

    escalated_again = manager.escalate_overdue(days=7)
    assert escalated_again[0].priority == "High"


def test_escalation_does_not_demote_or_escalate_non_open(manager, repos):
    critical = _submit(manager, "Fire emergency", "Critical")
    in_progress = _submit(manager, "Older issue", "Low")
    aged_critical = replace(
        critical, created_at=(date.today() - timedelta(days=20)).isoformat()
    )
    aged_in_progress = replace(
        in_progress, created_at=(date.today() - timedelta(days=20)).isoformat()
    )
    repos[0].update(critical.reference, aged_critical)
    repos[0].update(in_progress.reference, aged_in_progress)
    manager = GrievanceManager(repos[0], repos[1], repos[2])
    processing = manager.next_grievance()
    assert processing is not None
    assert processing.reference == critical.reference
    escalated = manager.escalate_overdue(days=7)
    assert len(escalated) == 1
    assert escalated[0].reference == in_progress.reference
    assert escalated[0].priority == "Medium"


def test_queues_are_rebuilt_from_open_storage_records(repos):
    grievance_repo, citizen_repo, log, _ = repos
    first = grievance_repo.add(
        Grievance(
            citizen_id="CIT00012345",
            department="Health",
            category="Water",
            description="First",
            priority="High",
            status="Open",
        )
    )
    second = grievance_repo.add(
        Grievance(
            citizen_id="CIT00012345",
            department="Health",
            category="Water",
            description="Second",
            priority="High",
            status="Open",
        )
    )
    closed = grievance_repo.add(
        Grievance(
            citizen_id="CIT00012345",
            department="Health",
            category="Water",
            description="Already in progress",
            priority="Critical",
            status="In Progress",
        )
    )

    manager = GrievanceManager(grievance_repo, citizen_repo, log)
    assert [item.reference for item in manager.peek_queue(10)] == [
        first.reference,
        second.reference,
    ]
    assert list(manager.intake_queue) == [first.reference, second.reference]
    assert closed.reference in manager.index


def test_invalid_citizen_and_department_are_rejected(manager):
    with pytest.raises(RecordNotFoundError):
        manager.submit("CIT99999999", "Health", "Service", "General concern")
    with pytest.raises(ValidationError, match="Department"):
        manager.submit("CIT00012345", "Housing", "Service", "General concern")


def test_invalid_priority_and_bad_status_order_are_rejected(manager):
    with pytest.raises(ValidationError, match="Priority"):
        _submit(manager, "General concern", "Urgent")
    with pytest.raises(RecordNotFoundError):
        manager.resolve("GRV-2026-999999", "No record")


def test_next_returns_none_for_empty_queue_and_zero_limit_is_empty(manager):
    assert manager.next_grievance() is None
    assert manager.peek_queue(0) == []
