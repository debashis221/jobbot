"""
agents/scraper_agent.py — Orchestrates LinkedIn and Indeed scrapers.

Calls the scraper tools directly in Python (no LLM needed for simple
"call tool A + B for each title, combine, deduplicate" logic).
Already-applied jobs are filtered out using the DB.
"""

from __future__ import annotations

import logging

from pydantic import TypeAdapter

import db
from models import CandidateProfile, Config, JobListing
from tools.indeed_tool import IndeedTool
from tools.linkedin_tool import LinkedInTool

logger = logging.getLogger(__name__)


def scrape_jobs(profile: CandidateProfile, config: Config) -> list[JobListing]:
    """Scrape LinkedIn and Indeed for all job titles in the candidate profile.

    Calls the scraper tools directly — no LLM overhead for what is a simple
    iteration + deduplication task.

    Args:
        profile: The parsed CandidateProfile from resume_agent.
        config: Application config loaded from config.json.

    Returns:
        Deduplicated list of JobListing objects not yet applied to.
    """
    indeed_tool = IndeedTool()
    linkedin_tool = LinkedInTool()

    adapter: TypeAdapter[list[JobListing]] = TypeAdapter(list[JobListing])
    seen: set[str] = set()
    all_jobs: list[JobListing] = []

    logger.info(
        "Scraper: searching %d job title(s) across Indeed + LinkedIn…",
        len(profile.job_titles),
    )

    for title in profile.job_titles:
        # --- Indeed ---
        try:
            logger.info("Scraper: Indeed — '%s' @ %s", title, config.location)
            raw_indeed = indeed_tool.scrape(
                job_title=title, location=config.location, max_results=20
            )
            indeed_jobs = adapter.validate_python(raw_indeed)
            for job in indeed_jobs:
                if job.id not in seen:
                    seen.add(job.id)
                    all_jobs.append(job)
            logger.info("Scraper: Indeed returned %d listings for '%s'", len(indeed_jobs), title)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Scraper: Indeed scrape failed for '%s': %s", title, exc)

        # --- LinkedIn ---
        try:
            logger.info("Scraper: LinkedIn — '%s' @ %s", title, config.location)
            raw_linkedin = linkedin_tool.scrape(
                job_title=title, location=config.location, limit=20
            )
            linkedin_jobs = adapter.validate_python(raw_linkedin)
            for job in linkedin_jobs:
                if job.id not in seen:
                    seen.add(job.id)
                    all_jobs.append(job)
            logger.info("Scraper: LinkedIn returned %d listings for '%s'", len(linkedin_jobs), title)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Scraper: LinkedIn scrape failed for '%s': %s", title, exc)

    logger.info("Scraper: collected %d raw listings (deduplicated)", len(all_jobs))

    # Filter out already-applied jobs
    filtered = [j for j in all_jobs if not db.is_already_applied(j.id)]
    logger.info(
        "Scraper: %d listings after filtering already-applied", len(filtered)
    )
    return filtered

