"""
models.py — Shared Pydantic v2 data models for job-bot.
All models use str_strip_whitespace to sanitise input automatically.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Config(BaseModel):
    """Validated application configuration loaded from config.json."""

    model_config = ConfigDict(str_strip_whitespace=True)

    jobs_per_day: int = Field(ge=1, le=100, default=10)
    job_titles: list[str] = Field(min_length=1)
    location: str
    min_match_score: int = Field(ge=0, le=100, default=70)
    phone: str = ""
    blacklist_companies: list[str] = Field(default_factory=list)
    blacklist_keywords: list[str] = Field(default_factory=list)


class JobListing(BaseModel):
    """A single job listing scraped from LinkedIn or Indeed."""

    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    title: str
    company: str
    location: str
    description: str
    url: str
    source: Literal["linkedin", "indeed"]
    score: int = 0
    score_reason: str = ""
    cover_letter: str = ""


class CandidateProfile(BaseModel):
    """Parsed candidate profile extracted from resume.txt by the resume agent."""

    model_config = ConfigDict(str_strip_whitespace=True)

    job_titles: list[str]
    skills: list[str]
    years_experience: int = Field(ge=0)
    preferred_location: str
    salary_min: int = Field(ge=0)
    summary: str


class MatchResult(BaseModel):
    """Score + reason returned by the matcher agent for a single job."""

    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    score: int = Field(ge=0, le=100)
    reason: str
