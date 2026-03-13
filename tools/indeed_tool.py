"""
tools/indeed_tool.py — Agno Toolkit that scrapes job listings from Indeed.

Uses async Playwright (headless Chromium) to load search results, then
BeautifulSoup/lxml to parse job cards. Each job detail page is visited
to capture the full description. tenacity handles transient network errors.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import random
from urllib.parse import urljoin, urlencode

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, Page
from tenacity import retry, stop_after_attempt, wait_exponential

from agno.tools import Toolkit

logger = logging.getLogger(__name__)

_BASE_URL = "https://www.indeed.com/jobs"
_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
_VIEWPORT = {"width": 1280, "height": 800}


def _job_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:12]  # noqa: S324 — non-security use


class IndeedTool(Toolkit):
    """Scrapes job listings from Indeed for a given title and location."""

    name: str = "indeed_scraper"
    description: str = "Scrapes job listings from Indeed"

    def __init__(self) -> None:
        super().__init__(name=self.name)
        self.register(self.scrape)

    def scrape(self, job_title: str, location: str, max_results: int = 20) -> list[dict]:
        """Scrape Indeed for jobs matching the given title and location.

        Args:
            job_title: Job title to search for (e.g. 'Backend Engineer').
            location: Location string (e.g. 'Remote' or 'New York, NY').
            max_results: Maximum number of listings to return.

        Returns:
            List of dicts with keys: id, title, company, location, description,
            url, source.
        """
        return asyncio.run(self._async_scrape(job_title, location, max_results))

    async def _async_scrape(
        self, job_title: str, location: str, max_results: int
    ) -> list[dict]:
        results: list[dict] = []
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent=_USER_AGENT,
                viewport=_VIEWPORT,
            )
            page = await context.new_page()
            try:
                search_url = (
                    f"{_BASE_URL}?{urlencode({'q': job_title, 'l': location})}"
                )
                logger.debug("Indeed: loading search URL %s", search_url)
                await self._load_page(page, search_url)

                html = await page.content()
                soup = BeautifulSoup(html, "lxml")
                cards = soup.select("div.job_seen_beacon, div[data-testid='job-card']")
                logger.debug("Indeed: found %d job cards for '%s'", len(cards), job_title)

                for card in cards[:max_results]:
                    try:
                        job = await self._parse_card(page, card)
                        if job:
                            results.append(job)
                            await asyncio.sleep(random.uniform(1.5, 3.5))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Indeed: skipping card due to error: %s", exc)
            finally:
                await browser.close()

        logger.debug("Indeed: returning %d jobs for '%s'", len(results), job_title)
        return results

    async def _parse_card(self, page: Page, card) -> dict | None:  # type: ignore[type-arg]
        """Extract job details from a single search result card."""
        title_el = card.select_one("h2.jobTitle a, a[data-testid='job-title-link']")
        if not title_el:
            return None

        title = title_el.get_text(strip=True)
        href = title_el.get("href", "")
        url = urljoin("https://www.indeed.com", href)
        company_el = card.select_one(
            "span[data-testid='company-name'], span.companyName"
        )
        company = company_el.get_text(strip=True) if company_el else "Unknown"
        location_el = card.select_one(
            "div[data-testid='text-location'], div.companyLocation"
        )
        location = location_el.get_text(strip=True) if location_el else ""

        description = await self._fetch_description(page, url)

        return {
            "id": _job_id(url),
            "title": title,
            "company": company,
            "location": location,
            "description": description,
            "url": url,
            "source": "indeed",
        }

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=10),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    async def _load_page(self, page: Page, url: str) -> None:
        await page.goto(url, wait_until="domcontentloaded", timeout=20_000)

    async def _fetch_description(self, page: Page, url: str) -> str:
        """Visit a job detail page and return the description text (max 3000 chars)."""
        try:
            await self._load_page(page, url)
            html = await page.content()
            soup = BeautifulSoup(html, "lxml")
            desc_el = soup.select_one(
                "div#jobDescriptionText, div[data-testid='jobsearch-JobComponent-description']"
            )
            text = desc_el.get_text(separator=" ", strip=True) if desc_el else ""
            return text[:3000]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Indeed: failed to fetch description from %s: %s", url, exc)
            return ""
