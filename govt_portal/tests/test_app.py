"""Flask application tests using isolated file-backed data."""

from datetime import date, timedelta

from govt_portal.app import create_app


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
