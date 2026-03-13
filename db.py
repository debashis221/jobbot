"""
db.py — Thread-safe SQLite database layer for job-bot.

WAL mode is enabled for better concurrent read performance.
A threading.Lock guards all write operations so the module is safe to use
from the scheduler loop and any background threads.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from models import JobListing

logger = logging.getLogger(__name__)

DB_PATH = Path("job_bot.db")
_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    """Return a new SQLite connection with WAL mode and FK enforcement enabled."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _init_db() -> None:
    """Create tables if they don't already exist (idempotent)."""
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id           TEXT PRIMARY KEY,
                title        TEXT NOT NULL,
                company      TEXT NOT NULL,
                url          TEXT NOT NULL,
                source       TEXT NOT NULL,
                score        INTEGER NOT NULL DEFAULT 0,
                cover_letter TEXT NOT NULL DEFAULT '',
                scraped_at   TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS applications (
                job_id     TEXT PRIMARY KEY REFERENCES jobs(id),
                applied_at TEXT NOT NULL,
                status     TEXT NOT NULL
            );
            """
        )
    logger.debug("Database tables verified / created at %s", DB_PATH)


# Initialise tables at import time
_init_db()


def save_job(job: JobListing) -> None:
    """Upsert a JobListing into the jobs table.

    Args:
        job: The JobListing to persist. Uses INSERT OR REPLACE so re-runs are safe.
    """
    scraped_at = datetime.now(timezone.utc).isoformat()
    sql = """
        INSERT OR REPLACE INTO jobs
            (id, title, company, url, source, score, cover_letter, scraped_at)
        VALUES
            (:id, :title, :company, :url, :source, :score, :cover_letter, :scraped_at)
    """
    params: dict[str, Any] = {
        "id": job.id,
        "title": job.title,
        "company": job.company,
        "url": job.url,
        "source": job.source,
        "score": job.score,
        "cover_letter": job.cover_letter,
        "scraped_at": scraped_at,
    }
    try:
        with _lock:
            with _connect() as conn:
                conn.execute(sql, params)
        logger.debug("Saved job %s (%s @ %s)", job.id, job.title, job.company)
    except sqlite3.Error as exc:
        logger.error("Failed to save job %s: %s", job.id, exc)
        raise


def mark_applied(job_id: str, status: str) -> None:
    """Insert or replace the application record for a job.

    Args:
        job_id: The job's unique identifier (must exist in jobs table).
        status: One of 'applied', 'failed', 'manual_needed', 'skip'.
    """
    applied_at = datetime.now(timezone.utc).isoformat()
    sql = """
        INSERT OR REPLACE INTO applications (job_id, applied_at, status)
        VALUES (:job_id, :applied_at, :status)
    """
    try:
        with _lock:
            with _connect() as conn:
                conn.execute(sql, {"job_id": job_id, "applied_at": applied_at, "status": status})
        logger.debug("Marked job %s as '%s'", job_id, status)
    except sqlite3.Error as exc:
        logger.error("Failed to mark job %s applied: %s", job_id, exc)
        raise


def is_already_applied(job_id: str) -> bool:
    """Return True if this job already has an application record.

    Args:
        job_id: The job's unique identifier.

    Returns:
        True if the job_id exists in the applications table, False otherwise.
    """
    sql = "SELECT 1 FROM applications WHERE job_id = ? LIMIT 1"
    with _connect() as conn:
        row = conn.execute(sql, (job_id,)).fetchone()
    return row is not None


def get_all_applications() -> list[dict[str, Any]]:
    """Return all application records joined with job details.

    Returns:
        List of dicts with keys: job_id, title, company, url, source, score,
        applied_at, status.
    """
    sql = """
        SELECT
            a.job_id,
            j.title,
            j.company,
            j.url,
            j.source,
            j.score,
            a.applied_at,
            a.status
        FROM applications a
        JOIN jobs j ON j.id = a.job_id
        ORDER BY a.applied_at DESC
    """
    with _connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [dict(row) for row in rows]
