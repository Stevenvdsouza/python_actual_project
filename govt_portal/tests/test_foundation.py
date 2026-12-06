"""Tests for validators, file stores, repositories, and sample data."""

import json
import re
from pathlib import Path

import pytest

from govt_portal.exceptions import DuplicateRecordError
from govt_portal.models import Application, Citizen, Grievance, Scheme
from govt_portal.storage import (
    ApplicationRepository,
    CitizenRepository,
    CsvStore,
    GrievanceRepository,
    JsonStore,
    SchemeRepository,
    TextLog,
    seed_sample_data,
)
from govt_portal.validators import (
    extract_application_refs,
    extract_emails,
    extract_grievance_refs,
    extract_phone_numbers,
    validate_application_ref,
    validate_citizen_id,
    validate_email,
    validate_grievance_ref,
    validate_name,
    validate_phone,
)


@pytest.mark.parametrize(
    ("validator", "valid", "invalid"),
    [
        (validate_citizen_id, "CIT00012345", "CIT12345"),
        (validate_name, "Asha R. Patel", "Asha123"),
        (validate_phone, "9876543210", "5876543210"),
        (validate_email, "citizen@example.in", "citizen@localhost"),
        (validate_application_ref, "APP-2026-000123", "APP-26-000123"),
        (validate_grievance_ref, "GRV-2026-000123", "GRV-2026-123"),
    ],
)
def test_validators_accept_and_reject_expected_values(validator, valid, invalid):
    assert validator(valid) is True
    assert validator(invalid) is False


def test_extract_helpers_find_only_complete_valid_tokens():
    text = (
        "APP-2026-000123 GRV-2026-000456 phone 9876543210 "
        "email citizen@example.in; malformed APP-2026-123"
    )
    assert extract_application_refs(text) == ["APP-2026-000123"]
    assert extract_grievance_refs(text) == ["GRV-2026-000456"]
    assert extract_phone_numbers(text) == ["9876543210"]
    assert extract_emails(text) == ["citizen@example.in"]


def test_csv_json_and_text_stores_round_trip(tmp_path: Path):
    csv_store = CsvStore(tmp_path / "records.csv", ["key", "value"])
    csv_store.write_all([{"key": "alpha", "value": "one"}])
    assert csv_store.read_all() == [{"key": "alpha", "value": "one"}]

    json_store = JsonStore(tmp_path / "records.json")
    json_store.write_all([{"key": "beta", "value": "two"}])
    assert json_store.read_all() == [{"key": "beta", "value": "two"}]
    assert json.loads((tmp_path / "records.json").read_text(encoding="utf-8"))[0][
        "key"
    ] == "beta"

    log = TextLog(tmp_path / "activity_log.txt")
    log.append("first event")
    log.append("second event")
    log_text = (tmp_path / "activity_log.txt").read_text(encoding="utf-8")
    assert "first event" in log_text
    assert "second event" in log_text
    assert len(log_text.splitlines()) == 2
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d ", log_text)


def test_repositories_round_trip_crud_and_generate_references(tmp_path: Path):
    citizen_repository = CitizenRepository(tmp_path / "citizens.csv")
    citizen = Citizen(
        "CIT00000001",
        "Asha Patel",
        32,
        "Female",
        250000,
        "Maharashtra",
        "OBC",
        "Teacher",
        "9876543210",
        "asha@example.in",
    )
    citizen_repository.add(citizen)
    assert citizen_repository.get(citizen.citizen_id) == citizen
    assert (
        citizen_repository.update(citizen.citizen_id, name="Asha P.").name
        == "Asha P."
    )
    assert citizen_repository.delete(citizen.citizen_id).citizen_id == citizen.citizen_id

    scheme_repository = SchemeRepository(tmp_path / "schemes.json")
    scheme = Scheme("SCH001", "Health Aid", "Health", "Description", "Benefits", "2026-12-31", True, {"min_age": 18})
    scheme_repository.add(scheme)
    assert scheme_repository.get("SCH001") == scheme
    stored_scheme = json.loads(
        (tmp_path / "schemes.json").read_text(encoding="utf-8")
    )[0]
    assert stored_scheme["criteria"] == {"min_age": 18}

    application_repository = ApplicationRepository(tmp_path / "applications.csv")
    application = application_repository.add(Application(citizen_id="CIT00000001", scheme_id="SCH001"))
    assert re.fullmatch(r"APP-\d{4}-\d{6}", application.reference)
    assert application_repository.get(application.reference) == application

    grievance_repository = GrievanceRepository(tmp_path / "grievances.json")
    grievance = grievance_repository.add(Grievance(citizen_id="CIT00000001"))
    assert re.fullmatch(r"GRV-\d{4}-\d{6}", grievance.reference)
    assert grievance_repository.get(grievance.reference) == grievance


def test_seed_data_has_expected_sizes_and_is_idempotent(tmp_path: Path):
    seed_sample_data(tmp_path)
    seed_sample_data(tmp_path)

    citizens = CitizenRepository(tmp_path / "citizens.csv").list()
    schemes = SchemeRepository(tmp_path / "schemes.json").list()
    applications = ApplicationRepository(tmp_path / "applications.csv").list()
    grievances = GrievanceRepository(tmp_path / "grievances.json").list()
    assert len(citizens) == 25
    assert len(schemes) == 8
    assert len(applications) == 40
    assert len(grievances) == 40
    assert {item.status for item in applications} == {
        "Submitted",
        "Under Review",
        "Approved",
        "Rejected",
    }
    assert {item.department for item in grievances} == {
        "Health",
        "Education",
        "Water Supply",
        "Electricity",
        "Transport",
        "Social Welfare",
    }
    assert all(
        item.resolved_at is not None
        for item in grievances
        if item.status in {"Resolved", "Closed"}
    )


def test_seed_data_preserves_nonempty_files_and_fills_empty_ones(tmp_path: Path):
    citizens_path = tmp_path / "citizens.csv"
    citizens_path.write_text(
        "citizen_id,name,age,gender,annual_income,state,category,occupation,phone,email,registered_on\n",
        encoding="utf-8",
    )
    seed_sample_data(tmp_path)
    assert len(CitizenRepository(citizens_path).list()) == 25


def test_duplicate_citizen_is_rejected(tmp_path: Path):
    repository = CitizenRepository(tmp_path / "citizens.csv")
    citizen = Citizen(
        "CIT00000001",
        "Asha Patel",
        32,
        "Female",
        250000,
        "Maharashtra",
        "OBC",
        "Teacher",
        "9876543210",
        "asha@example.in",
    )
    repository.add(citizen)
    with pytest.raises(DuplicateRecordError):
        repository.add(citizen)
