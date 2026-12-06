"""Flask web application for citizen and scheme management."""

from __future__ import annotations

import os
import threading
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from .applications import ApplicationService
from . import analytics as portal_analytics
from .eligibility import check_eligibility
from .exceptions import (
    DuplicateRecordError,
    GovPortalError,
    InvalidStatusTransitionError,
    NotEligibleError,
    RecordNotFoundError,
    SchemeClosedError,
    ValidationError,
)
from .grievances import GrievanceManager
from .models import Citizen, Scheme
from .reports import citizen_application_report, department_grievance_summary
from .scraper import scrape_website
from .storage import TextLog, create_repositories, seed_sample_data
from .validators import (
    validate_citizen_id,
    validate_email,
    validate_name,
    validate_phone,
    validate_application_ref,
    validate_grievance_ref,
)


DEPARTMENTS = (
    "Health",
    "Education",
    "Water Supply",
    "Electricity",
    "Transport",
    "Social Welfare",
)
CATEGORIES = ("General", "OBC", "SC", "ST")
GENDERS = ("Female", "Male", "Other")


def _form_value(form: Any, key: str, default: str = "") -> str:
    """Return a trimmed form value."""
    return form.get(key, default).strip()


def _parse_citizen_form(
    form: Any, citizen_id: str | None = None
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate citizen form values and return model fields and field errors."""
    values = {
        "citizen_id": citizen_id or _form_value(form, "citizen_id"),
        "name": _form_value(form, "name"),
        "age": _form_value(form, "age"),
        "gender": _form_value(form, "gender"),
        "annual_income": _form_value(form, "annual_income"),
        "state": _form_value(form, "state"),
        "category": _form_value(form, "category"),
        "occupation": _form_value(form, "occupation"),
        "phone": _form_value(form, "phone"),
        "email": _form_value(form, "email"),
    }
    errors: dict[str, str] = {}
    if not validate_citizen_id(values["citizen_id"]):
        errors["citizen_id"] = "Use CIT followed by exactly eight digits."
    if not validate_name(values["name"]):
        errors["name"] = "Enter a name using letters and common punctuation."
    if not validate_phone(values["phone"]):
        errors["phone"] = "Enter a 10-digit Indian mobile number starting 6-9."
    if not validate_email(values["email"]):
        errors["email"] = "Enter a valid email address."
    for field in ("gender", "state", "category", "occupation"):
        if not values[field]:
            errors[field] = "This field is required."
    if values["category"] and values["category"] not in CATEGORIES:
        errors["category"] = "Choose General, OBC, SC, or ST."
    try:
        values["age"] = int(values["age"])
        if not 0 <= values["age"] <= 120:
            errors["age"] = "Age must be between 0 and 120."
    except ValueError:
        errors["age"] = "Enter a whole number for age."
    try:
        values["annual_income"] = float(values["annual_income"])
        if values["annual_income"] < 0:
            errors["annual_income"] = "Income cannot be negative."
    except ValueError:
        errors["annual_income"] = "Enter a valid annual income."
    return values, errors


def _criteria_text(criteria: dict[str, Any], key: str) -> str:
    """Format list-valued scheme criteria for form fields."""
    value = criteria.get(key, [])
    if isinstance(value, str):
        return value
    return ", ".join(str(item) for item in value)


def _parse_scheme_form(form: Any) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate a scheme form and build its criteria dictionary."""
    values: dict[str, Any] = {
        "scheme_id": _form_value(form, "scheme_id"),
        "name": _form_value(form, "name"),
        "department": _form_value(form, "department"),
        "description": _form_value(form, "description"),
        "benefits": _form_value(form, "benefits"),
        "deadline": _form_value(form, "deadline"),
        "active": form.get("active") == "on",
    }
    errors: dict[str, str] = {}
    for field in ("scheme_id", "name", "department", "description", "benefits"):
        if not values[field]:
            errors[field] = "This field is required."
    if values["department"] and values["department"] not in DEPARTMENTS:
        errors["department"] = "Choose a listed department."
    try:
        date.fromisoformat(values["deadline"])
    except ValueError:
        errors["deadline"] = "Enter a valid date."

    criteria: dict[str, Any] = {}
    for field, converter in (("min_age", int), ("max_age", int), ("max_income", float)):
        raw_value = _form_value(form, field)
        if not raw_value:
            continue
        try:
            numeric_value = converter(raw_value)
            if numeric_value < 0:
                errors[field] = "This value cannot be negative."
            else:
                criteria[field] = numeric_value
        except ValueError:
            errors[field] = "Enter a valid number."

    if (
        "min_age" in criteria
        and "max_age" in criteria
        and criteria["min_age"] > criteria["max_age"]
    ):
        errors["max_age"] = "Maximum age must be at least the minimum age."

    for field in ("genders", "states", "categories", "occupations"):
        raw_value = _form_value(form, field)
        if not raw_value:
            continue
        if field == "states" and raw_value.casefold() == "all":
            criteria[field] = "All"
        else:
            criteria[field] = [
                item.strip() for item in raw_value.split(",") if item.strip()
            ]
    return {**values, "criteria": criteria}, errors


def create_app(data_dir: str | Path | None = None) -> Flask:
    """Create and configure the Government Scheme and Grievance portal."""
    package_dir = Path(__file__).parent
    directory = Path(data_dir) if data_dir is not None else package_dir / "data"
    directory.mkdir(parents=True, exist_ok=True)
    seed_sample_data(directory)

    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.secret_key = os.environ.get("GOV_PORTAL_SECRET_KEY") or os.urandom(32)
    app.config["DATA_DIR"] = directory
    app.config["REPORTS_DIR"] = package_dir / "reports_output"

    repositories = create_repositories(directory)
    log = TextLog(directory / "activity_log.txt")
    application_service = ApplicationService(
        repositories.citizens,
        repositories.schemes,
        repositories.applications,
        log,
    )
    grievance_manager = GrievanceManager(
        repositories.grievances,
        repositories.citizens,
        log,
    )
    app.extensions["govt_portal"] = {
        "repositories": repositories,
        "lock": repositories.lock,
        "application_service": application_service,
        "grievance_manager": grievance_manager,
        "log": log,
    }

    @app.errorhandler(GovPortalError)
    def handle_portal_error(error: GovPortalError):
        flash(str(error), "danger")
        return render_template(
            "error.html", status_code=400, message=str(error)
        ), 400

    @app.errorhandler(ValueError)
    def handle_value_error(error: ValueError):
        message = str(error) or "The submitted value is invalid."
        flash(message, "danger")
        return render_template(
            "error.html", status_code=400, message=message
        ), 400

    @app.errorhandler(OSError)
    def handle_os_error(error: OSError):
        message = (
            "A data file could not be accessed. Close it if it is open in another "
            "program, then try again."
        )
        flash(message, "danger")
        return render_template(
            "error.html", status_code=500, message=message
        ), 500

    @app.errorhandler(404)
    def handle_not_found(error: Exception):
        return render_template(
            "404.html",
            status_code=404,
            message="The page or record you requested could not be found.",
        ), 404

    @app.errorhandler(500)
    def handle_internal_error(error: Exception):
        message = "An unexpected error occurred. Please try again."
        flash(message, "danger")
        return render_template(
            "500.html", status_code=500, message=message
        ), 500

    @app.get("/")
    def dashboard():
        with repositories.lock:
            citizens = repositories.citizens.list()
            schemes = repositories.schemes.list()
            applications = repositories.applications.list()
            grievances = repositories.grievances.list()
            application_counts = {
                status: sum(item.status == status for item in applications)
                for status in ("Submitted", "Under Review", "Approved", "Rejected")
            }
            grievance_counts = {
                status: sum(item.status == status for item in grievances)
                for status in ("Open", "In Progress", "Resolved", "Closed")
            }
            queue_size = sum(grievance_manager.queue_counts().values())
            announcement_path = directory / "announcements.txt"
            announcements = (
                announcement_path.read_text(encoding="utf-8").splitlines()[-5:][::-1]
                if announcement_path.exists()
                else []
            )
        return render_template(
            "dashboard.html",
            citizen_count=len(citizens),
            scheme_count=len(schemes),
            application_counts=application_counts,
            grievance_counts=grievance_counts,
            queue_size=queue_size,
            announcements=announcements,
        )

    @app.get("/citizens")
    def citizens_list():
        with repositories.lock:
            citizens = repositories.citizens.list()
        return render_template("citizens/list.html", citizens=citizens)

    @app.route("/citizens/new", methods=["GET", "POST"])
    def citizen_register():
        errors: dict[str, str] = {}
        values: dict[str, Any] = {}
        if request.method == "POST":
            values, errors = _parse_citizen_form(request.form)
            if not errors:
                with repositories.lock:
                    repositories.citizens.add(Citizen(**values))
                flash("Citizen profile registered.", "success")
                return redirect(url_for("citizen_profile", citizen_id=values["citizen_id"]))
        return render_template(
            "citizens/form.html",
            title="Register citizen",
            values=values,
            errors=errors,
            categories=CATEGORIES,
            genders=GENDERS,
            is_edit=False,
        )

    @app.get("/citizens/<citizen_id>")
    def citizen_profile(citizen_id: str):
        with repositories.lock:
            citizen = repositories.citizens.get(citizen_id)
            applications = [
                item
                for item in repositories.applications.list()
                if item.citizen_id == citizen_id
            ]
            grievances = [
                item
                for item in repositories.grievances.list()
                if item.citizen_id == citizen_id
            ]
            scheme_names = {
                scheme.scheme_id: scheme.name
                for scheme in repositories.schemes.list()
            }
        return render_template(
            "citizens/profile.html",
            citizen=citizen,
            applications=applications,
            grievances=grievances,
            scheme_names=scheme_names,
        )

    @app.route("/citizens/<citizen_id>/edit", methods=["GET", "POST"])
    def citizen_edit(citizen_id: str):
        with repositories.lock:
            citizen = repositories.citizens.get(citizen_id)
        errors: dict[str, str] = {}
        values: dict[str, Any] = vars(citizen).copy()
        if request.method == "POST":
            values, errors = _parse_citizen_form(request.form, citizen_id)
            if not errors:
                with repositories.lock:
                    repositories.citizens.update(citizen_id, **values)
                flash("Citizen profile updated.", "success")
                return redirect(url_for("citizen_profile", citizen_id=citizen_id))
        return render_template(
            "citizens/form.html",
            title="Edit citizen",
            values=values,
            errors=errors,
            categories=CATEGORIES,
            genders=GENDERS,
            is_edit=True,
        )

    @app.post("/citizens/<citizen_id>/delete")
    def citizen_delete(citizen_id: str):
        with repositories.lock:
            repositories.citizens.delete(citizen_id)
        flash("Citizen profile deleted.", "success")
        return redirect(url_for("citizens_list"))

    @app.get("/schemes")
    def schemes_list():
        with repositories.lock:
            schemes = repositories.schemes.list()
        return render_template("schemes/list.html", schemes=schemes)

    @app.get("/schemes/<scheme_id>")
    def scheme_detail(scheme_id: str):
        with repositories.lock:
            scheme = repositories.schemes.get(scheme_id)
        return render_template("schemes/detail.html", scheme=scheme)

    @app.route("/schemes/new", methods=["GET", "POST"])
    def scheme_add():
        errors: dict[str, str] = {}
        values: dict[str, Any] = {"active": True, "criteria": {}}
        if request.method == "POST":
            values, errors = _parse_scheme_form(request.form)
            if not errors:
                with repositories.lock:
                    repositories.schemes.add(Scheme(**values))
                flash("Scheme added.", "success")
                return redirect(url_for("schemes_list"))
        return render_template(
            "schemes/form.html",
            title="Add scheme",
            values=values,
            errors=errors,
            departments=DEPARTMENTS,
            is_edit=False,
        )

    @app.route("/schemes/<scheme_id>/edit", methods=["GET", "POST"])
    def scheme_edit(scheme_id: str):
        with repositories.lock:
            scheme = repositories.schemes.get(scheme_id)
        values: dict[str, Any] = vars(scheme).copy()
        errors: dict[str, str] = {}
        if request.method == "POST":
            values, errors = _parse_scheme_form(request.form)
            values["scheme_id"] = scheme_id
            if not errors:
                with repositories.lock:
                    repositories.schemes.update(scheme_id, **values)
                flash("Scheme updated.", "success")
                return redirect(url_for("scheme_detail", scheme_id=scheme_id))
        return render_template(
            "schemes/form.html",
            title="Edit scheme",
            values=values,
            errors=errors,
            departments=DEPARTMENTS,
            is_edit=True,
        )

    @app.post("/schemes/<scheme_id>/delete")
    def scheme_delete(scheme_id: str):
        with repositories.lock:
            repositories.schemes.delete(scheme_id)
        flash("Scheme deleted.", "success")
        return redirect(url_for("schemes_list"))

    @app.get("/eligibility")
    def eligibility_check():
        citizen_id = request.args.get("citizen_id", "").strip()
        with repositories.lock:
            citizens = repositories.citizens.list()
            schemes = repositories.schemes.list()
            selected_citizen = None
            results = []
            if citizen_id:
                try:
                    selected_citizen = repositories.citizens.get(citizen_id)
                    results = [
                        (scheme, check_eligibility(selected_citizen, scheme))
                        for scheme in schemes
                    ]
                except RecordNotFoundError as error:
                    flash(str(error), "danger")
        return render_template(
            "eligibility.html",
            citizens=citizens,
            selected_citizen=selected_citizen,
            selected_citizen_id=citizen_id,
            results=results,
        )

    @app.route("/apply", methods=["GET", "POST"])
    def apply_for_scheme():
        with repositories.lock:
            citizens = repositories.citizens.list()
            schemes = repositories.schemes.list()
        selected_citizen_id = request.values.get("citizen_id", "").strip()
        selected_scheme_id = request.values.get("scheme_id", "").strip()

        if request.method == "POST":
            if not selected_citizen_id or not selected_scheme_id:
                flash("Choose both a citizen and a scheme.", "danger")
            else:
                try:
                    with repositories.lock:
                        application = application_service.apply(
                            selected_citizen_id, selected_scheme_id
                        )
                    flash(
                        f"Application submitted successfully. Reference: "
                        f"{application.reference}",
                        "success",
                    )
                    return redirect(
                        url_for(
                            "application_detail",
                            reference=application.reference,
                        )
                    )
                except NotEligibleError as error:
                    flash(str(error), "danger")
                except SchemeClosedError as error:
                    flash(str(error), "warning")
                except DuplicateRecordError as error:
                    flash(str(error), "warning")
                except RecordNotFoundError as error:
                    flash(str(error), "danger")

        return render_template(
            "apply.html",
            citizens=citizens,
            schemes=schemes,
            selected_citizen_id=selected_citizen_id,
            selected_scheme_id=selected_scheme_id,
        )

    @app.get("/applications")
    def applications_list():
        status_filter = request.args.get("status", "").strip()
        scheme_filter = request.args.get("scheme_id", "").strip()
        reference_query = request.args.get("reference", "").strip()
        reference_error = ""
        reference_match = None
        if reference_query:
            if not validate_application_ref(reference_query):
                reference_error = (
                    "Application reference must match APP-YYYY-NNNNNN."
                )
            else:
                try:
                    reference_match = application_service.get_by_reference(
                        reference_query
                    )
                except RecordNotFoundError:
                    reference_error = (
                        f"No application was found for {reference_query}."
                    )

        with repositories.lock:
            applications = repositories.applications.list()
            schemes = repositories.schemes.list()
            scheme_names = {scheme.scheme_id: scheme.name for scheme in schemes}
            if status_filter:
                applications = [
                    item for item in applications if item.status == status_filter
                ]
            if scheme_filter:
                applications = [
                    item for item in applications if item.scheme_id == scheme_filter
                ]
        return render_template(
            "applications/list.html",
            applications=applications,
            schemes=schemes,
            scheme_names=scheme_names,
            statuses=("Submitted", "Under Review", "Approved", "Rejected"),
            status_filter=status_filter,
            scheme_filter=scheme_filter,
            reference_query=reference_query,
            reference_error=reference_error,
            reference_match=reference_match,
        )

    @app.get("/applications/<reference>")
    def application_detail(reference: str):
        if not validate_application_ref(reference):
            flash("Application reference must match APP-YYYY-NNNNNN.", "danger")
            return redirect(url_for("applications_list"))
        with repositories.lock:
            application = application_service.get_by_reference(reference)
            citizen = repositories.citizens.get(application.citizen_id)
            scheme = repositories.schemes.get(application.scheme_id)
        return render_template(
            "applications/detail.html",
            application=application,
            citizen=citizen,
            scheme=scheme,
        )

    @app.post("/applications/<reference>/status")
    def application_status_update(reference: str):
        new_status = request.form.get("status", "").strip()
        remarks = request.form.get("remarks", "").strip()
        try:
            with repositories.lock:
                application_service.update_status(reference, new_status, remarks)
            flash(f"Application status updated to {new_status}.", "success")
        except (InvalidStatusTransitionError, ValidationError, RecordNotFoundError) as error:
            flash(str(error), "danger")
        return redirect(url_for("application_detail", reference=reference))

    @app.route("/grievances/new", methods=["GET", "POST"])
    def grievance_submit():
        with repositories.lock:
            citizens = repositories.citizens.list()
        values = {
            "citizen_id": request.values.get("citizen_id", "").strip(),
            "department": request.values.get("department", "").strip(),
            "category": request.values.get("category", "").strip(),
            "description": request.values.get("description", "").strip(),
            "priority": request.values.get("priority", "").strip(),
        }
        error = ""
        if request.method == "POST":
            if not all(
                values[field] for field in ("citizen_id", "department", "category", "description")
            ):
                error = "Complete all required fields before submitting."
            else:
                try:
                    with repositories.lock:
                        grievance = grievance_manager.submit(
                            citizen_id=values["citizen_id"],
                            department=values["department"],
                            category=values["category"],
                            description=values["description"],
                            priority=values["priority"] or None,
                        )
                    flash(
                        f"Grievance submitted. Reference: {grievance.reference}. "
                        f"Priority: {grievance.priority}.",
                        "success",
                    )
                    return redirect(
                        url_for(
                            "grievance_detail",
                            reference=grievance.reference,
                        )
                    )
                except GovPortalError as exception:
                    error = str(exception)
        return render_template(
            "grievances/form.html",
            citizens=citizens,
            departments=sorted(grievance_manager.valid_departments),
            priorities=grievance_manager.PRIORITY_LEVELS,
            values=values,
            error=error,
        )

    @app.get("/grievances")
    def grievances_list():
        department_filter = request.args.get("department", "").strip()
        status_filter = request.args.get("status", "").strip()
        priority_filter = request.args.get("priority", "").strip()
        reference_query = request.args.get("reference", "").strip()
        reference_error = ""
        reference_match = None

        if reference_query:
            if not validate_grievance_ref(reference_query):
                reference_error = "Grievance reference must match GRV-YYYY-NNNNNN."
            else:
                with repositories.lock:
                    try:
                        reference_match = repositories.grievances.get(reference_query)
                    except RecordNotFoundError:
                        reference_error = f"No grievance was found for {reference_query}."

        with repositories.lock:
            grievances = repositories.grievances.list()
            if department_filter:
                grievances = [
                    item
                    for item in grievances
                    if item.department == department_filter
                ]
            if status_filter:
                grievances = [
                    item for item in grievances if item.status == status_filter
                ]
            if priority_filter:
                grievances = [
                    item for item in grievances if item.priority == priority_filter
                ]
            if reference_match:
                grievances = [
                    item
                    for item in grievances
                    if item.reference == reference_match.reference
                ]
        return render_template(
            "grievances/list.html",
            grievances=grievances,
            departments=sorted(grievance_manager.valid_departments),
            statuses=("Open", "In Progress", "Resolved", "Closed"),
            priorities=grievance_manager.PRIORITY_LEVELS,
            department_filter=department_filter,
            status_filter=status_filter,
            priority_filter=priority_filter,
            reference_query=reference_query,
            reference_error=reference_error,
            reference_match=reference_match,
        )

    @app.get("/grievances/queue")
    def grievance_queue():
        with repositories.lock:
            queue_size = sum(grievance_manager.queue_counts().values())
            queued_grievances = grievance_manager.peek_queue(queue_size)
            counts = grievance_manager.queue_counts()
            actionable_grievances = [
                grievance
                for grievance in grievance_manager.index.values()
                if grievance.status in {"In Progress", "Resolved"}
            ]
        return render_template(
            "grievances/queue.html",
            queued_grievances=queued_grievances,
            counts=counts,
            actionable_grievances=actionable_grievances,
        )

    @app.post("/grievances/queue/process-next")
    def grievance_process_next():
        with repositories.lock:
            grievance = grievance_manager.next_grievance()
        if grievance is None:
            flash("There are no open grievances in the queue.", "info")
        else:
            flash(
                f"Grievance {grievance.reference} is now In Progress.",
                "success",
            )
        return redirect(url_for("grievance_queue"))

    @app.post("/grievances/<reference>/resolve")
    def grievance_resolve(reference: str):
        note = request.form.get("note", "").strip()
        if not note:
            flash("Enter a resolution note.", "danger")
            return redirect(url_for("grievance_queue"))
        with repositories.lock:
            grievance_manager.resolve(reference, note)
        flash(f"Grievance {reference} resolved.", "success")
        return redirect(url_for("grievance_queue"))

    @app.post("/grievances/<reference>/close")
    def grievance_close(reference: str):
        with repositories.lock:
            grievance_manager.close(reference)
        flash(f"Grievance {reference} closed.", "success")
        return redirect(url_for("grievance_queue"))

    @app.get("/grievances/<reference>")
    def grievance_detail(reference: str):
        if not validate_grievance_ref(reference):
            flash("Grievance reference must match GRV-YYYY-NNNNNN.", "danger")
            return redirect(url_for("grievances_list"))
        with repositories.lock:
            grievance = repositories.grievances.get(reference)
            citizen = repositories.citizens.get(grievance.citizen_id)
        return render_template(
            "grievances/detail.html",
            grievance=grievance,
            citizen=citizen,
        )

    @app.get("/analytics")
    def analytics_dashboard():
        data_dir = app.config["DATA_DIR"]
        report_sections = []

        def table_data(frame):
            display_frame = frame.reset_index() if frame.index.name else frame
            return {
                "columns": [str(column) for column in display_frame.columns],
                "rows": display_frame.fillna("").to_dict(orient="records"),
                "empty": display_frame.empty,
            }

        with repositories.lock:
            dataframes = [
                ("Applications per scheme", portal_analytics.applications_per_scheme(data_dir)),
                ("Approval rate per scheme", portal_analytics.approval_rate_per_scheme(data_dir)),
                ("Application status counts", portal_analytics.status_counts(data_dir)),
                ("Applications by month", portal_analytics.applications_by_month(data_dir)),
                ("Income bands", portal_analytics.income_band_distribution(data_dir)),
                ("Grievances by category", portal_analytics.grievances_by_category(data_dir)),
                ("Grievances by department", portal_analytics.grievances_by_department(data_dir)),
                ("Resolution rate per department", portal_analytics.resolution_rate_per_department(data_dir)),
                ("Pending backlog by priority", portal_analytics.pending_backlog_by_priority(data_dir)),
            ]
            for heading, frame in dataframes:
                report_sections.append(
                    {"heading": heading, "tables": [table_data(frame)]}
                )

            age_stats = portal_analytics.applicant_age_stats(data_dir)
            age_frame = (
                pd.DataFrame(
                    [
                        {"statistic": "Count", "value": age_stats["count"]},
                        {"statistic": "Mean", "value": age_stats["mean"]},
                        {"statistic": "Standard deviation", "value": age_stats["std"]},
                        *[
                            {"statistic": f"{percentile}th percentile", "value": value}
                            for percentile, value in age_stats["percentiles"].items()
                        ],
                    ]
                )
                if age_stats["count"]
                else pd.DataFrame(columns=["statistic", "value"])
            )
            report_sections.insert(
                4,
                {"heading": "Applicant age stats", "tables": [table_data(age_frame)]},
            )

            resolution_stats = portal_analytics.resolution_time_stats(data_dir)
            overall = resolution_stats["overall"]
            overall_rows = (
                [
                    {"statistic": "Count", "value": overall["count"]},
                    {"statistic": "Mean days", "value": overall["mean"]},
                    {"statistic": "Median days", "value": overall["median"]},
                    {"statistic": "90th percentile days", "value": overall["p90"]},
                    {"statistic": "Maximum days", "value": overall["max"]},
                ]
                if overall["count"]
                else []
            )
            report_sections.insert(
                8,
                {
                    "heading": "Resolution time stats",
                    "tables": [
                        table_data(pd.DataFrame(overall_rows, columns=["statistic", "value"])),
                        table_data(resolution_stats["by_department"]),
                    ],
                    "table_headings": ["Overall", "By department"],
                },
            )

        return render_template("analytics.html", sections=report_sections)

    @app.get("/reports")
    def reports_page():
        citizen_id = request.args.get("citizen_id", "").strip()
        with repositories.lock:
            citizen_report = citizen_application_report(
                citizen_id or None,
                data_dir=app.config["DATA_DIR"],
                reports_dir=app.config["REPORTS_DIR"],
            )
            grievance_report = department_grievance_summary(
                data_dir=app.config["DATA_DIR"],
                reports_dir=app.config["REPORTS_DIR"],
            )

        def report_table(frame):
            return {
                "columns": [str(column) for column in frame.columns],
                "rows": frame.fillna("").to_dict(orient="records"),
                "empty": frame.empty,
            }

        return render_template(
            "reports.html",
            citizen_id=citizen_id,
            citizen_report=report_table(citizen_report),
            grievance_report=report_table(grievance_report),
        )

    @app.get("/reports/download/<report_name>/<file_format>")
    def download_report(report_name: str, file_format: str):
        stems = {
            "citizen-applications": "citizen_application_report",
            "department-grievances": "department_grievance_summary",
        }
        if report_name not in stems or file_format not in {"csv", "json", "txt"}:
            abort(404)
        filename = f"{stems[report_name]}.{file_format}"
        return send_from_directory(
            app.config["REPORTS_DIR"],
            filename,
            as_attachment=True,
        )

    @app.route("/scraper", methods=["GET", "POST"])
    def scraper_page():
        url = request.values.get("url", "").strip()
        with repositories.lock:
            result = scrape_website(url or None)
        return render_template("scraper.html", url=url, result=result)

    return app


def main() -> None:
    """Run the development server with the configured single-threaded mode."""
    app = create_app()
    app.run(host="127.0.0.1", port=5000, threaded=False, use_reloader=False)


if __name__ == "__main__":
    main()
