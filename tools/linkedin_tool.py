"""
tools/linkedin_tool.py — Agno Toolkit that fetches job listings via the
unofficial linkedin-api library.

Prerequisites:
  Set LINKEDIN_EMAIL and LINKEDIN_PASSWORD in your .env file.
  Note: LinkedIn may trigger a CHALLENGE (bot-detection) on suspicious logins.
  Using an account that regularly logs in from the same machine reduces this risk.
"""
from __future__ import annotations

import hashlib
import logging
import os

from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential

from agno.tools import Toolkit

logger = logging.getLogger(__name__)


class LinkedInTool(Toolkit):
    """Fetches job listings using the unofficial linkedin-api library."""

    name: str = "linkedin_scraper"
    description: str = "Scrapes job listings from LinkedIn"

    def __init__(self) -> None:
        super().__init__(name=self.name)
        self.register(self.scrape)

    def scrape(self, job_title: str, location: str, limit: int = 20) -> list[dict]:
        """Search LinkedIn for jobs matching job_title and location.

        Args:
            job_title: Job title to search for (e.g. 'Python Developer').
            location: Location string (e.g. 'Remote' or 'New York').
            limit: Maximum number of results to return.

        Returns:
            List of dicts with keys: id, title, company, location, description,
            url, source. Deduplicated by id.
        """
        email = os.environ.get("LINKEDIN_EMAIL", "")
        password = os.environ.get("LINKEDIN_PASSWORD", "")
        if not email or not password:
            raise EnvironmentError(
                "LINKEDIN_EMAIL and LINKEDIN_PASSWORD must be set in your .env file."
            )

        try:
            from linkedin_api import Linkedin  # type: ignore[import-untyped]
        except ImportError as exc:
            raise ImportError(
                "linkedin-api is not installed. Run: uv add linkedin-api"
            ) from exc

        api = self._login(Linkedin, email, password)

        seen: set[str] = set()
        results: list[dict] = []

        raw_jobs = self._search_jobs(api, job_title, location, limit)
        for item in raw_jobs:
            try:
                job_id_raw = item.get("trackingUrn", item.get("entityUrn", "")).split(":")[-1]
                if not job_id_raw:
                    continue
                detail = self._get_job(api, job_id_raw)
                job = self._build_job(job_id_raw, detail)
                if job and job["id"] not in seen:
                    seen.add(job["id"])
                    results.append(job)
                    logger.debug(
                        "LinkedIn: scraped %s — %s @ %s",
                        job["id"], job["title"], job["company"],
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("LinkedIn: skipping listing due to error: %s", exc)

        logger.debug("LinkedIn: returning %d jobs for '%s'", len(results), job_title)
        return results

    # ------------------------------------------------------------------
    # Retried helpers
    # ------------------------------------------------------------------

    @retry(
        wait=wait_exponential(multiplier=1, min=3, max=15),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    def _login(self, linkedin_cls: type, email: str, password: str):  # type: ignore[return]
        """Authenticate and return a Linkedin API client."""
        return linkedin_cls(email, password)

    @retry(
        wait=wait_exponential(multiplier=1, min=3, max=15),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    def _search_jobs(self, api, job_title: str, location: str, limit: int) -> list[dict]:
        return api.search_jobs(keywords=job_title, location_name=location, limit=limit)  # type: ignore[no-any-return]

    @retry(
        wait=wait_exponential(multiplier=1, min=3, max=15),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    def _get_job(self, api, job_id: str) -> dict:
        return api.get_job(job_id)  # type: ignore[no-any-return]

    # ------------------------------------------------------------------
    # Normalisation
    # ------------------------------------------------------------------

    def _build_job(self, raw_id: str, detail: dict) -> dict | None:
        url = f"https://www.linkedin.com/jobs/view/{raw_id}/"
        job_id = hashlib.md5(url.encode()).hexdigest()[:12]  # noqa: S324 — non-security use

        title: str = detail.get("title", "")
        company: str = (
            detail.get("companyDetails", {})
            .get("com.linkedin.voyager.deco.jobs.web.shared.WebCompactJobPostingCompany", {})
            .get("companyResolutionResult", {})
            .get("name", "Unknown")
        )
        location_str: str = detail.get("formattedLocation", "")
        desc_html: str = detail.get("description", {}).get("text", "")
        soup = BeautifulSoup(desc_html, "lxml")
        description = soup.get_text(separator=" ", strip=True)[:3000]

        return {
            "id": job_id,
            "title": title,
            "company": company,
            "location": location_str,
            "description": description,
            "url": url,
            "source": "linkedin",
        }

