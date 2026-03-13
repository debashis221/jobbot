# job-bot

An AI-powered job application bot that scrapes LinkedIn and Indeed daily,
ranks matches against your resume, generates tailored cover letters, auto-applies,
and emails you a daily report.

Built with **Python 3.11+**, **Agno**, **OpenRouter (Claude Sonnet)**, and **uv**.

---

## Requirements

- Linux / macOS (Playwright-based automation)
- Python 3.11+
- [uv](https://docs.astral.sh/uv/) package manager

---

## Setup

### 1. Install uv

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. Install dependencies

```bash
cd job-bot
uv sync
```

### 3. Install Playwright browser

```bash
uv run playwright install chromium
```

### 4. Configure environment

```bash
cp .env.example .env
```

Edit `.env` and fill in:

| Variable              | Description                                               |
|-----------------------|-----------------------------------------------------------|
| `OPENROUTER_API_KEY`  | Get from https://openrouter.ai/keys                       |
| `LINKEDIN_EMAIL`      | Your LinkedIn account email                               |
| `LINKEDIN_PASSWORD`   | Your LinkedIn account password                            |
| `GMAIL_USER`          | Your Gmail address                                        |
| `GMAIL_APP_PASSWORD`  | Gmail App Password (not your main password) — [guide](https://myaccount.google.com/apppasswords) |
| `LOG_LEVEL`           | `DEBUG` / `INFO` / `WARNING` (default: `INFO`)            |

### 5. Add your resume

Replace `resume.txt` with your actual resume in plain text format.

### 6. Edit job preferences (optional)

Edit `config.json`:

```json
{
  "jobs_per_day": 10,
  "job_titles": ["Backend Engineer", "Python Developer"],
  "location": "Remote",
  "min_match_score": 70,
  "phone": "+1-555-000-0000",
  "blacklist_companies": ["Acme Staffing"],
  "blacklist_keywords": ["unpaid", "internship", "commission only"]
}
```

---

## Running

### Run once (pipeline now)

```bash
uv run python main.py
```

### Run on a daily schedule (09:00 local time)

```bash
uv run python scheduler.py
```

---

## Project Structure

```
job-bot/
├── pyproject.toml          # uv / project metadata, all dependencies
├── config.json             # Job search preferences
├── resume.txt              # Your resume in plain text
├── main.py                 # One-shot pipeline runner
├── scheduler.py            # Daily scheduler (09:00)
├── db.py                   # SQLite WAL database layer
├── models.py               # Pydantic v2 shared data models
├── agents/
│   ├── resume_agent.py     # Parses resume → CandidateProfile
│   ├── scraper_agent.py    # Orchestrates LinkedIn + Indeed scrapers
│   ├── matcher_agent.py    # Scores and ranks job matches
│   ├── cover_letter_agent.py  # Generates tailored cover letters
│   └── reporter_agent.py   # Sends daily email report
└── tools/
    ├── db_tool.py          # Agno Toolkit wrapping db.py
    ├── linkedin_tool.py    # LinkedIn scraper (Toolkit)
    ├── indeed_tool.py      # Indeed scraper (Toolkit)
    └── email_tool.py       # Gmail SMTP sender (Toolkit)
```

---

## Notes

- Jobs are never applied to twice — the SQLite `applications` table is checked first.
- The resume profile is cached in `.profile_cache.json` (SHA-256 keyed) to avoid redundant LLM calls.
- All LLM calls go through **OpenRouter** — no direct Anthropic API usage.
- All secrets come from `.env` — nothing is hardcoded.
