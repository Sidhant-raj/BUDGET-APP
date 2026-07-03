# Budgetly — Personal Budget Tracker

A modern, colorful budget tracking web app built with FastAPI + vanilla JS.

## Features
- Sign in / register with a username and password (accounts + all data stored in SQLite; each person's transactions, categories, and budget are private to them)
- Searchable "type to find or create" category picker in the transaction form — no more hunting through a dropdown
- Month selector is driven by the backend: it only lists months you actually have data in, and defaults to the current month if you're brand new
- Set a monthly budget (auto-carries forward to future months if unchanged)
- Live balance, spend, and remaining-budget tracking
- "Safe to spend per day" ring gauge that turns amber/red as you approach your limit
- Daily budget streak tracker (consecutive days under your daily allowance)
- Custom + editable predefined categories, each with its own optional monthly limit and progress bar
- Full transaction CRUD with search/filter by category, type, and description
- Recurring transactions (auto re-added each month)
- Analytics page: category donut chart, 6-month spend/income/budget trend chart, daily spending heatmap calendar, category leaderboard
- CSV export (per month or all-time)
- Light/dark mode, persisted across visits
- Configurable currency symbol

## Run it

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Then open http://localhost:8000 in your browser.

Data is stored locally in `budget.db` (SQLite) — created automatically on first run.

## Project structure
```
main.py               FastAPI app: auth, pages, JSON API
database.py            SQLite schema, seed data, password hashing, connection helper
templates/              Jinja2 HTML pages (login, dashboard, transactions, analytics, categories)
static/css/style.css    Design system + all styling
static/js/              common.js (shared utils, category picker) + one JS file per page
```

## Notes on accounts
- Passwords are hashed with PBKDF2-SHA256 (no plaintext storage).
- Sessions are signed cookies (30-day expiry); the signing secret is generated on first run and saved to `.session_secret` so you stay logged in across restarts. Delete that file to invalidate all sessions.
- This is designed for personal/local use. If you deploy it somewhere public, put it behind HTTPS.
