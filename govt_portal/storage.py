"""File-backed stores and repositories for portal records."""

from __future__ import annotations

import csv
import json
import os
import tempfile
import threading
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Generic, Mapping, TypeVar

from .exceptions import (
    DuplicateRecordError,
    RecordNotFoundError,
    StorageError,
    ValidationError,
)
from .models import Application, Citizen, Grievance, Scheme


Record = TypeVar("Record")
Row = dict[str, Any]


def _permission_error(path: Path, error: PermissionError) -> StorageError:
    return StorageError(
        f"Cannot access {path}. Close the file if it is open in another "
        "program (for example, Excel), then try again."
    )


class CsvStore:
    """Read and write dictionaries in a UTF-8 CSV file."""

    def __init__(self, path: str | Path, fieldnames: list[str]) -> None:
        self.path = Path(path)
        self.fieldnames = fieldnames

    def read_all(self) -> list[Row]:
        if not self.path.exists():
            return []
        try:
            with self.path.open("r", encoding="utf-8", newline="") as file:
                reader = csv.DictReader(file)
                return [
                    {name: row.get(name, "") for name in self.fieldnames}
                    for row in reader
                ]
        except PermissionError as error:
            raise _permission_error(self.path, error) from error

    def write_all(self, rows: list[Mapping[str, Any]]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("w", encoding="utf-8", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=self.fieldnames)
                writer.writeheader()
                writer.writerows(rows)
        except PermissionError as error:
            raise _permission_error(self.path, error) from error


class JsonStore:
    """Read and atomically replace a JSON list of record dictionaries."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def read_all(self) -> list[Row]:
        if not self.path.exists():
            return []
        try:
            with self.path.open("r", encoding="utf-8") as file:
                content = file.read()
        except PermissionError as error:
            raise _permission_error(self.path, error) from error
        if not content.strip():
            return []
        records = json.loads(content)
        if not isinstance(records, list):
            raise StorageError(f"Expected a JSON list in {self.path}.")
        return records

    def write_all(self, rows: list[Mapping[str, Any]]) -> None:
        temporary_path: Path | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary_path = Path(file.name)
                json.dump(list(rows), file, ensure_ascii=False, indent=2)
                file.write("\n")
            os.replace(temporary_path, self.path)
        except PermissionError as error:
            raise _permission_error(self.path, error) from error
        finally:
            if temporary_path is not None and temporary_path.exists():
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass


class TextLog:
    """Append timestamped entries to a UTF-8 text file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, message: str) -> None:
        from datetime import datetime

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="") as file:
                file.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")
        except PermissionError as error:
            raise _permission_error(self.path, error) from error


class _Repository(Generic[Record]):
    """Shared CRUD and duplicate-check behavior for file-backed repositories."""

    def __init__(
        self,
        store: CsvStore | JsonStore,
        key_field: str,
        model_type: type[Record],
        lock: threading.RLock | None = None,
    ) -> None:
        self.store = store
        self.key_field = key_field
        self.model_type = model_type
        self.lock = lock if lock is not None else threading.RLock()

    def _from_row(self, row: Mapping[str, Any]) -> Record:
        values: dict[str, Any] = dict(row)
        if self.model_type is Scheme:
            values["active"] = str(values.get("active", "")).lower() == "true"
            criteria = values.get("criteria", {})
            values["criteria"] = (
                json.loads(criteria) if isinstance(criteria, str) and criteria else criteria
            )
        elif self.model_type is Citizen:
            values["age"] = int(values.get("age") or 0)
            values["annual_income"] = float(values.get("annual_income") or 0)
        elif self.model_type is Grievance:
            values["resolved_at"] = values.get("resolved_at") or None
        return self.model_type(**values)

    def _to_row(self, record: Record) -> Row:
        if not is_dataclass(record):
            raise TypeError("Repositories can only store dataclass records.")
        return asdict(record)

    def list(self) -> list[Record]:
        with self.lock:
            return [self._from_row(row) for row in self.store.read_all()]

    def get(self, identifier: str) -> Record:
        with self.lock:
            for record in self.list():
                if getattr(record, self.key_field) == identifier:
                    return record
        raise RecordNotFoundError(
            f"{self.model_type.__name__} {identifier!r} was not found."
        )

    def add(self, record: Record) -> Record:
        with self.lock:
            records = self.list()
            record = self._prepare_new_record(record, records)
            identifier = getattr(record, self.key_field)
            if any(getattr(existing, self.key_field) == identifier for existing in records):
                raise DuplicateRecordError(
                    f"{self.model_type.__name__} {identifier!r} already exists."
                )
            records.append(record)
            self.store.write_all([self._to_row(item) for item in records])
            return record

    def update(
        self,
        identifier: str,
        record: Record | Mapping[str, Any] | None = None,
        **changes: Any,
    ) -> Record:
        with self.lock:
            records = self.list()
            for index, existing in enumerate(records):
                if getattr(existing, self.key_field) != identifier:
                    continue
                if record is None:
                    updated = replace(existing, **changes)
                elif isinstance(record, Mapping):
                    updated = replace(existing, **dict(record), **changes)
                else:
                    updated = record
                updated_identifier = getattr(updated, self.key_field)
                if updated_identifier != identifier:
                    raise ValidationError(
                        f"An update cannot change {self.key_field}."
                    )
                records[index] = updated
                self.store.write_all([self._to_row(item) for item in records])
                return updated
        raise RecordNotFoundError(
            f"{self.model_type.__name__} {identifier!r} was not found."
        )

    def delete(self, identifier: str) -> Record:
        with self.lock:
            records = self.list()
            for index, record in enumerate(records):
                if getattr(record, self.key_field) == identifier:
                    deleted = records.pop(index)
                    self.store.write_all([self._to_row(item) for item in records])
                    return deleted
        raise RecordNotFoundError(
            f"{self.model_type.__name__} {identifier!r} was not found."
        )

    def _prepare_new_record(self, record: Record, records: list[Record]) -> Record:
        return record


def _field_names(model_type: type[Any]) -> list[str]:
    return [item.name for item in fields(model_type)]


class CitizenRepository(_Repository[Citizen]):
    """CRUD repository backed by a citizens CSV file."""

    def __init__(
        self, path: str | Path, lock: threading.RLock | None = None
    ) -> None:
        super().__init__(CsvStore(path, _field_names(Citizen)), "citizen_id", Citizen, lock)


class ApplicationRepository(_Repository[Application]):
    """CRUD repository that assigns application references when omitted."""

    def __init__(
        self, path: str | Path, lock: threading.RLock | None = None
    ) -> None:
        super().__init__(CsvStore(path, _field_names(Application)), "reference", Application, lock)

    def _prepare_new_record(
        self, record: Application, records: list[Application]
    ) -> Application:
        if record.reference:
            return record
        year = date.today().year
        used_numbers = [
            int(item.reference[-6:])
            for item in records
            if item.reference.startswith(f"APP-{year}-")
            and item.reference[-6:].isdigit()
        ]
        number = max(used_numbers, default=0) + 1
        return replace(record, reference=f"APP-{year}-{number:06d}")


class SchemeRepository(_Repository[Scheme]):
    """CRUD repository backed by a schemes JSON file."""

    def __init__(
        self, path: str | Path, lock: threading.RLock | None = None
    ) -> None:
        super().__init__(JsonStore(path), "scheme_id", Scheme, lock)


class GrievanceRepository(_Repository[Grievance]):
    """CRUD repository that assigns grievance references when omitted."""

    def __init__(
        self, path: str | Path, lock: threading.RLock | None = None
    ) -> None:
        super().__init__(JsonStore(path), "reference", Grievance, lock)

    def _prepare_new_record(
        self, record: Grievance, records: list[Grievance]
    ) -> Grievance:
        if record.reference:
            return record
        year = date.today().year
        used_numbers = [
            int(item.reference[-6:])
            for item in records
            if item.reference.startswith(f"GRV-{year}-")
            and item.reference[-6:].isdigit()
        ]
        number = max(used_numbers, default=0) + 1
        return replace(record, reference=f"GRV-{year}-{number:06d}")


@dataclass
class RepositorySet:
    """Repositories sharing a single lock for one server process."""

    citizens: CitizenRepository
    applications: ApplicationRepository
    schemes: SchemeRepository
    grievances: GrievanceRepository
    lock: threading.RLock


def create_repositories(data_dir: str | Path) -> RepositorySet:
    """Create one shared repository set and lock for a portal server run."""
    directory = Path(data_dir)
    lock = threading.RLock()
    return RepositorySet(
        citizens=CitizenRepository(directory / "citizens.csv", lock),
        applications=ApplicationRepository(directory / "applications.csv", lock),
        schemes=SchemeRepository(directory / "schemes.json", lock),
        grievances=GrievanceRepository(directory / "grievances.json", lock),
        lock=lock,
    )


def _seed_records() -> tuple[list[Citizen], list[Scheme], list[Application], list[Grievance]]:
    today = date.today()
    citizens = [
        Citizen(
            citizen_id=f"CIT{number:08d}",
            name=f"Citizen {number:02d}",
            age=18 + (number * 3) % 60,
            gender=("Female", "Male", "Other")[number % 3],
            annual_income=150_000 + (number * 37_000) % 900_000,
            state=("Maharashtra", "Karnataka", "Tamil Nadu", "Delhi", "Assam")[
                number % 5
            ],
            category=("General", "OBC", "SC", "ST")[number % 4],
            occupation=("Farmer", "Teacher", "Worker", "Student", "Self-employed")[
                number % 5
            ],
            phone=f"{6 + number % 4}{number:09d}",
            email=f"citizen{number:02d}@example.in",
            registered_on=(today - timedelta(days=number * 9)).isoformat(),
        )
        for number in range(1, 26)
    ]
    departments = [
        "Health",
        "Education",
        "Water Supply",
        "Electricity",
        "Transport",
        "Social Welfare",
    ]
    schemes = [
        Scheme(
            scheme_id=f"SCH{number:03d}",
            name=name,
            department=department,
            description=f"Sample public support scheme for {department.lower()}.",
            benefits=benefits,
            deadline=(today + timedelta(days=30 + number * 15)).isoformat(),
            active=True,
            criteria=criteria,
        )
        for number, name, department, benefits, criteria in [
            (1, "Health Access Grant", "Health", "Medical expense assistance", {"min_age": 18}),
            (2, "School Support Award", "Education", "Education cost support", {"max_age": 25, "max_income": 500000}),
            (3, "Rural Water Connection", "Water Supply", "Subsidized household connection", {"state": "Maharashtra"}),
            (4, "Household Power Relief", "Electricity", "Electricity bill subsidy", {"max_income": 350000}),
            (5, "Student Travel Pass", "Transport", "Reduced public transport fares", {"max_age": 30, "occupation": "Student"}),
            (6, "Senior Mobility Aid", "Social Welfare", "Mobility and care assistance", {"min_age": 60}),
            (7, "Women Enterprise Fund", "Social Welfare", "Small business start-up grant", {"gender": "Female"}),
            (8, "Scheduled Community Scholarship", "Education", "Scholarship for eligible students", {"category": ["SC", "ST"]}),
        ]
    ]
    applications = [
        Application(
            reference=f"APP-{today.year}-{number:06d}",
            citizen_id=citizens[(number - 1) % len(citizens)].citizen_id,
            scheme_id=schemes[(number - 1) % len(schemes)].scheme_id,
            status=("Submitted", "Under Review", "Approved", "Rejected")[
                (number - 1) % 4
            ],
            submitted_on=(
                today - timedelta(days=((number - 1) * 240) // 39)
            ).isoformat(),
            updated_on=(
                today - timedelta(days=((number - 1) * 240) // 39)
            ).isoformat(),
            remarks="Sample application record.",
        )
        for number in range(1, 41)
    ]
    grievances = []
    for number in range(1, 41):
        created = today - timedelta(days=((number - 1) * 240) // 39)
        status = ("Open", "In Progress", "Resolved", "Closed")[(number - 1) % 4]
        resolved_at = (
            (created + timedelta(days=2 + number % 12)).isoformat()
            if status in {"Resolved", "Closed"}
            else None
        )
        grievances.append(
            Grievance(
                reference=f"GRV-{today.year}-{number:06d}",
                citizen_id=citizens[(number - 1) % len(citizens)].citizen_id,
                department=departments[(number - 1) % len(departments)],
                category=("Service Delay", "Eligibility", "Quality", "Billing")[
                    (number - 1) % 4
                ],
                description=f"Sample grievance {number} for review.",
                priority=("Critical", "High", "Medium", "Low")[(number - 1) % 4],
                status=status,
                created_at=created.isoformat(),
                resolved_at=resolved_at,
                resolution_note=(
                    "Sample issue resolution."
                    if status in {"Resolved", "Closed"}
                    else ""
                ),
            )
        )
    return citizens, schemes, applications, grievances


def seed_sample_data(data_dir: str | Path) -> None:
    """Seed each missing or record-empty portal file without replacing data."""
    repositories = create_repositories(data_dir)
    citizens, schemes, applications, grievances = _seed_records()
    seed_targets: list[tuple[_Repository[Any], list[Any]]] = [
        (repositories.citizens, citizens),
        (repositories.schemes, schemes),
        (repositories.applications, applications),
        (repositories.grievances, grievances),
    ]
    with repositories.lock:
        for repository, sample_records in seed_targets:
            if not repository.list():
                repository.store.write_all(
                    [repository._to_row(record) for record in sample_records]
                )
