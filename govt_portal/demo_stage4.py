"""Run an isolated demonstration of the Stage 4 data tools.

Run from the project directory with ``python -m govt_portal.demo_stage4``.
All generated files live in temporary directories removed on exit.
"""

import tempfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from . import analytics, scraper
from .reports import citizen_application_report, department_grievance_summary
from .storage import seed_sample_data


def _heading(step: int, title: str) -> None:
    """Print a numbered heading before a demo step."""
    print(f"\nSTEP {step}: {title}")
    print("=" * (len(title) + 10))


def _print_result(label: str, result: object) -> None:
    """Print DataFrames as tables and other results as readable values."""
    print(f"\n{label}:")
    if isinstance(result, pd.DataFrame):
        print(result.to_string())
    else:
        print(result)


def main() -> None:
    """Run scraping, analytics, empty-data, and report demonstrations."""
    bundled_sample = Path(scraper.__file__).parent / "data" / "sample_government_page.html"

    with tempfile.TemporaryDirectory(prefix="govt_portal_stage4_") as temporary_dir:
        root = Path(temporary_dir)
        data_dir = root / "data"
        reports_dir = root / "reports"
        empty_data_dir = root / "empty_data"
        data_dir.mkdir()
        reports_dir.mkdir()
        empty_data_dir.mkdir()
        seed_sample_data(data_dir)

        # Keep scraper-generated files in the demo data directory, not package data/.
        with (
            patch.object(scraper, "DATA_DIR", data_dir),
            patch.object(scraper, "SAMPLE_HTML_PATH", bundled_sample),
        ):
            _heading(1, "SCRAPER")
            scraped = scraper.scrape_website("")
            print(f"Source: {scraped['source']}")
            print(f"Message: {scraped['message']}")
            print(f"Schemes: {len(scraped['schemes'])}")
            print(f"Announcements: {len(scraped['announcements'])}")
            if scraped["schemes"]:
                first_scheme = scraped["schemes"][0]
                print(f"First scheme: {first_scheme['name']}")
                print("Eligibility:")
                for condition in first_scheme["eligibility"]:
                    print(f"  - {condition}")
            else:
                print("No scheme details were available.")

            _heading(2, "SCRAPER FALLBACK")
            fallback = scraper.scrape_website("https://example.invalid")
            print(f"Message: {fallback['message']}")
            print(f"Source: {fallback['source']}")
            print(f"Schemes returned: {len(fallback['schemes'])}")
            print(f"Announcements returned: {len(fallback['announcements'])}")

        _heading(3, "ANALYTICS")
        analytics_calls = [
            ("Applications per scheme", analytics.applications_per_scheme),
            ("Approval rate per scheme", analytics.approval_rate_per_scheme),
            ("Application status counts", analytics.status_counts),
            ("Applications by month", analytics.applications_by_month),
            ("NumPy applicant age statistics", analytics.applicant_age_stats),
            ("Income band distribution", analytics.income_band_distribution),
            ("Grievances by category", analytics.grievances_by_category),
            ("Grievances by department", analytics.grievances_by_department),
            ("Resolution-time statistics", analytics.resolution_time_stats),
            (
                "Resolution rate per department",
                analytics.resolution_rate_per_department,
            ),
            ("Pending backlog by priority", analytics.pending_backlog_by_priority),
        ]
        for label, function in analytics_calls:
            _print_result(label, function(data_dir))

        _heading(4, "EMPTY DATA")
        _print_result(
            "Applications per scheme",
            analytics.applications_per_scheme(empty_data_dir),
        )
        _print_result(
            "Grievances by department",
            analytics.grievances_by_department(empty_data_dir),
        )
        _print_result(
            "Resolution-time statistics",
            analytics.resolution_time_stats(empty_data_dir),
        )

        _heading(5, "REPORTS")
        citizen_report = citizen_application_report(
            data_dir=data_dir,
            reports_dir=reports_dir,
        )
        print(f"Citizen application report rows: {len(citizen_report)}")
        grievance_report = department_grievance_summary(
            data_dir=data_dir,
            reports_dir=reports_dir,
        )
        print(f"Department grievance summary rows: {len(grievance_report)}")
        print("Files created:")
        for report_path in sorted(reports_dir.iterdir()):
            if report_path.is_file():
                print(f"  {report_path.name}: {report_path.stat().st_size} bytes")

        _heading(6, "FIRST 15 LINES OF THE CITIZEN REPORT")
        report_text = reports_dir / "citizen_application_report.txt"
        for line in report_text.read_text(encoding="utf-8").splitlines()[:15]:
            print(line)


if __name__ == "__main__":
    main()
