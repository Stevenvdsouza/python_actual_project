"""Regular-expression validators and extractors for citizen-submitted text."""

import re


_CITIZEN_ID_RE = re.compile(r"^CIT\d{8}$")
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z .'-]{0,99}$")
_PHONE_RE = re.compile(r"^[6-9]\d{9}$")
_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_APPLICATION_REF_RE = re.compile(r"^APP-\d{4}-\d{6}$")
_GRIEVANCE_REF_RE = re.compile(r"^GRV-\d{4}-\d{6}$")

_APPLICATION_REF_IN_TEXT_RE = re.compile(
    r"(?<![A-Z0-9])APP-\d{4}-\d{6}(?![A-Z0-9])", re.IGNORECASE
)
_GRIEVANCE_REF_IN_TEXT_RE = re.compile(
    r"(?<![A-Z0-9])GRV-\d{4}-\d{6}(?![A-Z0-9])", re.IGNORECASE
)
_PHONE_IN_TEXT_RE = re.compile(r"(?<!\d)[6-9]\d{9}(?!\d)")
_EMAIL_IN_TEXT_RE = re.compile(
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+"
)


def validate_citizen_id(value: str) -> bool:
    """Return whether value has the required CIT plus eight-digit format."""
    return bool(_CITIZEN_ID_RE.fullmatch(value))


def validate_name(value: str) -> bool:
    """Return whether value is a plausible non-empty name."""
    return bool(_NAME_RE.fullmatch(value.strip()))


def validate_phone(value: str) -> bool:
    """Return whether value is an Indian ten-digit mobile number."""
    return bool(_PHONE_RE.fullmatch(value))


def validate_email(value: str) -> bool:
    """Return whether value has a basic valid email address structure."""
    return bool(_EMAIL_RE.fullmatch(value))


def validate_application_ref(value: str) -> bool:
    """Return whether value matches APP-YYYY-NNNNNN."""
    return bool(_APPLICATION_REF_RE.fullmatch(value))


def validate_grievance_ref(value: str) -> bool:
    """Return whether value matches GRV-YYYY-NNNNNN."""
    return bool(_GRIEVANCE_REF_RE.fullmatch(value))


def extract_application_refs(text: str) -> list[str]:
    """Extract application references that appear as complete tokens."""
    return _APPLICATION_REF_IN_TEXT_RE.findall(text)


def extract_grievance_refs(text: str) -> list[str]:
    """Extract grievance references that appear as complete tokens."""
    return _GRIEVANCE_REF_IN_TEXT_RE.findall(text)


def extract_phone_numbers(text: str) -> list[str]:
    """Extract Indian ten-digit mobile numbers from free text."""
    return _PHONE_IN_TEXT_RE.findall(text)


def extract_emails(text: str) -> list[str]:
    """Extract email-shaped addresses from free text."""
    return _EMAIL_IN_TEXT_RE.findall(text)
