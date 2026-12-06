"""Domain exceptions used throughout the government portal."""


class GovPortalError(Exception):
    """Base class for expected portal errors."""


class ValidationError(GovPortalError, ValueError):
    """Raised when supplied data does not meet a validation rule."""


class DuplicateRecordError(GovPortalError):
    """Raised when a record with the same identifier already exists."""


class RecordNotFoundError(GovPortalError, LookupError):
    """Raised when a requested record does not exist."""


class NotEligibleError(GovPortalError):
    """Raised when a citizen does not meet a scheme's eligibility criteria."""


class SchemeClosedError(GovPortalError):
    """Raised when an operation targets a closed or inactive scheme."""


class InvalidStatusTransitionError(GovPortalError):
    """Raised when a record status cannot move to the requested status."""


class StorageError(GovPortalError):
    """Raised when a portal data file cannot be accessed or updated."""
