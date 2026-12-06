"""Application workflows for scheme applications."""

from datetime import date
from typing import Protocol

from .eligibility import check_eligibility
from .exceptions import (
    DuplicateRecordError,
    InvalidStatusTransitionError,
    NotEligibleError,
    RecordNotFoundError,
    SchemeClosedError,
    ValidationError,
)
from .models import Application, Citizen, Scheme
from .validators import validate_application_ref


class _RecordRepository(Protocol):
    """Lookup interface shared by the citizen and scheme repositories."""

    def get(self, identifier: str) -> object: ...

    def list(self) -> list[object]: ...


class _ApplicationRepository(_RecordRepository, Protocol):
    """Repository operations needed to manage applications."""

    def add(self, record: Application) -> Application: ...

    def update(self, identifier: str, **changes: str) -> Application: ...


class _ActivityLog(Protocol):
    """Append-only activity log interface."""

    def append(self, message: str) -> None: ...


class ApplicationService:
    """Coordinate application creation, eligibility, and status changes."""

    _ALLOWED_TRANSITIONS = {
        "Submitted": {"Under Review"},
        "Under Review": {"Approved", "Rejected"},
    }

    def __init__(
        self,
        citizen_repo: _RecordRepository,
        scheme_repo: _RecordRepository,
        application_repo: _ApplicationRepository,
        log: _ActivityLog,
    ) -> None:
        self.citizen_repo = citizen_repo
        self.scheme_repo = scheme_repo
        self.application_repo = application_repo
        self.log = log

    def apply(self, citizen_id: str, scheme_id: str) -> Application:
        """Create a scheme application if the citizen is eligible."""
        citizen = self.citizen_repo.get(citizen_id)
        scheme = self.scheme_repo.get(scheme_id)
        if not isinstance(citizen, Citizen) or not isinstance(scheme, Scheme):
            raise TypeError("Repositories returned records of an unexpected type.")

        if not scheme.active or date.fromisoformat(scheme.deadline) < date.today():
            raise SchemeClosedError(
                f"Scheme {scheme.scheme_id} is inactive or past its deadline."
            )

        result = check_eligibility(citizen, scheme)
        if not result.eligible:
            reasons = "\n".join(f"- {reason}" for reason in result.failed)
            raise NotEligibleError(
                f"Citizen {citizen_id} is not eligible for {scheme.name}:\n{reasons}"
            )

        for existing in self.application_repo.list():
            if (
                isinstance(existing, Application)
                and existing.citizen_id == citizen_id
                and existing.scheme_id == scheme_id
                and existing.status != "Rejected"
            ):
                raise DuplicateRecordError(
                    f"Citizen {citizen_id} already has a non-rejected "
                    f"application for scheme {scheme_id}."
                )

        application = self.application_repo.add(
            Application(
                citizen_id=citizen_id,
                scheme_id=scheme_id,
                status="Submitted",
            )
        )
        self.log.append(
            f"Application {application.reference} submitted by {citizen_id} "
            f"for scheme {scheme_id}."
        )
        return application

    def update_status(
        self, reference: str, new_status: str, remarks: str
    ) -> Application:
        """Move an application forward through its allowed status flow."""
        application = self.get_by_reference(reference)
        allowed = self._ALLOWED_TRANSITIONS.get(application.status, set())
        if new_status not in allowed:
            raise InvalidStatusTransitionError(
                f"Cannot change application status from {application.status!r} "
                f"to {new_status!r}."
            )
        updated = self.application_repo.update(
            reference,
            status=new_status,
            updated_on=date.today().isoformat(),
            remarks=remarks,
        )
        self.log.append(
            f"Application {reference} status changed to {new_status}. Remarks: {remarks}"
        )
        return updated

    def get_by_reference(self, reference: str) -> Application:
        """Get an application after validating its public reference format."""
        if not validate_application_ref(reference):
            raise ValidationError(
                "Application reference must match APP-YYYY-NNNNNN."
            )
        application = self.application_repo.get(reference)
        if not isinstance(application, Application):
            raise TypeError("Application repository returned an unexpected record.")
        return application

    def applications_for_citizen(self, citizen_id: str) -> list[Application]:
        """Return all applications belonging to a citizen."""
        self.citizen_repo.get(citizen_id)
        return [
            application
            for application in self.application_repo.list()
            if isinstance(application, Application)
            and application.citizen_id == citizen_id
        ]
