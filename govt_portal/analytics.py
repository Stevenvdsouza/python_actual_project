"""Pandas and NumPy analytics for applications, citizens, and grievances."""

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


DEFAULT_DATA_DIR = Path(__file__).parent / "data"
PRIORITY_ORDER = ["Critical", "High", "Medium", "Low"]
INCOME_BINS = [0, 250_000, 500_000, 1_000_000, np.inf]
INCOME_LABELS = ["0-250k", "250k-500k", "500k-1m", "1m+"]


def _read_csv(path: Path) -> pd.DataFrame:
    """Load a CSV file, returning an empty frame when it is missing or empty."""
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _read_json(path: Path) -> pd.DataFrame:
    """Load a JSON records file, returning an empty frame when it has no rows."""
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        data = pd.read_json(path)
    except (ValueError, pd.errors.EmptyDataError):
        return pd.DataFrame()
    return data if not data.empty else pd.DataFrame()


def _counts(frame: pd.DataFrame, column: str, output_name: str) -> pd.DataFrame:
    """Count values in a column and return a consistently shaped result."""
    if column not in frame.columns:
        return pd.DataFrame(columns=[column, output_name])
    return (
        frame[column]
        .fillna("Unknown")
        .value_counts()
        .rename_axis(column)
        .reset_index(name=output_name)
    )


class Analytics:
    """Load file-backed records and calculate portal statistics."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR

    def applications(self) -> pd.DataFrame:
        """Return the applications CSV as a DataFrame."""
        return _read_csv(self.data_dir / "applications.csv")

    def citizens(self) -> pd.DataFrame:
        """Return the citizens CSV as a DataFrame."""
        return _read_csv(self.data_dir / "citizens.csv")

    def grievances(self) -> pd.DataFrame:
        """Return the grievances JSON records as a DataFrame."""
        return _read_json(self.data_dir / "grievances.json")

    def applications_per_scheme(self) -> pd.DataFrame:
        """Count applications grouped by scheme identifier."""
        return _counts(self.applications(), "scheme_id", "application_count")

    def approval_rate_per_scheme(self) -> pd.DataFrame:
        """Calculate approved applications as a fraction of each scheme's total."""
        frame = self.applications()
        columns = ["scheme_id", "applications", "approved", "approval_rate"]
        if not {"scheme_id", "status"}.issubset(frame.columns):
            return pd.DataFrame(columns=columns)
        frame["status"] = frame["status"].fillna("").str.casefold()
        grouped = frame.groupby("scheme_id", dropna=False)
        result = grouped.size().rename("applications").to_frame()
        result["approved"] = grouped["status"].apply(lambda values: values.eq("approved").sum())
        result["approval_rate"] = result["approved"] / result["applications"]
        return result.reset_index()[columns]

    def status_counts(self) -> pd.DataFrame:
        """Count applications by status."""
        return _counts(self.applications(), "status", "count")

    def applications_by_month(self) -> pd.DataFrame:
        """Count applications per calendar month using submission dates."""
        frame = self.applications()
        if not {"submitted_on"}.issubset(frame.columns) or frame.empty:
            return pd.DataFrame(columns=["applications"], index=pd.DatetimeIndex([], name="month"))
        dates = pd.to_datetime(frame["submitted_on"], errors="coerce")
        valid = frame.loc[dates.notna()].copy()
        if valid.empty:
            return pd.DataFrame(columns=["applications"], index=pd.DatetimeIndex([], name="month"))
        return (
            valid.assign(
                submitted_at=pd.to_datetime(valid["submitted_on"], errors="coerce")
            )
            .set_index("submitted_at")
            .resample("MS")
            .size()
            .rename("applications")
            .to_frame()
        )

    def applicant_age_stats(self) -> dict[str, Any]:
        """Summarize ages of citizens with at least one application."""
        applications = self.applications()
        citizens = self.citizens()
        if not {"citizen_id"}.issubset(applications.columns) or not {
            "citizen_id",
            "age",
        }.issubset(citizens.columns):
            return _empty_numeric_stats()
        applicant_ids = applications["citizen_id"].dropna().unique()
        ages = pd.to_numeric(
            citizens.loc[citizens["citizen_id"].isin(applicant_ids), "age"],
            errors="coerce",
        ).dropna()
        return _numeric_stats(ages.to_numpy(dtype=float))

    def income_band_distribution(self) -> pd.DataFrame:
        """Count citizen profiles in standard annual-income ranges."""
        citizens = self.citizens()
        columns = ["income_band", "count"]
        if "annual_income" not in citizens.columns:
            return pd.DataFrame(columns=columns)
        incomes = pd.to_numeric(citizens["annual_income"], errors="coerce")
        bands = pd.cut(
            incomes,
            bins=INCOME_BINS,
            labels=INCOME_LABELS,
            right=True,
            include_lowest=True,
        )
        counts = bands.value_counts(sort=False)
        return pd.DataFrame(
            {"income_band": counts.index.astype(str), "count": counts.to_numpy()}
        )

    def grievances_by_category(self) -> pd.DataFrame:
        """Count grievances by category."""
        return _counts(self.grievances(), "category", "grievance_count")

    def grievances_by_department(self) -> pd.DataFrame:
        """Count grievances by department."""
        return _counts(self.grievances(), "department", "grievance_count")

    def resolution_time_stats(self) -> dict[str, Any]:
        """Summarize elapsed resolution days overall and by department."""
        grievances = self.grievances()
        if not {"created_at", "resolved_at"}.issubset(grievances.columns):
            return {
                "overall": _empty_numeric_stats(),
                "by_department": pd.DataFrame(
                    columns=["department", "count", "mean", "median", "p90", "max"]
                ),
            }
        resolved = grievances.loc[grievances["resolved_at"].notna()].copy()
        created = pd.to_datetime(resolved["created_at"], errors="coerce")
        closed = pd.to_datetime(resolved["resolved_at"], errors="coerce")
        days = (closed - created).dt.total_seconds() / 86400
        valid = days.notna() & (days >= 0)
        resolved["resolution_days"] = days.loc[valid]
        overall = _numeric_stats(resolved["resolution_days"].to_numpy(dtype=float))
        if "department" not in resolved.columns:
            resolved["department"] = "Unknown"
        rows = []
        for department, group in resolved.dropna(subset=["resolution_days"]).groupby(
            "department"
        ):
            stats = _numeric_stats(group["resolution_days"].to_numpy(dtype=float))
            rows.append(
                {
                    "department": department,
                    "count": stats["count"],
                    "mean": stats["mean"],
                    "median": stats["median"],
                    "p90": stats["p90"],
                    "max": stats["max"],
                }
            )
        return {
            "overall": overall,
            "by_department": pd.DataFrame(
                rows,
                columns=["department", "count", "mean", "median", "p90", "max"],
            ),
        }

    def resolution_rate_per_department(self) -> pd.DataFrame:
        """Calculate resolved/closed grievance rates by department."""
        frame = self.grievances()
        columns = ["department", "total", "resolved", "resolution_rate"]
        if not {"department", "status"}.issubset(frame.columns):
            return pd.DataFrame(columns=columns)
        frame["status"] = frame["status"].fillna("").str.casefold()
        grouped = frame.groupby("department", dropna=False)
        result = grouped.size().rename("total").to_frame()
        result["resolved"] = grouped["status"].apply(
            lambda values: values.isin({"resolved", "closed"}).sum()
        )
        result["resolution_rate"] = result["resolved"] / result["total"]
        return result.reset_index()[columns]

    def pending_backlog_by_priority(self) -> pd.DataFrame:
        """Count Open and In Progress grievances by priority."""
        frame = self.grievances()
        columns = ["priority", "count"]
        if not {"priority", "status"}.issubset(frame.columns):
            return pd.DataFrame(columns=columns)
        pending = frame.loc[
            frame["status"].fillna("").isin(["Open", "In Progress"])
        ]
        result = _counts(pending, "priority", "count")
        if result.empty:
            return pd.DataFrame(columns=columns)
        result["_order"] = result["priority"].map(
            {priority: rank for rank, priority in enumerate(PRIORITY_ORDER)}
        ).fillna(len(PRIORITY_ORDER))
        return result.sort_values("_order").drop(columns="_order").reset_index(drop=True)


def _empty_numeric_stats() -> dict[str, Any]:
    return {
        "count": 0,
        "mean": float("nan"),
        "std": float("nan"),
        "percentiles": {"25": float("nan"), "50": float("nan"), "75": float("nan")},
        "median": float("nan"),
        "p90": float("nan"),
        "max": float("nan"),
    }


def _numeric_stats(values: np.ndarray) -> dict[str, Any]:
    """Return descriptive NumPy statistics with NaN for undefined empty stats."""
    if values.size == 0:
        return _empty_numeric_stats()
    percentiles = np.percentile(values, [25, 50, 75])
    return {
        "count": int(values.size),
        "mean": float(np.mean(values)),
        "std": float(np.std(values)),
        "percentiles": {
            "25": float(percentiles[0]),
            "50": float(percentiles[1]),
            "75": float(percentiles[2]),
        },
        "median": float(np.median(values)),
        "p90": float(np.percentile(values, 90)),
        "max": float(np.max(values)),
    }


def applications_per_scheme(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).applications_per_scheme()


def approval_rate_per_scheme(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).approval_rate_per_scheme()


def status_counts(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).status_counts()


def applications_by_month(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).applications_by_month()


def applicant_age_stats(data_dir: str | Path | None = None) -> dict[str, Any]:
    return Analytics(data_dir).applicant_age_stats()


def income_band_distribution(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).income_band_distribution()


def grievances_by_category(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).grievances_by_category()


def grievances_by_department(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).grievances_by_department()


def resolution_time_stats(data_dir: str | Path | None = None) -> dict[str, Any]:
    return Analytics(data_dir).resolution_time_stats()


def resolution_rate_per_department(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).resolution_rate_per_department()


def pending_backlog_by_priority(data_dir: str | Path | None = None) -> pd.DataFrame:
    return Analytics(data_dir).pending_backlog_by_priority()
