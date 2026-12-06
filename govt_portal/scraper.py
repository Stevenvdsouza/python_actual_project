"""Robots-aware scraping with a local fallback for permitted government pages."""

import csv
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup


DATA_DIR = Path(__file__).parent / "data"
SAMPLE_HTML_PATH = DATA_DIR / "sample_government_page.html"
USER_AGENT = "GovPortalInfoBot/1.0 (public scheme information)"
REQUEST_TIMEOUT = 10


def _read_sample_html() -> str:
    """Load the bundled HTML used when a live page is unavailable."""
    return SAMPLE_HTML_PATH.read_text(encoding="utf-8")


def _parse_html(html: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Extract scheme information and dated announcements from page HTML."""
    soup = BeautifulSoup(html, "html.parser")
    schemes: list[dict[str, Any]] = []
    for section in soup.select(".scheme"):
        name = section.select_one(".scheme-name")
        description = section.select_one(".description")
        benefits = section.select_one(".benefits")
        if name is None:
            continue
        schemes.append(
            {
                "scheme_id": section.get("data-scheme-id", ""),
                "name": name.get_text(" ", strip=True),
                "description": (
                    description.get_text(" ", strip=True)
                    if description is not None
                    else ""
                ),
                "benefits": (
                    benefits.get_text(" ", strip=True)
                    if benefits is not None
                    else ""
                ),
                "eligibility": [
                    item.get_text(" ", strip=True)
                    for item in section.select(".eligibility li")
                ],
            }
        )

    announcements: list[dict[str, str]] = []
    for article in soup.select(".announcement"):
        published = article.select_one("time")
        message = article.select_one("p")
        if published is None or message is None:
            continue
        announcements.append(
            {
                "date": published.get("datetime", published.get_text(" ", strip=True)),
                "text": message.get_text(" ", strip=True),
            }
        )
    return schemes, announcements


def _robots_allow(url: str) -> bool:
    """Fetch and evaluate the origin's robots.txt for this user agent."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = RobotFileParser()
    parser.set_url(robots_url)
    request = urllib.request.Request(
        robots_url, headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        parser.parse(response.read().decode("utf-8", errors="replace").splitlines())
    return parser.can_fetch(USER_AGENT, url)


def _write_outputs(
    schemes: list[dict[str, Any]], announcements: list[dict[str, str]]
) -> None:
    """Write all scraper outputs under the package data directory."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "scraped_schemes.json").write_text(
        json.dumps(schemes, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with (DATA_DIR / "scraped_eligibility.csv").open(
        "w", encoding="utf-8", newline=""
    ) as file:
        writer = csv.DictWriter(
            file, fieldnames=["scheme_id", "scheme_name", "eligibility"]
        )
        writer.writeheader()
        for scheme in schemes:
            writer.writerow(
                {
                    "scheme_id": scheme["scheme_id"],
                    "scheme_name": scheme["name"],
                    "eligibility": " | ".join(scheme["eligibility"]),
                }
            )
    (DATA_DIR / "announcements.txt").write_text(
        "".join(
            f"{announcement['date']}: {announcement['text']}\n"
            for announcement in announcements
        ),
        encoding="utf-8",
    )


def scrape_website(url: str | None = None) -> dict[str, Any]:
    """Scrape a permitted page, falling back locally on errors or blank URLs.

    Scraper output is persisted alongside the bundled sample page. Failures to
    access the network or output files are reported in the returned message.
    """
    source = "local sample"
    message = "Using the bundled local government information sample."
    html: str | None = None

    if url and url.strip():
        try:
            if not _robots_allow(url):
                message = "The page is disallowed by robots.txt; using the local sample."
            else:
                response = requests.get(
                    url,
                    headers={"User-Agent": USER_AGENT},
                    timeout=REQUEST_TIMEOUT,
                )
                response.raise_for_status()
                html = response.text
                source = url
                message = "Successfully retrieved the permitted government page."
        except (requests.RequestException, OSError, urllib.error.URLError, ValueError) as error:
            message = (
                f"Could not retrieve the requested page ({error}); using the local sample."
            )

    if html is None:
        try:
            html = _read_sample_html()
        except OSError as error:
            return {
                "schemes": [],
                "announcements": [],
                "source": "local sample",
                "message": f"Could not read the local sample page: {error}",
            }

    try:
        schemes, announcements = _parse_html(html)
        try:
            _write_outputs(schemes, announcements)
        except OSError as error:
            message = f"{message} Output files could not be saved: {error}"
        return {
            "schemes": schemes,
            "announcements": announcements,
            "source": source,
            "message": message,
        }
    except Exception as error:
        return {
            "schemes": [],
            "announcements": [],
            "source": source,
            "message": f"Could not parse the page: {error}",
        }
