"""
tools/db_tool.py — Agno Toolkit wrapping the db.py database layer.

Agents use this toolkit to persist jobs and check application history
without directly importing db.py.
"""
from __future__ import annotations

import logging

from agno.tools import Toolkit

import db
from models import JobListing

logger = logging.getLogger(__name__)


class DBTool(Toolkit):
    """Agno Toolkit that exposes the SQLite database operations to agents."""

    name: str = "db_tool"

    def __init__(self) -> None:
        super().__init__(name=self.name)
        self.register(self.save_job)
        self.register(self.mark_applied)
        self.register(self.is_already_applied)

    def save_job(self, job: JobListing) -> None:
        """Persist a JobListing to the database (upsert).

        Args:
            job: A fully populated JobListing instance to save.
        """
        logger.debug("DBTool.save_job called for job_id=%s", job.id)
        db.save_job(job)

    def mark_applied(self, job_id: str, status: str) -> None:
        """Record the outcome of an application attempt.

        Args:
            job_id: Unique job identifier that must already exist in the jobs table.
            status: One of 'applied', 'failed', 'manual_needed', 'skip'.
        """
        logger.debug("DBTool.mark_applied job_id=%s status=%s", job_id, status)
        db.mark_applied(job_id, status)

    def is_already_applied(self, job_id: str) -> bool:
        """Check whether a job has already been applied to.

        Args:
            job_id: Unique job identifier to look up.

        Returns:
            True if an application record exists, False otherwise.
        """
        result = db.is_already_applied(job_id)
        logger.debug("DBTool.is_already_applied job_id=%s -> %s", job_id, result)
        return result
