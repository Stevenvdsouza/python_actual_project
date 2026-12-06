"""Eligibility checks for citizens applying to government schemes."""

from dataclasses import dataclass
from typing import Any, Iterable

from .models import Citizen, Scheme


@dataclass
class EligibilityResult:
    """The result of checking every criterion defined by a scheme."""

    eligible: bool
    passed: list[str]
    failed: list[str]


def _contains_value(allowed: Iterable[Any], actual: str) -> bool:
    """Compare a citizen value with allowed options without case sensitivity."""
    return any(str(option).casefold() == actual.casefold() for option in allowed)


def check_eligibility(citizen: Citizen, scheme: Scheme) -> EligibilityResult:
    """Evaluate every supported criterion present in the scheme."""
    passed: list[str] = []
    failed: list[str] = []
    criteria = scheme.criteria

    if "min_age" in criteria:
        minimum = criteria["min_age"]
        if citizen.age >= minimum:
            passed.append(f"Age {citizen.age} meets the minimum age of {minimum}.")
        else:
            failed.append(
                f"Age {citizen.age} is below the minimum age of {minimum}."
            )

    if "max_age" in criteria:
        maximum = criteria["max_age"]
        (passed if citizen.age <= maximum else failed).append(
            f"Age {citizen.age} is within the maximum age of {maximum}."
            if citizen.age <= maximum
            else f"Age {citizen.age} exceeds the maximum age of {maximum}."
        )

    if "max_income" in criteria:
        maximum_income = criteria["max_income"]
        (passed if citizen.annual_income <= maximum_income else failed).append(
            f"Annual income {citizen.annual_income:g} is within the maximum of "
            f"{maximum_income:g}."
            if citizen.annual_income <= maximum_income
            else f"Annual income {citizen.annual_income:g} exceeds the maximum of "
            f"{maximum_income:g}."
        )

    for criterion, field_name, label in (
        ("genders", "gender", "gender"),
        ("categories", "category", "category"),
        ("occupations", "occupation", "occupation"),
    ):
        if criterion not in criteria:
            continue
        allowed = criteria[criterion]
        actual = getattr(citizen, field_name)
        if _contains_value(allowed, actual):
            passed.append(f"{actual} is an eligible {label}.")
        else:
            options = ", ".join(str(option) for option in allowed)
            failed.append(f"{actual} is not an eligible {label}; allowed: {options}.")

    if "states" in criteria:
        allowed_states = criteria["states"]
        if isinstance(allowed_states, str) and allowed_states.casefold() == "all":
            passed.append("Citizens from all states are eligible.")
        elif _contains_value(allowed_states, citizen.state):
            passed.append(f"{citizen.state} is an eligible state.")
        else:
            options = ", ".join(str(state) for state in allowed_states)
            failed.append(
                f"{citizen.state} is not an eligible state; allowed: {options}."
            )

    return EligibilityResult(eligible=not failed, passed=passed, failed=failed)


def eligible_schemes_for(
    citizen: Citizen, schemes: Iterable[Scheme]
) -> list[Scheme]:
    """Return schemes for which the citizen meets every defined criterion."""
    return [
        scheme
        for scheme in schemes
        if check_eligibility(citizen, scheme).eligible
    ]
