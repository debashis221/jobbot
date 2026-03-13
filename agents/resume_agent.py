"""
agents/resume_agent.py — Parses resume.txt into a CandidateProfile.

The parsed profile is cached in .profile_cache.json (keyed by SHA-256 hash
of resume.txt). On cache hit the LLM is not called, saving API cost.
Cache writes are atomic: written to a .tmp file then os.replace()'d.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from pydantic import ValidationError

from agno.agent import Agent
from agno.models.openrouter import OpenRouter

from libs.copilot import Copilot
from libs.lib import get_access_token_from_copilot
from models import CandidateProfile

logger = logging.getLogger(__name__)

_RESUME_PATH = Path("resume.txt")
_CACHE_PATH = Path(".profile_cache.json")
_CACHE_TMP = Path(".profile_cache.json.tmp")

_PROFILE_SCHEMA = """{
  "job_titles": ["list of job titles you are targeting"],
  "skills": ["list of technical skills"],
  "years_experience": 5,
  "preferred_location": "Remote",
  "salary_min": 120000,
  "summary": "Two-sentence professional summary."
}"""

_STRIP_PREFIXES = ("```json", "```")


def _strip_fences(text: str) -> str:
    """Remove markdown code fences that an LLM may accidentally include."""
    text = text.strip()
    for prefix in _STRIP_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def get_or_build_profile() -> CandidateProfile:
    """Return a CandidateProfile parsed from resume.txt.

    On first call (or when resume.txt changes) an LLM via OpenRouter is used
    to extract the profile. Subsequent calls return the cached result.

    Returns:
        A validated CandidateProfile instance.

    Raises:
        FileNotFoundError: If resume.txt does not exist.
        ValidationError: If the LLM response cannot be parsed into CandidateProfile.
    """
    if not _RESUME_PATH.exists():
        raise FileNotFoundError(
            f"resume.txt not found at {_RESUME_PATH.resolve()}. "
            "Please add your resume in plain text format."
        )

    resume_text = _RESUME_PATH.read_text(encoding="utf-8")
    current_hash = _sha256(resume_text)

    # --- Cache hit ---
    if _CACHE_PATH.exists():
        try:
            cached = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
            if cached.get("hash") == current_hash:
                logger.debug("Resume profile cache hit — skipping LLM call")
                return CandidateProfile.model_validate(cached["profile"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cache read failed, rebuilding profile: %s", exc)

    # --- Cache miss: call LLM ---
    logger.info("Building candidate profile from resume via LLM…")
    agent = Agent(
        model=Copilot(
            id="gpt-4.1", api_key=get_access_token_from_copilot()
        ),
        instructions=(
            "You are a resume parser. "
            "Return ONLY valid JSON matching the schema provided. "
            "No markdown fences, no explanation."
        ),
        markdown=False,
    )

    prompt = (
        f"Parse the following resume and return a JSON object matching this schema:\n"
        f"{_PROFILE_SCHEMA}\n\n"
        f"Resume:\n{resume_text}\n\n"
        "Return ONLY valid JSON. No markdown fences, no explanation."
    )

    response = agent.run(prompt)
    raw = response.content if hasattr(response, "content") else str(response)
    logger.debug("Resume agent raw response: %s", raw)

    cleaned = _strip_fences(raw)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        logger.error("Failed to parse resume agent JSON: %s\nRaw: %s", exc, raw)
        raise

    try:
        profile = CandidateProfile.model_validate(parsed)
    except ValidationError as exc:
        logger.error("CandidateProfile validation failed: %s", exc)
        raise

    # --- Atomic cache write ---
    payload = {"hash": current_hash, "profile": profile.model_dump()}
    _CACHE_TMP.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(_CACHE_TMP, _CACHE_PATH)
    logger.info("Candidate profile cached to %s", _CACHE_PATH)

    return profile
