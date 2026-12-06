# Government Scheme and Public Grievance Management System

This project is a file-backed Flask website for managing citizen profiles, government schemes, applications, and public grievances. It checks scheme eligibility, processes grievances by priority, and provides analytics and downloadable reports. It can extract public scheme details and announcements from permitted websites, while also providing a bundled local sample page. Records are stored in CSV, JSON, and text files without a SQL database.

## Problem statement coverage

| Requirement | Implementation |
|---|---|
| Maintain citizen profiles, schemes, applications, and grievance records | Dataclasses in `govt_portal/models.py`; file-backed CRUD repositories in `govt_portal/storage.py`; website pages at `/citizens`, `/schemes`, `/applications`, and `/grievances` |
| Check citizen eligibility against predefined scheme conditions | `govt_portal/eligibility.py`; website checker at `/eligibility`; application eligibility enforcement in `govt_portal/applications.py` |
| Manage grievances with queues and priority-based processing | `govt_portal/grievances.py` (`GrievanceManager`); submission and queue pages at `/grievances/new` and `/grievances/queue` |
| Extract scheme details, eligibility criteria, and public announcements from permitted government websites | `govt_portal/scraper.py`; `/scraper`; local fallback fixture `govt_portal/data/sample_government_page.html` |
| Validate citizen IDs, email addresses, phone numbers, and application/grievance references | Regex validators and free-text extractors in `govt_portal/validators.py`; used by registration, application, and grievance workflows |
| Analyze application, grievance, and resolution statistics using Pandas and NumPy | `govt_portal/analytics.py`; table view at `/analytics` |
| Generate citizen application reports and department-wise grievance summaries | `govt_portal/reports.py`; tables and CSV/JSON/TXT downloads at `/reports` |
| Store records and reports in CSV, JSON, and text formats | `govt_portal/storage.py` for record storage; `govt_portal/reports.py` for report exports; see [Data files](#data-files) |

## Folder structure

```text
.
├── README.md
├── requirements.txt
└── govt_portal/
    ├── __init__.py
    ├── analytics.py
    ├── app.py
    ├── applications.py
    ├── demo_stage3.py
    ├── demo_stage4.py
    ├── eligibility.py
    ├── exceptions.py
    ├── grievances.py
    ├── models.py
    ├── reports.py
    ├── scraper.py
    ├── storage.py
    ├── validators.py
    ├── data/
    │   ├── citizens.csv
    │   ├── applications.csv
    │   ├── schemes.json
    │   ├── grievances.json
    │   ├── activity_log.txt
    │   ├── announcements.txt
    │   ├── sample_government_page.html
    │   ├── scraped_schemes.json
    │   └── scraped_eligibility.csv
    ├── reports_output/
    │   ├── citizen_application_report.{csv,json,txt}
    │   └── department_grievance_summary.{csv,json,txt}
    ├── static/
    │   └── style.css
    ├── templates/
    │   ├── base.html
    │   ├── dashboard.html
    │   ├── eligibility.html
    │   ├── apply.html
    │   ├── analytics.html
    │   ├── reports.html
    │   ├── scraper.html
    │   ├── citizens/
    │   ├── schemes/
    │   ├── applications/
    │   └── grievances/
    └── tests/
        ├── test_app.py
        ├── test_eligibility_applications.py
        ├── test_foundation.py
        ├── test_grievances.py
        └── test_stage4.py
```

The application creates missing data and report directories as needed. The scraper-generated files are written when scraping runs.

## Data files

| File | Format | Contents |
|---|---|---|
| `govt_portal/data/citizens.csv` | CSV | Citizen profiles |
| `govt_portal/data/applications.csv` | CSV | Scheme applications and their status history fields |
| `govt_portal/data/schemes.json` | JSON | Government schemes and eligibility criteria |
| `govt_portal/data/grievances.json` | JSON | Grievance details, priority, status, and resolution data |
| `govt_portal/data/activity_log.txt` | TXT | Timestamped append-only activity log |
| `govt_portal/data/announcements.txt` | TXT | Public announcements used by the dashboard and scraper |
| `govt_portal/data/sample_government_page.html` | HTML | Bundled local scraper fallback page |
| `govt_portal/data/scraped_schemes.json` | JSON | Scheme details extracted by the scraper |
| `govt_portal/data/scraped_eligibility.csv` | CSV | Scraped eligibility criteria by scheme |
| `govt_portal/reports_output/citizen_application_report.csv` | CSV | Exported citizen application report |
| `govt_portal/reports_output/citizen_application_report.json` | JSON | Exported citizen application report |
| `govt_portal/reports_output/citizen_application_report.txt` | TXT | Human-readable citizen application report |
| `govt_portal/reports_output/department_grievance_summary.csv` | CSV | Exported department-wise grievance summary |
| `govt_portal/reports_output/department_grievance_summary.json` | JSON | Exported department-wise grievance summary |
| `govt_portal/reports_output/department_grievance_summary.txt` | TXT | Human-readable department-wise grievance summary |

## Grievance queue data structures

The queue and its in-memory index are managed by `GrievanceManager` in `govt_portal/grievances.py`.

| Structure | Use |
|---|---|
| `collections.deque` | Stores the intake FIFO order for open grievances. |
| `heapq` priority queue | Processes the highest-priority grievance first, using a sequence number to keep older grievances ahead when priorities match. |
| `dict` index | Looks up grievance records by reference without searching the queues. |
| `set` of valid departments | Checks department membership against the allowed department names. |

## Regular-expression patterns

Patterns below are the validation patterns from `govt_portal/validators.py`; `^` and `$` constrain the whole input.

| Value | Pattern | Explanation |
|---|---|---|
| Citizen ID | `^CIT\d{8}$` | Requires `CIT` followed by exactly eight digits. |
| Indian phone | `^[6-9]\d{9}$` | Requires ten digits, with the first digit from 6 through 9. |
| Email | `^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$` | Checks for a local part, `@`, and one or more valid-looking domain labels. |
| Application reference | `^APP-\d{4}-\d{6}$` | Requires `APP-`, a four-digit year, and a six-digit sequence. |
| Grievance reference | `^GRV-\d{4}-\d{6}$` | Requires `GRV-`, a four-digit year, and a six-digit sequence. |

## Setup and run on Windows

From the project root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Run the website:

```powershell
python -m govt_portal.app
```

The website is available at `http://127.0.0.1:5000`.

Run the test suite:

```powershell
python -m pytest govt_portal/tests -q
```

## Website pages

| Page | URL | Purpose |
|---|---|---|
| Dashboard | `/` | Record counts, grievance queue size, and recent announcements |
| Citizens | `/citizens` | List, register, view, edit, and delete citizen profiles |
| Schemes | `/schemes` | List, view, add, edit, and delete schemes |
| Eligibility checker | `/eligibility` | Check a citizen against available schemes |
| Apply | `/apply` | Submit a scheme application |
| Applications | `/applications` | Search/filter applications, view details, and update status |
| Submit grievance | `/grievances/new` | Submit a grievance with suggested or selected priority |
| Grievances | `/grievances` | Filter and search grievances and view their details |
| Grievance queue | `/grievances/queue` | View processing order and counts; process, resolve, and close grievances |
| Analytics | `/analytics` | View application and grievance statistics as tables |
| Reports | `/reports` | View and download citizen and department grievance reports |
| Web scraper | `/scraper` | Retrieve scheme and announcement information |

## Responsible scraping

The scraper checks the target site's `robots.txt` before requesting a page and sends a descriptive User-Agent with a request timeout. If the URL is blank, access is disallowed, or retrieval fails, it uses the bundled `govt_portal/data/sample_government_page.html` instead. Only scrape public pages that you are permitted to access, and respect the website's usage rules.
