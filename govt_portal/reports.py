"""Citizen application and department grievance reports."""

from pathlib import Path
from typing import Any

import pandas as pd

from .analytics import DEFAULT_DATA_DIR, _read_csv, _read_json


DEFAULT_REPORTS_DIR = Path(__file__).parent / "reports_output"


def _export_report(frame: pd.DataFrame, stem: str, reports_dir: Path) -> None:
    """Print a report and export it as CSV, JSON, and formatted text."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    print(frame.to_string(index=False))
    frame.to_csv(reports_dir / f"{stem}.csv", index=False, encoding="utf-8")
    frame.to_json(
        reports_dir / f"{stem}.json",
        orient="records",
        indent=2,
        force_ascii=False,
    )
    text = frame.to_string(index=False)
    (reports_dir / f"{stem}.txt").write_text(
        f"{stem.replace('_', ' ').title()}\n{'=' * len(stem)}\n{text}\n",
        encoding="utf-8",
    )


def citizen_application_report(
    citizen_id: str | None = None,
    data_dir: str | Path | None = None,
    reports_dir: str | Path | None = None,
) -> pd.DataFrame:
    """Build and export one row per application with citizen and scheme names."""
    directory = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    output_dir = Path(reports_dir) if reports_dir is not None else DEFAULT_REPORTS_DIR
    applications = _read_csv(directory / "applications.csv")
    citizens = _read_csv(directory / "citizens.csv")
    schemes = _read_json(directory / "schemes.json")
    columns = [
        "citizen_id",
        "citizen",
        "scheme_id",
        "scheme",
        "reference",
        "status",
        "submitted_on",
        "updated_on",
    ]

    if applications.empty:
        report = pd.DataFrame(columns=columns)
    else:
        report = applications.copy()
        if "citizen_id" in citizens.columns:
            citizen_names = citizens[["citizen_id"]].copy()
            citizen_names["citizen"] = citizens.get(
                "name", pd.Series("", index=citizens.index)
            )
            report = report.merge(citizen_names, on="citizen_id", how="left")
        else:
            report["citizen"] = ""
        if "scheme_id" in schemes.columns:
            scheme_names = schemes[["scheme_id"]].copy()
            scheme_names["scheme"] = schemes.get(
                "name", pd.Series("", index=schemes.index)
            )
            report = report.merge(scheme_names, on="scheme_id", how="left")
        else:
            report["scheme"] = ""
        for column in columns:
            if column not in report.columns:
                report[column] = ""
        report = report[columns]
        if citizen_id is not None:
            report = report.loc[report["citizen_id"] == citizen_id]
        report = report.reset_index(drop=True)

    _export_report(report, "citizen_application_report", output_dir)
    return report


def department_grievance_summary(
    data_dir: str | Path | None = None,
    reports_dir: str | Path | None = None,
) -> pd.DataFrame:
    """Summarize grievance counts, resolution duration, and top category."""
    directory = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    output_dir = Path(reports_dir) if reports_dir is not None else DEFAULT_REPORTS_DIR
    grievances = _read_json(directory / "grievances.json")
    columns = [
        "department",
        "total",
        "open",
        "in_progress",
        "resolved",
        "closed",
        "average_resolution_days",
        "top_category",
    ]
    rows: list[dict[str, Any]] = []
    if not grievances.empty and "department" in grievances.columns:
        for department, group in grievances.groupby("department", dropna=False):
            statuses = group.get("status", pd.Series("", index=group.index))
            counts = statuses.fillna("").value_counts()
            created = pd.to_datetime(
                group.get("created_at", pd.Series(index=group.index, dtype="object")),
                errors="coerce",
            )
            resolved = pd.to_datetime(
                group.get("resolved_at", pd.Series(index=group.index, dtype="object")),
                errors="coerce",
            )
            resolution_days = (resolved - created).dt.total_seconds() / 86400
            resolution_days = resolution_days[resolution_days.notna() & (resolution_days >= 0)]
            categories = group.get(
                "category", pd.Series("Unknown", index=group.index)
            ).fillna("Unknown")
            category_counts = categories.value_counts()
            top_category = (
                sorted(category_counts[category_counts == category_counts.max()].index)[0]
                if not category_counts.empty
                else ""
            )
            rows.append(
                {
                    "department": department,
                    "total": int(len(group)),
                    "open": int(counts.get("Open", 0)),
                    "in_progress": int(counts.get("In Progress", 0)),
                    "resolved": int(counts.get("Resolved", 0)),
                    "closed": int(counts.get("Closed", 0)),
                    "average_resolution_days": (
                        float(resolution_days.mean())
                        if not resolution_days.empty
                        else float("nan")
                    ),
                    "top_category": top_category,
                }
            )
    report = pd.DataFrame(rows, columns=columns)
    _export_report(report, "department_grievance_summary", output_dir)
    return report
