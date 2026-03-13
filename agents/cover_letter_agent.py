"""
agents/cover_letter_agent.py — Generates a tailored cover letter for a job.

Each cover letter is written by an LLM that receives the candidate's profile
and the specific job details. Output is plain text, 3 paragraphs.
"""

from __future__ import annotations

import logging

from agno.agent import Agent

from libs.copilot import Copilot
from libs.lib import get_access_token_from_copilot
from models import CandidateProfile, JobListing

logger = logging.getLogger(__name__)


def generate_cover_letter(job: JobListing, profile: CandidateProfile) -> str:
    """Generate a tailored cover letter for a specific job.

    Args:
        job: The target job listing (must have title, company, description,
             score_reason populated).
        profile: The candidate's parsed profile.

    Returns:
        A plain-text cover letter string (stripped of leading/trailing whitespace).
    """
    agent = Agent(
        model=Copilot(
            id="gpt-4.1",
            api_key=get_access_token_from_copilot(),
            temperature=0.2,
        ),
        instructions=(
            "You are an expert cover letter writer. "
            "Write a concise, highly specific cover letter in exactly 3 paragraphs. "
            "Rules:\n"
            "- Do NOT begin with 'I am writing to apply'.\n"
            "- Do NOT use filler phrases like 'I am excited to' or 'I believe I would be a great fit'.\n"
            "- Paragraph 1: Specific hook referencing the role and company.\n"
            "- Paragraph 2: 2–3 concrete achievements from the candidate's experience that are "
            "directly relevant to this role.\n"
            "- Paragraph 3: Short closing with a clear call to action.\n"
            "Output plain text only — no markdown, no headers."
        ),
        markdown=False,
    )

    top_skills = ", ".join(profile.skills[:8])
    prompt = (
        f"Job title: {job.title}\n"
        f"Company: {job.company}\n"
        f"Why this job matches: {job.score_reason}\n"
        f"Job description (excerpt): {job.description[:600]}\n\n"
        f"Candidate summary: {profile.summary}\n"
        f"Top skills: {top_skills}\n"
        f"Years of experience: {profile.years_experience}\n\n"
        "Write the 3-paragraph cover letter now."
    )

    logger.debug(
        "Cover letter agent: generating for '%s' at '%s'", job.title, job.company
    )
    response = agent.run(prompt)
    letter = response.content if hasattr(response, "content") else str(response)
    return letter.strip()
