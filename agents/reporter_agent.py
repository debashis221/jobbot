"""
agents/reporter_agent.py — Generates and sends the daily job application report.

The agent is given a structured summary of today's applications and is instructed
to compose a clean, scannable email and send it using the EmailTool.
"""

from __future__ import annotations

import logging
from datetime import date

from agno.agent import Agent

from libs.copilot import Copilot
from libs.lib import get_access_token_from_copilot
from models import JobListing
from tools.email_tool import EmailTool

logger = logging.getLogger(__name__)


def send_report(
    applied_jobs: list[JobListing],
    failed_jobs: list[dict],
) -> None:
    """Compose and send the daily job application report via email.

    Args:
        applied_jobs: Jobs where auto-apply succeeded (status='applied').
        failed_jobs: Dicts with keys title, company, url, reason for jobs
                     that failed or required manual application.
    """
    email_tool = EmailTool()

    agent = Agent(
        model=Copilot(
            id="gpt-4.1", api_key=get_access_token_from_copilot(), temperature=0.2
        ),
        tools=[email_tool],
        instructions=(
            "You are a reporting assistant. "
            "Write a clean, scannable daily job application report, then use the "
            "email_sender tool to send it. "
            "Format rules:\n"
            "- Start with a one-line summary (N applied, N failed/manual).\n"
            "- List applied jobs as: Title — Company (Score: N) | URL\n"
            "- List failed/manual jobs as: Title — Company | URL | Reason\n"
            "- Keep it concise. No filler text.\n"
            "Do NOT return the report as your response — only call the email_sender tool."
        ),
        markdown=False,
    )

    today = date.today().isoformat()
    n_applied = len(applied_jobs)
    subject = f"Job Bot Report — {n_applied} applied today — {today}"

    applied_lines = (
        "\n".join(
            f"  • {j.title} — {j.company} (Score: {j.score}) | {j.url}"
            for j in applied_jobs
        )
        or "  None"
    )

    failed_lines = (
        "\n".join(
            f"  • {f.get('title', '?')} — {f.get('company', '?')} "
            f"| {f.get('url', '')} | {f.get('reason', '')}"
            for f in failed_jobs
        )
        or "  None"
    )

    prompt = (
        f"Date: {today}\n"
        f"Applied ({n_applied}):\n{applied_lines}\n\n"
        f"Failed / Manual ({len(failed_jobs)}):\n{failed_lines}\n\n"
        f"Email subject: {subject}\n\n"
        "Write the report and send it now using the email_sender tool."
    )

    logger.info(
        "Reporter agent: sending report — applied=%d failed=%d",
        n_applied,
        len(failed_jobs),
    )
    agent.run(prompt)
    logger.info("Reporter agent: report dispatched for %s", today)
