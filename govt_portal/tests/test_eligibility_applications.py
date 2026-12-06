"""Tests for scheme eligibility and application service workflows."""

from datetime import date, timedelta

import pytest

from govt_portal.applications import ApplicationService
from govt_portal.eligibility import check_eligibility, eligible_schemes_for
from govt_portal.exceptions import (
    DuplicateRecordError,
    InvalidStatusTransitionError,
    NotEligibleError,
    RecordNotFoundError,
    SchemeClosedError,
    ValidationError,
)
from govt_portal.models import Application, Citizen, Scheme
from govt_portal.storage import (
    ApplicationRepository,
    CitizenRepository,
    SchemeRepository,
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
def scheme() -> Scheme:
    return Scheme(
        scheme_id="SCH001",
        name="Community Support",
        department="Social Welfare",
        description="A support scheme.",
        benefits="Financial assistance.",
        deadline=(date.today() + timedelta(days=30)).isoformat(),
        active=True,
        criteria={
            "min_age": 18,
            "max_age": 60,
            "max_income": 500000,
            "genders": ["Female"],
            "states": ["Maharashtra", "Karnataka"],
            "categories": ["OBC", "SC"],
            "occupations": ["Teacher", "Farmer"],
        },
    )


@pytest.fixture
def service(tmp_path, citizen, scheme):
    citizen_repo = CitizenRepository(tmp_path / "citizens.csv")
    citizen_repo.add(citizen)
    scheme_repo = SchemeRepository(tmp_path / "schemes.json")
    scheme_repo.add(scheme)
    application_repo = ApplicationRepository(tmp_path / "applications.csv")
    log = TextLog(tmp_path / "activity_log.txt")
    return ApplicationService(citizen_repo, scheme_repo, application_repo, log)


def test_eligible_citizen_passes_each_criterion(citizen, scheme):
    result = check_eligibility(citizen, scheme)
    assert result.eligible is True
    assert len(result.passed) == 7
    assert result.failed == []
    assert eligible_schemes_for(citizen, [scheme]) == [scheme]


@pytest.mark.parametrize(
    ("field", "value", "failed_fragment"),
    [
        ("age", 17, "minimum age"),
        ("age", 61, "maximum age"),
        ("annual_income", 500001, "maximum"),
        ("gender", "Male", "gender"),
        ("state", "Gujarat", "state"),
        ("category", "General", "category"),
        ("occupation", "Driver", "occupation"),
    ],
)
def test_each_ineligible_condition_is_reported(
    citizen, scheme, field, value, failed_fragment
):
    result = check_eligibility(
        Citizen(**{**vars(citizen), field: value}), scheme
    )
    assert result.eligible is False
    assert result.failed
    assert failed_fragment in result.failed[0].lower()


def test_missing_criteria_are_skipped_and_states_all_is_supported(citizen):
    unrestricted = Scheme(
        scheme_id="SCH002",
        name="Open Scheme",
        department="Health",
        description="No restrictions.",
        benefits="General support.",
        deadline=(date.today() + timedelta(days=1)).isoformat(),
        active=True,
        criteria={"states": "All"},
    )
    result = check_eligibility(citizen, unrestricted)
    assert result.eligible is True
    assert result.failed == []
    assert result.passed == ["Citizens from all states are eligible."]


def test_apply_creates_application_and_logs_it(service, tmp_path):
    application = service.apply("CIT00012345", "SCH001")
    assert application.status == "Submitted"
    assert application.reference.startswith(f"APP-{date.today().year}-")
    assert "submitted" in (tmp_path / "activity_log.txt").read_text(
        encoding="utf-8"
    )
    assert service.get_by_reference(application.reference) == application
    assert service.applications_for_citizen("CIT00012345") == [application]


def test_apply_reports_missing_citizen_and_scheme(service):
    with pytest.raises(RecordNotFoundError):
        service.apply("CIT99999999", "SCH001")
    with pytest.raises(RecordNotFoundError):
        service.apply("CIT00012345", "SCH999")


@pytest.mark.parametrize("closed_by", ["inactive", "deadline"])
def test_apply_rejects_closed_scheme(service, scheme, closed_by):
    if closed_by == "inactive":
        updated_scheme = Scheme(**{**vars(scheme), "active": False})
    else:
        updated_scheme = Scheme(**{**vars(scheme), "deadline": "2000-01-01"})
    service.scheme_repo.update(scheme.scheme_id, updated_scheme)
    with pytest.raises(SchemeClosedError):
        service.apply("CIT00012345", "SCH001")


def test_apply_lists_failed_eligibility_reasons(service, citizen, scheme):
    service.citizen_repo.update(
        citizen.citizen_id, age=16, state="Gujarat", occupation="Driver"
    )
    with pytest.raises(NotEligibleError) as error:
        service.apply(citizen.citizen_id, scheme.scheme_id)
    assert "minimum age" in str(error.value)
    assert "eligible state" in str(error.value)
    assert "eligible occupation" in str(error.value)


def test_duplicate_non_rejected_application_is_rejected(service):
    first = service.apply("CIT00012345", "SCH001")
    with pytest.raises(DuplicateRecordError):
        service.apply("CIT00012345", "SCH001")

    service.application_repo.update(first.reference, status="Rejected")
    retry = service.apply("CIT00012345", "SCH001")
    assert retry.reference != first.reference


def test_status_flow_allows_review_then_approval_or_rejection(service):
    application = service.apply("CIT00012345", "SCH001")
    reviewed = service.update_status(
        application.reference, "Under Review", "Documents checked."
    )
    approved = service.update_status(
        application.reference, "Approved", "Eligibility confirmed."
    )
    assert reviewed.status == "Under Review"
    assert approved.status == "Approved"
    assert approved.remarks == "Eligibility confirmed."


@pytest.mark.parametrize(
    ("initial_status", "new_status"),
    [
        ("Submitted", "Approved"),
        ("Submitted", "Rejected"),
        ("Under Review", "Submitted"),
        ("Approved", "Rejected"),
        ("Rejected", "Under Review"),
    ],
)
def test_invalid_status_transitions_are_rejected(
    service, initial_status, new_status
):
    application = service.apply("CIT00012345", "SCH001")
    if initial_status != "Submitted":
        service.application_repo.update(application.reference, status=initial_status)
    with pytest.raises(InvalidStatusTransitionError):
        service.update_status(application.reference, new_status, "Status note.")


def test_bad_application_reference_format_is_rejected_before_lookup(service):
    with pytest.raises(ValidationError, match="APP-YYYY-NNNNNN"):
        service.get_by_reference("not-an-application")


def test_valid_but_missing_application_reference_is_not_found(service):
    with pytest.raises(RecordNotFoundError):
        service.get_by_reference("APP-2026-000001")
