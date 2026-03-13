Build a fully working, production-ready AI-powered job application bot in Python using the Agno framework.

## Goal
A bot that runs every day, scrapes LinkedIn and Indeed for jobs matching my resume,
uses AI to rank the best matches, writes tailored cover letters, auto-applies,
and emails me a daily report.

## Tech Stack
- Python 3.11+ managed with **uv** (use `uv` for all dependency and project management — never pip)
- Agno framework for all AI agents (`uv add agno`)
- **OpenRouter** as the LLM gateway — model id `anthropic/claude-sonnet-4-5` via `agno.models.openrouter.OpenRouter`
- Playwright + BeautifulSoup for scraping and auto-applying
- linkedin-api (unofficial) for LinkedIn
- SQLite via sqlite3 (WAL mode, thread-safe) for storing jobs and applications
- Pydantic v2 for all data models and config validation
- schedule library for daily automation
- smtplib for email reports
- python-dotenv for environment variables
- Standard library `logging` for all output — no bare `print()` statements in production paths
- tenacity for retry logic on network/API calls

## Package Management — uv Only
- Initialise the project with `uv init job_bot` which creates `pyproject.toml`
- All dependencies go in `pyproject.toml` under `[project] dependencies`
- Install with `uv sync`
- Run scripts with `uv run python main.py` or `uv run python scheduler.py`
- Never generate a `requirements.txt`; use `pyproject.toml` exclusively
- Lock file `uv.lock` must be committed; add `__pycache__/`, `*.pyc`, `.env`, `job_bot.db`, `.profile_cache.json` to `.gitignore`

## Project Structure to Create
job_bot/
├── pyproject.toml
├── .env.example
├── .gitignore
├── README.md
├── resume.txt                  (placeholder)
├── resume.pdf                  (placeholder)
├── main.py
├── scheduler.py
├── db.py
├── models.py                   (Pydantic data models)
├── agents/
│   ├── __init__.py
│   ├── resume_agent.py
│   ├── scraper_agent.py
│   ├── matcher_agent.py
│   ├── cover_letter_agent.py
│   └── reporter_agent.py
└── tools/
    ├── __init__.py
    ├── linkedin_tool.py
    ├── indeed_tool.py
    ├── db_tool.py
    └── email_tool.py

## Detailed Requirements

### pyproject.toml
```toml
[project]
name = "job-bot"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "agno>=1.0",
    "openai>=1.0",          # OpenRouter uses the OpenAI-compatible SDK
    "playwright>=1.40",
    "beautifulsoup4>=4.12",
    "linkedin-api>=2.0",
    "pydantic>=2.0",
    "pydantic-settings>=2.0",
    "python-dotenv>=1.0",
    "schedule>=1.2",
    "tenacity>=8.2",
    "lxml>=5.0",
]

[tool.uv]
dev-dependencies = ["ruff>=0.4", "pyright>=1.1"]
```

### .env.example
```
OPENROUTER_API_KEY=
LINKEDIN_EMAIL=
LINKEDIN_PASSWORD=
GMAIL_USER=
GMAIL_APP_PASSWORD=
LOG_LEVEL=INFO
```

### models.py
- Define all shared Pydantic v2 models:
  - `Config` — validated from config.json using `model_validate`; fields: `jobs_per_day: int`, `job_titles: list[str]`, `location: str`, `min_match_score: int` (0–100), `phone: str`, `blacklist_companies: list[str]`, `blacklist_keywords: list[str]`
  - `JobListing` — fields: `id: str`, `title: str`, `company: str`, `location: str`, `description: str`, `url: str`, `source: Literal["linkedin", "indeed"]`, `score: int = 0`, `score_reason: str = ""`, `cover_letter: str = ""`
  - `CandidateProfile` — fields: `job_titles: list[str]`, `skills: list[str]`, `years_experience: int`, `preferred_location: str`, `salary_min: int`, `summary: str`
  - `MatchResult` — fields: `id: str`, `score: int`, `reason: str`
- All models inherit from `pydantic.BaseModel`
- Use `model_config = ConfigDict(str_strip_whitespace=True)` on each model

### config.json
```json
{
  "jobs_per_day": 10,
  "job_titles": ["Backend Engineer", "Python Developer"],
  "location": "Remote",
  "min_match_score": 70,
  "phone": "",
  "blacklist_companies": [],
  "blacklist_keywords": ["unpaid", "internship", "commission only"]
}
```

### db.py
- Module-level logger: `logger = logging.getLogger(__name__)`
- Connect to `job_bot.db` with `check_same_thread=False`; enable WAL mode (`PRAGMA journal_mode=WAL`) and foreign keys on every new connection using a connection factory
- Use a `threading.Lock` around all write operations
- Create two tables on first run if they don't exist:
  - `jobs`: `id TEXT PRIMARY KEY`, `title TEXT`, `company TEXT`, `url TEXT`, `source TEXT`, `score INTEGER`, `cover_letter TEXT`, `scraped_at TEXT`
  - `applications`: `job_id TEXT PRIMARY KEY REFERENCES jobs(id)`, `applied_at TEXT`, `status TEXT`
- Typed functions (use `JobListing` model where appropriate):
  - `save_job(job: JobListing) -> None` — upsert using `INSERT OR REPLACE`
  - `mark_applied(job_id: str, status: str) -> None`
  - `is_already_applied(job_id: str) -> bool`
  - `get_all_applications() -> list[dict]`
- Log every DB write at DEBUG level; log errors at ERROR level

### tools/db_tool.py
- Agno `Toolkit` subclass wrapping `db.py`
- `name = "db_tool"`
- Register methods: `save_job`, `mark_applied`, `is_already_applied`
- Each method has a full docstring with param/return description

### tools/indeed_tool.py
- Agno `Toolkit` subclass
- `name = "indeed_scraper"`
- `description = "Scrapes job listings from Indeed"`
- Uses `async_playwright` via `asyncio.run()` inside the sync `run()` method; use headless Chromium with a realistic user-agent header and `viewport={"width": 1280, "height": 800}`
- Parses job cards using BeautifulSoup with the `lxml` parser: extract title, company, location, relative url (resolve to absolute)
- Visits each job URL to get the full description text (truncate to 3000 chars)
- Uses `tenacity.retry` with `wait_exponential(min=2, max=10)` and `stop_after_attempt(3)` on page loads
- Random sleep `random.uniform(1.5, 3.5)` seconds between job-detail fetches
- Returns `list[dict]` matching `JobListing` field names; `id` = first 12 chars of `hashlib.md5(url.encode()).hexdigest()`, `source="indeed"`
- Log each scraped job at DEBUG; log skip/errors at WARNING
- Silently skip individual jobs on exception; continue to next

### tools/linkedin_tool.py
- Agno `Toolkit` subclass
- `name = "linkedin_scraper"`
- `description = "Scrapes job listings from LinkedIn"`
- Reads `LINKEDIN_EMAIL` and `LINKEDIN_PASSWORD` from env; raise `EnvironmentError` with a clear message if either is missing
- Uses `linkedin-api`: `Linkedin(email, password)`
- Calls `api.search_jobs(keywords=title, location_name=location, limit=20)` for each job title
- For each result calls `api.get_job(job_id)` to get description; extract plain text from HTML using BeautifulSoup
- Uses `tenacity.retry` with `wait_exponential(min=3, max=15)` and `stop_after_attempt(3)` around API calls
- Returns `list[dict]` in same format as `indeed_tool` with `source="linkedin"`
- Deduplicates within the returned list by `id` before returning
- Log each scraped job at DEBUG; silently skip on per-job exceptions

### tools/email_tool.py
- Agno `Toolkit` subclass
- `name = "email_sender"`
- `description = "Sends an email with the provided subject and body"`
- Uses `smtplib.SMTP` with Gmail (`smtp.gmail.com`, port 587, STARTTLS)
- Reads `GMAIL_USER` and `GMAIL_APP_PASSWORD` from env; raise `EnvironmentError` if missing
- `run(subject: str, body: str) -> str` — returns `"sent"` on success
- Uses `email.mime.multipart.MIMEMultipart` and `email.mime.text.MIMEText` (plain + UTF-8)
- Wraps SMTP interaction in `with smtplib.SMTP(...) as server:` context manager
- Uses `tenacity.retry` with `stop_after_attempt(3)` and `wait_fixed(5)` on the send call
- Log success at INFO; log failure at ERROR (do not log the password)

### agents/resume_agent.py
- Module logger: `logger = logging.getLogger(__name__)`
- `get_or_build_profile() -> CandidateProfile`
- Read `resume.txt` via `pathlib.Path`; raise `FileNotFoundError` with a helpful message if missing
- Compute SHA-256 hash (not MD5) of content for cache key
- Cache file: `.profile_cache.json` with keys `hash` and `profile`
- If cache is valid, return `CandidateProfile.model_validate(cached["profile"])`
- Otherwise create an Agno `Agent`:
  - `model=OpenRouter(id="anthropic/claude-sonnet-4-5")`
  - `instructions`: "You are a resume parser. Return ONLY valid JSON matching the schema. No markdown, no explanation."
  - Single `run()` call with prompt containing the full resume text and the exact JSON schema expected
- Strip any accidental markdown fences from `response.content` before `json.loads()`
- Validate with `CandidateProfile.model_validate(parsed)`; on `ValidationError` log and re-raise
- Save `{"hash": ..., "profile": profile.model_dump()}` atomically (write to `.profile_cache.json.tmp` then `os.replace`)
- Return `CandidateProfile`

### agents/scraper_agent.py
- `scrape_jobs(profile: CandidateProfile, config: Config) -> list[JobListing]`
- Create Agno `Agent` with LinkedIn and Indeed `Toolkit` instances attached
- `model=OpenRouter(id="anthropic/claude-sonnet-4-5")`
- Prompt: instruct agent to call both tools for every job title in profile, combine results, deduplicate by `id`, return JSON array
- Parse agent response as `list[JobListing]` using `TypeAdapter(list[JobListing]).validate_python(parsed)`
- Filter out jobs where `db.is_already_applied(job.id)` is True
- Return filtered `list[JobListing]`

### agents/matcher_agent.py
- `score_and_rank(jobs: list[JobListing], profile: CandidateProfile, config: Config) -> list[JobListing]`
- Create Agno `Agent`:
  - `model=OpenRouter(id="anthropic/claude-sonnet-4-5")`
  - `instructions`: "Score strictly and objectively. Return ONLY valid JSON. No markdown, no explanation."
- Prompt: provide candidate profile JSON, list of job dicts (id, title, company, description first 800 chars), and scoring criteria
- Expected response: JSON array of `MatchResult` objects `[{id, score, reason}]`
- Validate with `TypeAdapter(list[MatchResult]).validate_python(parsed)`
- Filter: `score >= config.min_match_score`, company not in `config.blacklist_companies` (case-insensitive), no blacklist keyword in title+description (case-insensitive)
- Merge `score` and `score_reason` back into corresponding `JobListing` objects (match on `id`)
- Return list sorted by `score` descending

### agents/cover_letter_agent.py
- `generate_cover_letter(job: JobListing, profile: CandidateProfile) -> str`
- Create Agno `Agent`:
  - `model=OpenRouter(id="anthropic/claude-sonnet-4-5")`
  - `instructions`: "Write a concise, tailored cover letter in 3 paragraphs. Be specific. Do not begin with 'I am writing to apply'. No filler phrases."
- Prompt includes: candidate summary, top 8 skills, years of experience, job title, company, score reason, first 600 chars of description
- Strip leading/trailing whitespace from `response.content`
- Return as plain string

### agents/reporter_agent.py
- `send_report(applied_jobs: list[JobListing], failed_jobs: list[dict]) -> None`
- Create Agno `Agent` with `email_tool` `Toolkit` attached:
  - `model=OpenRouter(id="anthropic/claude-sonnet-4-5")`
  - `instructions`: "Write a clean, scannable report. Use the email_sender tool to send it. Do not return the report text; just send it."
- Prompt includes: count of applied and failed jobs, applied list (title, company, score, url), failed list (title, company, url, reason)
- Subject format: `"Job Bot Report — {N} applied today — {date}"`
- Log at INFO on success

### main.py
- Top-level: `logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")`
- Load `.env` with `load_dotenv()`, then load and validate `config.json` into `Config`
- `apply_to_job(job: JobListing, config: Config) -> Literal["applied", "failed", "manual_needed", "skip"]`
  - Return `"skip"` immediately if `db.is_already_applied(job.id)`
  - Use `sync_playwright()` context manager; `browser = chromium.launch(headless=True)`; always close browser/context in `finally`
  - Use a realistic user-agent and viewport on every browser context
  - LinkedIn path:
    - Navigate to `job.url`; wait for load state `"networkidle"` with timeout 15 000 ms
    - Look for "Easy Apply" button by `aria-label` or text; if not found return `"manual_needed"`
    - Click, wait for modal (`[data-test-modal]` or similar selector); fill phone if `config.phone` and an input matching `[name*=phone]` is visible
    - Loop up to 5 steps: click "Next" if present, else click "Submit application"; break on submit
    - Return `"applied"` on success
  - Indeed path:
    - Navigate to `job.url`; check final URL domain — if not `indeed.com` return `"manual_needed"`
    - Click "Apply now"; if redirect leaves `indeed.com` return `"manual_needed"`
    - Fill basic visible fields; submit; return `"applied"`
  - All exceptions → log at ERROR → return `"failed"`
- `run_pipeline() -> None`
  1. `profile = get_or_build_profile()`
  2. `jobs = scrape_jobs(profile, config)` — log count
  3. `ranked = score_and_rank(jobs, profile, config)` — log count after filtering
  4. Take `ranked[:config.jobs_per_day]`
  5. For each job: `cover_letter = generate_cover_letter(job, profile)`; set `job.cover_letter = cover_letter`; `result = apply_to_job(job, config)`; `db.save_job(job)`; `db.mark_applied(job.id, result)`; collect into applied/failed/manual lists
  6. `send_report(applied, failed)`
  7. Log summary at INFO: applied N, failed N, manual N, skipped N
- `if __name__ == "__main__": run_pipeline()`

### scheduler.py
- `logging.basicConfig` same format as `main.py`
- Uses `schedule` library: `schedule.every().day.at("09:00").do(run_pipeline)`
- Logs "Scheduler started — will run pipeline daily at 09:00" at INFO
- Infinite loop: `schedule.run_pending(); time.sleep(30)` (30s granularity is sufficient)
- Catch and log any unhandled exception from `run_pipeline` at CRITICAL level without crashing the scheduler

## Code Style Rules
- Full type annotations on every function signature and class attribute
- Use `logging.getLogger(__name__)` in every module; never use bare `print()` in non-CLI paths
- All agents use `model=OpenRouter(id="anthropic/claude-sonnet-4-5")`
- OpenRouter requires `OPENROUTER_API_KEY` env var; Agno's `OpenRouter` model reads it automatically
- All LLM prompts expecting JSON must end with: "Return ONLY valid JSON. No markdown fences, no explanation."
- Strip markdown fences (` ```json ... ``` `) from LLM responses before `json.loads()`
- Wrap every `json.loads()` in `try/except json.JSONDecodeError` and log the raw response at DEBUG before raising
- Use `pathlib.Path` for all file system operations
- Use Pydantic `TypeAdapter` for validating parsed JSON lists
- Atomic file writes: write to a `.tmp` file, then `os.replace()` to the target
- All network/API calls must use `tenacity.retry` with exponential backoff
- `__init__.py` files in `agents/` and `tools/` packages must re-export public symbols
- Production secrets come only from env vars — never from config.json

## README.md Setup Instructions
1. Install uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`
2. `cd job_bot && uv sync`
3. `uv run playwright install chromium`
4. `cp .env.example .env` — fill in `OPENROUTER_API_KEY`, LinkedIn, Gmail credentials
5. Add your resume text to `resume.txt`
6. `uv run python scheduler.py`  — or run once: `uv run python main.py`

## Do Not
- Do not use pip, conda, or requirements.txt — use uv and pyproject.toml only
- Do not use LangChain
- Do not call the Anthropic API directly — all LLM calls go through OpenRouter
- Do not use any paid scraping APIs
- Do not hardcode any credentials or secrets
- Do not apply to the same job twice — always check db first
- Do not use bare `print()` in agent/tool code — use `logging`
- Do not use MD5 for security-sensitive hashing — use SHA-256