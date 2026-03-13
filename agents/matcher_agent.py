"""
agents/matcher_agent.py — Scores and ranks job listings against the candidate profile.

The LLM scores each job 0–100 based on skills match, experience level, and role
alignment. Results are then filtered by min_match_score, blacklisted companies,
and blacklisted keywords before being returned sorted by score descending.
"""

from __future__ import annotations

import json
import logging

from pydantic import TypeAdapter

from agno.agent import Agent

from libs.copilot import Copilot
from libs.lib import get_access_token_from_copilot
from models import CandidateProfile, Config, JobListing, MatchResult

logger = logging.getLogger(__name__)

_STRIP_PREFIXES = ("```json", "```")


def _strip_fences(text: str) -> str:
    text = text.strip()
    for prefix in _STRIP_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


def _is_blacklisted(job: JobListing, config: Config) -> bool:
    """Return True if the job matches any blacklist rule."""
    company_lower = job.company.lower()
    if any(b.lower() == company_lower for b in config.blacklist_companies):
        return True
    haystack = (job.title + " " + job.description).lower()
    return any(kw.lower() in haystack for kw in config.blacklist_keywords)


def score_and_rank(
    jobs: list[JobListing],
    profile: CandidateProfile,
    config: Config,
) -> list[JobListing]:
    """Score all job listings against the candidate profile and return ranked results.

    Args:
        jobs: Raw job listings from the scraper agent.
        profile: Parsed candidate profile.
        config: Application config (min_match_score, blacklists).

    Returns:
        Filtered, scored list sorted by score descending.
    """
    if not jobs:
        logger.info("Matcher: no jobs to score")
        return []

    agent = Agent(
        model=Copilot(
            id="gpt-4.1", api_key=get_access_token_from_copilot(), temperature=0.2
        ),
        instructions=(
            "You are a strict, objective job-match scorer. "
            "Score each job 0–100 based on how well it matches the candidate's "
            "skills, years of experience, and preferred job titles. "
            "Be conservative — only score above 80 for near-perfect matches. "
            "Return ONLY valid JSON. No markdown fences, no explanation."
        ),
        markdown=False,
    )

    # Send only the fields the LLM needs to keep the prompt compact
    jobs_payload = [
        {
            "id": j.id,
            "title": j.title,
            "company": j.company,
            "description": j.description[:800],
        }
        for j in jobs
    ]

    prompt = (
        f"Candidate profile:\n{profile.model_dump_json(indent=2)}\n\n"
        f"Jobs to score:\n{json.dumps(jobs_payload, indent=2)}\n\n"
        "For each job return a JSON array of objects with keys: id, score (int 0-100), reason (str).\n"
        "Scoring criteria:\n"
        "  - Skills overlap with candidate skills\n"
        "  - Job level matches years of experience\n"
        "  - Title alignment with candidate's preferred job titles\n"
        "Return ONLY valid JSON. No markdown fences, no explanation."
    )

    logger.info("Matcher agent: scoring %d jobs…", len(jobs))
    response = agent.run(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    logger.debug("Matcher agent raw response length: %d chars", len(raw))

    cleaned = _strip_fences(raw)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        logger.error("Matcher agent JSON parse error: %s\nRaw: %s", exc, raw)
        raise

    adapter: TypeAdapter[list[MatchResult]] = TypeAdapter(list[MatchResult])
    results = adapter.validate_python(parsed)

    # Build lookup map for fast merge
    score_map = {r.id: r for r in results}

    ranked: list[JobListing] = []
    for job in jobs:
        match = score_map.get(job.id)
        if match is None:
            logger.debug("Matcher: no score returned for job %s — skipping", job.id)
            continue

        job.score = match.score
        job.score_reason = match.reason

        if match.score < config.min_match_score:
            logger.debug(
                "Matcher: job %s scored %d < min %d — filtered out",
                job.id,
                match.score,
                config.min_match_score,
            )
            continue

        if _is_blacklisted(job, config):
            logger.debug("Matcher: job %s blacklisted — filtered out", job.id)
            continue

        ranked.append(job)

    ranked.sort(key=lambda j: j.score, reverse=True)
    logger.info(
        "Matcher agent: %d jobs passed filtering (min_score=%d)",
        len(ranked),
        config.min_match_score,
    )
    return ranked
