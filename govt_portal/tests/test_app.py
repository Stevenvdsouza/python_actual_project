"""Flask application tests using isolated file-backed data."""

from datetime import date, timedelta

from govt_portal.app import create_app
from govt_portal.eligibility import check_eligibility


def _citizen_form(**overrides):
    values = {
        "citizen_id": "CIT12345678",
        "name": "Asha Patel",
        "age": "32",
        "gender": "Female",
        "annual_income": "250000",
        "state": "Maharashtra",
        "category": "OBC",
        "occupation": "Teacher",
        "phone": "9876543210",
        "email": "asha@example.in",
    }
    values.update(overrides)
    return values


def test_create_app_dashboard_and_shared_repositories(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()

    response = client.get("/")
    assert response.status_code == 200
    assert b"Dashboard" in response.data
    assert b"25" in response.data
    assert b"Submitted" in response.data
    assert b"Open grievance queue" in response.data
    assert app.secret_key

    portal = app.extensions["govt_portal"]
    repositories = portal["repositories"]
    assert all(
        repository.lock is portal["lock"]
        for repository in (
            repositories.citizens,
            repositories.applications,
            repositories.schemes,
            repositories.grievances,
        )
    )


def test_citizen_registration_field_errors_profile_edit_and_delete(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()

    invalid = client.post(
        "/citizens/new",
        data=_citizen_form(citizen_id="bad-id", name="Asha123", phone="123"),
    )
    assert invalid.status_code == 200
    assert b"Use CIT followed by exactly eight digits." in invalid.data
    assert b"Enter a name using letters" in invalid.data
    assert b"10-digit Indian mobile number" in invalid.data

    created = client.post(
        "/citizens/new",
        data=_citizen_form(),
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert b"CIT12345678" in created.data
    assert b"Asha Patel" in created.data

    listing = client.get("/citizens")
    assert b"Asha Patel" in listing.data

    updated = client.post(
        "/citizens/CIT12345678/edit",
        data=_citizen_form(name="Asha R. Patel"),
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert b"Asha R. Patel" in updated.data

    deleted = client.post(
        "/citizens/CIT12345678/delete",
        follow_redirects=True,
    )
    assert deleted.status_code == 200
    assert b"CIT12345678" not in deleted.data


def test_scheme_create_edit_detail_and_delete(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()
    form = {
        "scheme_id": "SCH-NEW",
        "name": "Community Health Support",
        "department": "Health",
        "deadline": (date.today() + timedelta(days=30)).isoformat(),
        "description": "Support for local families.",
        "benefits": "Access to public clinics.",
        "min_age": "18",
        "max_age": "65",
        "max_income": "400000",
        "genders": "Female, Male",
        "states": "All",
        "categories": "OBC, SC",
        "occupations": "Worker, Teacher",
        "active": "on",
    }

    created = client.post("/schemes/new", data=form, follow_redirects=True)
    assert created.status_code == 200
    assert b"Community Health Support" in created.data
    detail = client.get("/schemes/SCH-NEW")
    assert detail.status_code == 200
    assert b"Maximum income" not in detail.data
    assert b"400000" in detail.data
    assert b"All" in detail.data

    edit_form = dict(form, name="Updated Health Support", active="")
    edit_form.pop("active")
    updated = client.post(
        "/schemes/SCH-NEW/edit",
        data=edit_form,
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert b"Updated Health Support" in updated.data

    deleted = client.post("/schemes/SCH-NEW/delete", follow_redirects=True)
    assert deleted.status_code == 200
    assert b"Community Health Support" not in deleted.data


def test_not_found_page_is_friendly(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    response = app.test_client().get("/missing-page")
    assert response.status_code == 404
    assert b"Page not found" in response.data
    assert b"Traceback" not in response.data


def test_eligibility_page_shows_each_scheme_and_conditions(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()

    before_selection = client.get("/eligibility")
    assert before_selection.status_code == 200
    assert b"Choose a citizen" in before_selection.data

    result = client.get("/eligibility?citizen_id=CIT00000001")
    assert result.status_code == 200
    assert b"National Family Health Support Scheme" not in result.data
    assert b"Eligible" in result.data
    assert b"Not eligible" in result.data
    assert b"Annual income" in result.data
    assert b"eligible occupation" in result.data


def test_apply_success_duplicate_and_ineligible_messages(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()

    page = client.get("/apply")
    assert page.status_code == 200
    assert b"Submit application" in page.data

    successful = client.post(
        "/apply",
        data={"citizen_id": "CIT00000001", "scheme_id": "SCH001"},
        follow_redirects=True,
    )
    assert successful.status_code == 200
    assert b"Application submitted successfully" in successful.data
    assert b"APP-" in successful.data

    duplicate = client.post(
        "/apply",
        data={"citizen_id": "CIT00000001", "scheme_id": "SCH001"},
        follow_redirects=True,
    )
    assert duplicate.status_code == 200
    assert b"already has a non-rejected application" in duplicate.data

    portal = app.extensions["govt_portal"]
    citizen = portal["repositories"].citizens.get("CIT00000001")
    failing_scheme = next(
        scheme
        for scheme in portal["repositories"].schemes.list()
        if not check_eligibility(citizen, scheme).eligible
    )
    ineligible = client.post(
        "/apply",
        data={
            "citizen_id": citizen.citizen_id,
            "scheme_id": failing_scheme.scheme_id,
        },
        follow_redirects=True,
    )
    assert ineligible.status_code == 200
    assert b"not eligible" in ineligible.data
    assert b"eligible" in ineligible.data


def test_apply_shows_closed_scheme_message(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    portal = app.extensions["govt_portal"]
    scheme = portal["repositories"].schemes.get("SCH001")
    portal["repositories"].schemes.update(scheme.scheme_id, active=False)

    response = app.test_client().post(
        "/apply",
        data={"citizen_id": "CIT00000001", "scheme_id": "SCH001"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"inactive or past its deadline" in response.data


def test_application_search_filters_details_and_status_flow(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()
    repositories = app.extensions["govt_portal"]["repositories"]
    existing = repositories.applications.list()[0]

    listing = client.get("/applications")
    assert listing.status_code == 200
    assert b"Application reference" in listing.data
    assert existing.reference.encode() in listing.data

    bad_reference = client.get("/applications?reference=invalid")
    assert bad_reference.status_code == 200
    assert b"APP-YYYY-NNNNNN" in bad_reference.data

    found_reference = client.get(f"/applications?reference={existing.reference}")
    assert found_reference.status_code == 200
    assert existing.reference.encode() in found_reference.data

    missing_reference = client.get("/applications?reference=APP-2026-999999")
    assert missing_reference.status_code == 200
    assert b"No application was found" in missing_reference.data

    filtered = client.get(
        f"/applications?status={existing.status}&scheme_id={existing.scheme_id}"
    )
    assert filtered.status_code == 200
    assert existing.reference.encode() in filtered.data

    submitted = next(
        item
        for item in repositories.applications.list()
        if item.status == "Submitted"
    )
    detail = client.get(f"/applications/{submitted.reference}")
    assert detail.status_code == 200
    assert b"Update application status" in detail.data

    review = client.post(
        f"/applications/{submitted.reference}/status",
        data={"status": "Under Review", "remarks": "Initial review complete."},
        follow_redirects=True,
    )
    assert review.status_code == 200
    assert b"Under Review" in review.data
    assert b"Initial review complete." in review.data

    approved = client.post(
        f"/applications/{submitted.reference}/status",
        data={"status": "Approved", "remarks": "Approved after review."},
        follow_redirects=True,
    )
    assert approved.status_code == 200
    assert b"Approved" in approved.data
    assert b"Approved after review." in approved.data


def test_grievance_submission_search_filters_and_detail(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()
    portal = app.extensions["govt_portal"]

    form_page = client.get("/grievances/new")
    assert form_page.status_code == 200
    assert b"Submit a grievance" in form_page.data

    submitted = client.post(
        "/grievances/new",
        data={
            "citizen_id": "CIT00000001",
            "department": "Water Supply",
            "category": "Water outage",
            "description": "Emergency: no water in the neighbourhood.",
        },
        follow_redirects=True,
    )
    assert submitted.status_code == 200
    assert b"Priority: Critical" in submitted.data
    grievance = portal["repositories"].grievances.list()[-1]
    assert grievance.reference.encode() in submitted.data
    assert grievance.priority == "Critical"

    listing = client.get("/grievances")
    assert listing.status_code == 200
    assert grievance.reference.encode() in listing.data

    filtered = client.get(
        f"/grievances?department=Water%20Supply&status=Open&priority=Critical"
    )
    assert filtered.status_code == 200
    assert grievance.reference.encode() in filtered.data

    searched = client.get(f"/grievances?reference={grievance.reference}")
    assert searched.status_code == 200
    assert grievance.reference.encode() in searched.data
    assert b"Found:" in searched.data

    invalid_search = client.get("/grievances?reference=not-a-reference")
    assert invalid_search.status_code == 200
    assert b"GRV-YYYY-NNNNNN" in invalid_search.data

    detail = client.get(f"/grievances/{grievance.reference}")
    assert detail.status_code == 200
    assert b"Water outage" in detail.data
    assert b"Emergency: no water" in detail.data


def test_grievance_queue_processing_resolution_and_close(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    client = app.test_client()
    portal = app.extensions["govt_portal"]
    manager = portal["grievance_manager"]
    repositories = portal["repositories"]

    created = manager.submit(
        "CIT00000001",
        "Health",
        "Clinic access",
        "A clinic appointment is delayed.",
        priority="Critical",
    )

    queue_page = client.get("/grievances/queue")
    assert queue_page.status_code == 200
    assert b"Queue in processing order" in queue_page.data
    assert created.reference.encode() in queue_page.data
    expected_next = manager.peek_queue(1)[0]

    processed = client.post(
        "/grievances/queue/process-next",
        follow_redirects=True,
    )
    assert processed.status_code == 200
    assert repositories.grievances.get(expected_next.reference).status == "In Progress"

    resolved = client.post(
        f"/grievances/{expected_next.reference}/resolve",
        data={"note": "The department restored the service."},
        follow_redirects=True,
    )
    assert resolved.status_code == 200
    updated = repositories.grievances.get(expected_next.reference)
    assert updated.status == "Resolved"
    assert updated.resolution_note == "The department restored the service."
    assert b"Close" in resolved.data

    closed = client.post(
        f"/grievances/{expected_next.reference}/close",
        follow_redirects=True,
    )
    assert closed.status_code == 200
    assert repositories.grievances.get(expected_next.reference).status == "Closed"


def test_analytics_page_displays_each_metric_as_tables(tmp_path):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)

    response = app.test_client().get("/analytics")

    assert response.status_code == 200
    for heading in (
        "Applications per scheme",
        "Approval rate per scheme",
        "Application status counts",
        "Applications by month",
        "Applicant age stats",
        "Income bands",
        "Grievances by category",
        "Grievances by department",
        "Resolution time stats",
        "Resolution rate per department",
        "Pending backlog by priority",
    ):
        assert heading.encode() in response.data
    assert b"No data available" not in response.data


def test_analytics_page_shows_empty_results(tmp_path):
    app = create_app(tmp_path / "seeded")
    app.config.update(TESTING=True, DATA_DIR=tmp_path / "empty")

    response = app.test_client().get("/analytics")

    assert response.status_code == 200
    assert response.data.count(b"No data available") >= 11


def test_reports_page_filters_and_downloads_all_formats(tmp_path):
    app = create_app(tmp_path)
    app.config.update(
        TESTING=True,
        REPORTS_DIR=tmp_path / "reports_output",
    )
    client = app.test_client()

    response = client.get("/reports?citizen_id=CIT00000001")
    assert response.status_code == 200
    assert b"Citizen application report" in response.data
    assert b"Department-wise grievance summary" in response.data
    assert b"CIT00000001" in response.data

    report_files = (
        ("citizen-applications", "csv"),
        ("citizen-applications", "json"),
        ("citizen-applications", "txt"),
        ("department-grievances", "csv"),
        ("department-grievances", "json"),
        ("department-grievances", "txt"),
    )
    for report_name, file_format in report_files:
        downloaded = client.get(
            f"/reports/download/{report_name}/{file_format}"
        )
        assert downloaded.status_code == 200
        assert downloaded.data
    assert len(list((tmp_path / "reports_output").iterdir())) == 6

    assert client.get("/reports/download/unknown/csv").status_code == 404


def test_scraper_page_displays_source_message_schemes_and_announcements(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path)
    app.config.update(TESTING=True)
    calls = []

    def fake_scrape(url=None):
        calls.append(url)
        return {
            "schemes": [
                {
                    "name": "Local Health Scheme",
                    "description": "Health support.",
                    "benefits": "Clinic services.",
                    "eligibility": ["Residents aged 18 or older."],
                }
            ],
            "announcements": [{"date": "2026-12-01", "text": "Public notice."}],
            "source": "local sample",
            "message": "Using the bundled local government information sample.",
        }

    monkeypatch.setattr("govt_portal.app.scrape_website", fake_scrape)
    client = app.test_client()

    response = client.get("/scraper")
    assert response.status_code == 200
    assert calls == [None]
    assert b"Local Health Scheme" in response.data
    assert b"Residents aged 18 or older." in response.data
    assert b"2026-12-01" in response.data
    assert b"Using the bundled local government information sample." in response.data

    fetched = client.post("/scraper", data={"url": "https://example.gov.in/schemes"})
    assert fetched.status_code == 200
    assert calls[-1] == "https://example.gov.in/schemes"
