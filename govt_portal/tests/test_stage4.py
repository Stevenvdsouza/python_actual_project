"""Tests for scraping, analytics, and report exports."""

import json
import urllib.request
from pathlib import Path
from urllib.error import URLError

import pandas as pd
import pytest

from govt_portal import scraper
from govt_portal.analytics import Analytics
from govt_portal.reports import (
    citizen_application_report,
    department_grievance_summary,
)
from govt_portal.storage import seed_sample_data


def test_local_sample_html_parses_three_schemes_and_five_announcements(
    tmp_path, monkeypatch
):
    output_dir = tmp_path / "data"
    monkeypatch.setattr(scraper, "DATA_DIR", output_dir)
    monkeypatch.setattr(
        scraper,
        "SAMPLE_HTML_PATH",
        Path(scraper.__file__).parent / "data" / "sample_government_page.html",
    )

    result = scraper.scrape_website()

    assert result["source"] == "local sample"
    assert len(result["schemes"]) == 3
    assert len(result["announcements"]) == 5
    assert all(
        {"name", "description", "benefits", "eligibility"}.issubset(scheme)
        for scheme in result["schemes"]
    )
    assert all(scheme["eligibility"] for scheme in result["schemes"])
    assert all(announcement["date"] and announcement["text"] for announcement in result["announcements"])
    assert (output_dir / "scraped_schemes.json").exists()
    assert (output_dir / "scraped_eligibility.csv").exists()
    assert (output_dir / "announcements.txt").exists()


def test_robots_disallow_uses_local_sample_and_does_not_fetch_page(
    tmp_path, monkeypatch
):
    output_dir = tmp_path / "data"
    monkeypatch.setattr(scraper, "DATA_DIR", output_dir)
    monkeypatch.setattr(
        scraper,
        "SAMPLE_HTML_PATH",
        Path(scraper.__file__).parent / "data" / "sample_government_page.html",
    )

    class RobotsResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return b"User-agent: *\nDisallow: /private\n"

    monkeypatch.setattr(urllib.request, "urlopen", lambda *args, **kwargs: RobotsResponse())

    def fail_if_fetched(*args, **kwargs):
        pytest.fail("The page must not be fetched when robots.txt disallows it.")

    monkeypatch.setattr(scraper.requests, "get", fail_if_fetched)
    result = scraper.scrape_website("https://public.example/private/schemes")

    assert result["source"] == "local sample"
    assert "disallowed" in result["message"].lower()
    assert len(result["schemes"]) == 3


def test_robots_network_error_falls_back_to_local_sample(monkeypatch, tmp_path):
    monkeypatch.setattr(scraper, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(URLError("offline")),
    )
    result = scraper.scrape_website("https://public.example/schemes")
    assert result["source"] == "local sample"
    assert "using the local sample" in result["message"].lower()
    assert len(result["schemes"]) == 3


@pytest.fixture
def seeded_data(tmp_path):
    seed_sample_data(tmp_path)
    return tmp_path


def test_analytics_return_expected_seeded_results(seeded_data):
    analytics = Analytics(seeded_data)
    assert analytics.applications_per_scheme()["application_count"].sum() == 40
    assert analytics.approval_rate_per_scheme()["applications"].sum() == 40
    assert analytics.status_counts()["count"].sum() == 40
    assert analytics.applications_by_month()["applications"].sum() == 40
    assert 0 < analytics.applicant_age_stats()["count"] <= 25
    assert analytics.income_band_distribution()["count"].sum() == 25
    assert analytics.grievances_by_category()["grievance_count"].sum() == 40
    assert analytics.grievances_by_department()["grievance_count"].sum() == 40
    resolution_stats = analytics.resolution_time_stats()
    assert resolution_stats["overall"]["count"] > 0
    assert not resolution_stats["by_department"].empty
    assert analytics.resolution_rate_per_department()["total"].sum() == 40
    assert (
        analytics.pending_backlog_by_priority()["count"].sum()
        == 20
    )


def test_analytics_handle_missing_and_empty_data(tmp_path):
    analytics = Analytics(tmp_path)
    assert analytics.applications_per_scheme().empty
    assert analytics.approval_rate_per_scheme().empty
    assert analytics.status_counts().empty
    assert analytics.applications_by_month().empty
    assert analytics.applicant_age_stats()["count"] == 0
    assert analytics.income_band_distribution().empty
    assert analytics.grievances_by_category().empty
    assert analytics.grievances_by_department().empty
    assert analytics.resolution_time_stats()["overall"]["count"] == 0
    assert analytics.resolution_time_stats()["by_department"].empty
    assert analytics.resolution_rate_per_department().empty
    assert analytics.pending_backlog_by_priority().empty

    (tmp_path / "applications.csv").write_text(
        "reference,citizen_id,scheme_id,status,submitted_on,updated_on,remarks\n",
        encoding="utf-8",
    )
    (tmp_path / "grievances.json").write_text("[]", encoding="utf-8")
    assert Analytics(tmp_path).applications_by_month().empty


def test_reports_export_csv_json_and_txt(tmp_path, seeded_data, capsys):
    output_dir = tmp_path / "reports"

    citizen_report = citizen_application_report(
        citizen_id="CIT00000001",
        data_dir=seeded_data,
        reports_dir=output_dir,
    )
    assert len(citizen_report) > 0
    assert set(
        [
            "citizen",
            "scheme",
            "reference",
            "status",
            "submitted_on",
            "updated_on",
        ]
    ).issubset(citizen_report.columns)
    assert "Aarav Sharma" in capsys.readouterr().out

    summary = department_grievance_summary(
        data_dir=seeded_data,
        reports_dir=output_dir,
    )
    assert len(summary) == 6
    assert {
        "department",
        "total",
        "open",
        "in_progress",
        "resolved",
        "closed",
        "average_resolution_days",
        "top_category",
    }.issubset(summary.columns)
    assert "department" in capsys.readouterr().out.lower()

    for stem in ("citizen_application_report", "department_grievance_summary"):
        for extension in ("csv", "json", "txt"):
            assert (output_dir / f"{stem}.{extension}").exists()
    report_json = json.loads(
        (output_dir / "department_grievance_summary.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(report_json) == 6


def test_empty_reports_export_all_formats(tmp_path):
    output_dir = tmp_path / "reports"
    assert citizen_application_report(
        data_dir=tmp_path, reports_dir=output_dir
    ).empty
    assert department_grievance_summary(
        data_dir=tmp_path, reports_dir=output_dir
    ).empty
    for stem in ("citizen_application_report", "department_grievance_summary"):
        assert (output_dir / f"{stem}.csv").exists()
        assert (output_dir / f"{stem}.json").exists()
        assert (output_dir / f"{stem}.txt").exists()
