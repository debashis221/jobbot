"""
main.py — Top-level pipeline runner for job-bot.

Loads config, orchestrates all agents (resume → scrape → rank → cover letter →
apply), persists results to the DB, and sends the daily email report.

Run once:   uv run python main.py
Scheduled:  uv run python scheduler.py
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

import db
from agents.cover_letter_agent import generate_cover_letter
from agents.matcher_agent import score_and_rank
from agents.reporter_agent import send_report
from agents.resume_agent import get_or_build_profile
from agents.scraper_agent import scrape_jobs
from models import Config, JobListing

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
load_dotenv()
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
_CONFIG_PATH = Path("config.json")

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
_VIEWPORT = {"width": 1280, "height": 800}

ApplyResult = Literal["applied", "failed", "manual_needed", "skip"]


def _load_config() -> Config:
    raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    return Config.model_validate(raw)


# ---------------------------------------------------------------------------
# Auto-apply logic
# ---------------------------------------------------------------------------

def _try_linkedin_apply(page, job: JobListing, config: Config) -> ApplyResult:
    """Attempt LinkedIn Easy Apply flow."""
    try:
        page.goto(job.url, wait_until="networkidle", timeout=15_000)
    except Exception as exc:
        logger.warning("LinkedIn: page load timed out for %s: %s", job.url, exc)
        return "failed"

    # Locate Easy Apply button
    easy_apply = (
        page.get_by_role("button", name="Easy Apply")
        or page.locator("[aria-label*='Easy Apply']").first
    )
    try:
        easy_apply.wait_for(timeout=5_000)
    except Exception:
        logger.debug("LinkedIn: no Easy Apply button found for %s", job.url)
        return "manual_needed"

    easy_apply.click()

    # Wait for the application modal
    try:
        page.locator("[data-test-modal], .jobs-easy-apply-modal").wait_for(timeout=8_000)
    except Exception:
        logger.warning("LinkedIn: modal did not appear for %s", job.url)
        return "failed"

    # Fill phone number if field is visible and config has a phone
    if config.phone:
        phone_input = page.locator("input[name*='phone'], input[id*='phone']").first
        try:
            phone_input.wait_for(timeout=2_000)
            if phone_input.is_visible():
                phone_input.fill(config.phone)
        except Exception:
            pass  # phone field not present — continue

    # Step through the multi-page modal (up to 5 steps)
    submitted = False
    for step in range(5):
        try:
            submit_btn = page.get_by_role("button", name="Submit application")
            submit_btn.wait_for(timeout=2_000)
            submit_btn.click()
            submitted = True
            logger.debug("LinkedIn: submitted application at step %d for %s", step, job.url)
            break
        except Exception:
            pass

        try:
            next_btn = page.get_by_role("button", name="Next")
            next_btn.wait_for(timeout=2_000)
            next_btn.click()
        except Exception:
            logger.debug("LinkedIn: no Next/Submit at step %d — stopping", step)
            break

    return "applied" if submitted else "failed"


def _try_indeed_apply(page, job: JobListing) -> ApplyResult:
    """Attempt Indeed Apply flow."""
    try:
        page.goto(job.url, wait_until="domcontentloaded", timeout=15_000)
    except Exception as exc:
        logger.warning("Indeed: page load failed for %s: %s", job.url, exc)
        return "failed"

    # If we were redirected off Indeed, it's an external application
    if "indeed.com" not in page.url:
        logger.debug("Indeed: redirected off Indeed for %s", job.url)
        return "manual_needed"

    # Look for Apply Now button
    try:
        apply_btn = page.get_by_role("button", name="Apply now")
        apply_btn.wait_for(timeout=5_000)
        apply_btn.click()
    except Exception:
        logger.debug("Indeed: no 'Apply now' button for %s", job.url)
        return "manual_needed"

    # Check if clicking navigated away from Indeed
    page.wait_for_load_state("domcontentloaded", timeout=8_000)
    if "indeed.com" not in page.url:
        return "manual_needed"

    # Fill basic visible text inputs (name, email, phone) where possible
    for selector in [
        "input[name*='name']:visible",
        "input[type='email']:visible",
        "input[name*='phone']:visible",
    ]:
        try:
            el = page.locator(selector).first
            if el.is_visible():
                el.fill(el.input_value() or "")  # leave existing values
        except Exception:
            pass

    # Submit
    try:
        submit = page.get_by_role("button", name="Submit").first
        submit.wait_for(timeout=5_000)
        submit.click()
        return "applied"
    except Exception:
        logger.debug("Indeed: could not find Submit button for %s", job.url)
        return "manual_needed"


def apply_to_job(job: JobListing, config: Config) -> ApplyResult:
    """Auto-apply to a single job using Playwright.

    Args:
        job: The job to apply to. Must have url and source populated.
        config: Application config (phone, etc.).

    Returns:
        'applied'       — submitted successfully
        'skip'          — already in DB
        'manual_needed' — no Easy Apply / external redirect
        'failed'        — unhandled exception or missing UI element
    """
    if db.is_already_applied(job.id):
        logger.debug("apply_to_job: skip — already applied to %s", job.id)
        return "skip"

    browser = None
    context = None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=_USER_AGENT,
                viewport=_VIEWPORT,
            )
            page = context.new_page()

            if job.source == "linkedin":
                result = _try_linkedin_apply(page, job, config)
            else:
                result = _try_indeed_apply(page, job)

            logger.info(
                "apply_to_job: %s — %s @ %s → %s",
                job.id, job.title, job.company, result,
            )
            return result

    except Exception as exc:
        logger.error(
            "apply_to_job: unhandled exception for job %s (%s): %s",
            job.id, job.url, exc,
        )
        return "failed"
    finally:
        if context:
            try:
                context.close()
            except Exception:
                pass
        if browser:
            try:
                browser.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def run_pipeline() -> None:
    """Execute the full daily job-application pipeline."""
    config = _load_config()
    logger.info("=== Job Bot pipeline starting ===")

    # 1. Parse resume → profile
    profile = get_or_build_profile()
    logger.info("Profile ready: %s (%d yrs exp)", profile.job_titles, profile.years_experience)

    # 2. Scrape jobs
    jobs = scrape_jobs(profile, config)
    logger.info("Scraped %d new job listings", len(jobs))
    if not jobs:
        logger.info("No new jobs found — pipeline complete")
        return

    # 3. Score & rank
    ranked = score_and_rank(jobs, profile, config)
    logger.info("%d jobs passed scoring threshold (%d%%)", len(ranked), config.min_match_score)
    if not ranked:
        logger.info("No jobs above min_match_score — pipeline complete")
        return

    # 4. Take top N
    batch = ranked[: config.jobs_per_day]
    logger.info("Processing top %d jobs this run", len(batch))

    # 5. Cover letter → apply → persist
    applied: list[JobListing] = []
    failed: list[dict] = []
    skipped = 0

    for job in batch:
        # Generate cover letter
        try:
            job.cover_letter = generate_cover_letter(job, profile)
            logger.debug("Cover letter generated for %s", job.id)
        except Exception as exc:
            logger.error("Cover letter generation failed for %s: %s", job.id, exc)
            job.cover_letter = ""

        # Auto-apply
        result = apply_to_job(job, config)

        # Persist regardless of outcome so we never re-process
        db.save_job(job)
        db.mark_applied(job.id, result)

        if result == "applied":
            applied.append(job)
        elif result == "skip":
            skipped += 1
        elif result == "manual_needed":
            failed.append({
                "title": job.title,
                "company": job.company,
                "url": job.url,
                "reason": "manual_needed",
            })
        else:  # failed
            failed.append({
                "title": job.title,
                "company": job.company,
                "url": job.url,
                "reason": "auto-apply failed",
            })

    # 6. Send report
    try:
        send_report(applied, failed)
    except Exception as exc:
        logger.error("Failed to send daily report: %s", exc)

    # 7. Summary
    logger.info(
        "=== Pipeline complete — applied: %d | failed/manual: %d | skipped: %d ===",
        len(applied), len(failed), skipped,
    )


if __name__ == "__main__":
    run_pipeline()
