"""
scheduler.py — Runs the job-bot pipeline on a daily schedule at 09:00.

Keeps running indefinitely. Any unhandled exception from run_pipeline is
logged at CRITICAL level but does NOT crash the scheduler — the next
scheduled run will still fire.

Start with: uv run python scheduler.py
"""
from __future__ import annotations

import logging
import os
import time

import schedule
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)


def _safe_run_pipeline() -> None:
    """Wrapper that catches all exceptions so the scheduler loop never dies."""
    try:
        from main import run_pipeline  # imported here to avoid circular init at module level
        run_pipeline()
    except Exception as exc:  # noqa: BLE001
        logger.critical("Unhandled exception in run_pipeline: %s", exc, exc_info=True)


def main() -> None:
    schedule.every().day.at("09:00").do(_safe_run_pipeline)
    logger.info("Scheduler started — will run pipeline daily at 09:00")

    while True:
        schedule.run_pending()
        time.sleep(30)


if __name__ == "__main__":
    main()
