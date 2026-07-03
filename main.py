import calendar
import csv
import io
import json
import secrets
from pathlib import Path
from datetime import date, timedelta

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.requests import Request
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel, Field

from database import get_conn, init_db, hash_password, verify_password, seed_defaults_for_user

app = FastAPI(title="Budgetly")

init_db()

# Persist the session secret across restarts so people don't get logged out
# every time the server reloads.
SECRET_PATH = Path(__file__).parent / ".session_secret"
if SECRET_PATH.exists():
    SESSION_SECRET = SECRET_PATH.read_text().strip()
else:
    SESSION_SECRET = secrets.token_hex(32)
    SECRET_PATH.write_text(SESSION_SECRET)

app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="lax", max_age=60 * 60 * 24 * 30)

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def get_user_id(request: Request):
    return request.session.get("user_id")


def require_user_api(request: Request) -> int:
    uid = get_user_id(request)
    if not uid:
        raise HTTPException(401, "Please sign in to continue.")
    return uid


def require_user_page(request: Request):
    """Returns a RedirectResponse if not logged in, else None."""
    if not get_user_id(request):
        return RedirectResponse("/login")
    return None


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class AuthIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=4, max_length=128)


class CategoryIn(BaseModel):
    name: str
    icon: str = "💸"
    color: str = "#6C5CE7"
    kind: str = "expense"
    monthly_limit: float | None = None


class CategoryUpdate(BaseModel):
    name: str | None = None
    icon: str | None = None
    color: str | None = None
    monthly_limit: float | None = None


class TransactionIn(BaseModel):
    category_id: int
    amount: float = Field(gt=0)
    description: str = ""
    date: str
    type: str = "expense"
    is_recurring: bool = False


class TransactionUpdate(BaseModel):
    category_id: int | None = None
    amount: float | None = None
    description: str | None = None
    date: str | None = None
    type: str | None = None
    is_recurring: bool | None = None


class BudgetIn(BaseModel):
    month: str
    amount: float = Field(ge=0)


class SettingsIn(BaseModel):
    currency: str | None = None
    theme: str | None = None
    savings_goal: float | None = None


class OnboardingRecurringItem(BaseModel):
    name: str  # category name — created if it does not exist
    icon: str = "🔁"
    color: str = "#6C5CE7"
    amount: float = Field(gt=0)
    description: str = ""
    day: int | None = None  # day of month the recurring charge lands


class OnboardingIn(BaseModel):
    budget: float = Field(ge=0)
    savings_goal: float = Field(default=0, ge=0)
    recurring: list[OnboardingRecurringItem] = Field(default_factory=list)


class SavingsIn(BaseModel):
    savings_goal: float = Field(default=0, ge=0)


class SetupIn(BaseModel):
    budget: float = Field(ge=0)
    savings_goal: float = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def current_month() -> str:
    return date.today().strftime("%Y-%m")


def days_in_month(month: str) -> int:
    y, m = map(int, month.split("-"))
    return calendar.monthrange(y, m)[1]


def account_start_month(conn, user_id: int) -> str:
    """First calendar month this account can have real data in, derived from
    signup date. Recurring templates are anchored a month before signup as a
    storage detail (see api_onboarding_save) — this keeps that anchor month
    from ever surfacing as real, selectable data (e.g. a June entry for a
    user who signed up in July)."""
    row = conn.execute("SELECT created_at FROM users WHERE id=?", (user_id,)).fetchone()
    if row and row["created_at"]:
        return row["created_at"][:7]
    return current_month()


def get_budget_for_month(conn, user_id: int, month: str) -> float:
    row = conn.execute(
        "SELECT amount FROM budgets WHERE user_id=? AND month=?", (user_id, month)
    ).fetchone()
    if row:
        return row["amount"]
    row = conn.execute(
        "SELECT amount FROM budgets WHERE user_id=? AND month < ? ORDER BY month DESC LIMIT 1",
        (user_id, month),
    ).fetchone()
    return row["amount"] if row else 0.0


def get_setting(conn, user_id: int, key: str, default=""):
    row = conn.execute(
        "SELECT value FROM settings WHERE user_id=? AND key=?", (user_id, key)
    ).fetchone()
    return row["value"] if row else default


def apply_recurring(conn, user_id: int, month: str):
    # Never materialise recurring copies for a month before the account
    # existed — otherwise viewing/requesting a stale or out-of-range month
    # (e.g. leftover localStorage state) can spawn phantom transactions.
    if month < account_start_month(conn, user_id):
        return
    today = date.today()
    recs = conn.execute(
        "SELECT * FROM transactions WHERE user_id=? AND is_recurring=1", (user_id,)
    ).fetchall()
    seen_desc = set()
    for r in recs:
        key = (r["category_id"], r["description"], r["amount"])
        if key in seen_desc:
            continue
        seen_desc.add(key)
        skipped = conn.execute(
            "SELECT 1 FROM recurring_skips WHERE user_id=? AND category_id=? AND description=? AND amount=? AND month=?",
            (user_id, r["category_id"], r["description"], r["amount"], month),
        ).fetchone()
        if skipped:
            # The user explicitly marked this month's payment unpaid — don't
            # silently recreate it just because it's past its due date.
            continue
        day = min(int(r["date"].split("-")[2]), days_in_month(month))
        target_date = f"{month}-{day:02d}"
        if target_date > today.strftime("%Y-%m-%d"):
            continue
        # Dedup across the whole month (not just the scheduled day): if a copy
        # already exists in this month — e.g. the user marked it paid early on
        # a different day — don't insert a second one on the scheduled date.
        exists = conn.execute(
            "SELECT id FROM transactions WHERE user_id=? AND category_id=? AND description=? AND amount=? "
            "AND is_recurring=0 AND date LIKE ?",
            (user_id, r["category_id"], r["description"], r["amount"], f"{month}%"),
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO transactions (user_id, category_id, amount, description, date, type, is_recurring) "
                "VALUES (?,?,?,?,?,?,0)",
                (user_id, r["category_id"], r["amount"], r["description"], target_date, r["type"]),
            )


# ---------------------------------------------------------------------------
# Recurring / savings accounting
# ---------------------------------------------------------------------------
# Recurring transactions are stored as a "template" row (is_recurring=1) plus a
# monthly *copy* (is_recurring=0) that apply_recurring materialises. To avoid
# double-counting, "actual" spend/income figures always exclude the template
# rows (is_recurring=1). The copy rows are what show up in summaries & charts.
# ---------------------------------------------------------------------------

def recurring_committed(conn, user_id: int, kind: str = "expense") -> float:
    """Planned monthly total of recurring templates of a given kind."""
    row = conn.execute(
        "SELECT COALESCE(SUM(amount),0) s FROM transactions "
        "WHERE user_id=? AND is_recurring=1 AND type=?",
        (user_id, kind),
    ).fetchone()
    return row["s"]


def recurring_applied_on_day(conn, user_id: int, day_str: str) -> float:
    """Amount of recurring *copies* that landed on a specific date."""
    row = conn.execute(
        "SELECT COALESCE(SUM(t.amount),0) s FROM transactions t "
        "JOIN transactions r ON r.user_id=t.user_id AND r.is_recurring=1 "
        "  AND r.category_id=t.category_id AND r.description=t.description AND r.amount=t.amount "
        "WHERE t.user_id=? AND t.is_recurring=0 AND t.type='expense' AND t.date=?",
        (user_id, day_str),
    ).fetchone()
    return row["s"]


def recurring_applied_in_month(conn, user_id: int, month: str) -> float:
    """Amount of recurring *copies* that have landed in the given month."""
    row = conn.execute(
        "SELECT COALESCE(SUM(t.amount),0) s FROM transactions t "
        "JOIN transactions r ON r.user_id=t.user_id AND r.is_recurring=1 "
        "  AND r.category_id=t.category_id AND r.description=t.description AND r.amount=t.amount "
        "WHERE t.user_id=? AND t.is_recurring=0 AND t.type='expense' AND t.date LIKE ?",
        (user_id, f"{month}%"),
    ).fetchone()
    return row["s"]


def get_savings_goal(conn, user_id: int) -> float:
    raw = get_setting(conn, user_id, "savings_goal", "0")
    try:
        return max(float(raw or 0), 0.0)
    except (TypeError, ValueError):
        return 0.0


def is_onboarded(conn, user_id: int) -> bool:
    return get_setting(conn, user_id, "onboarded", "0") == "1"


def get_setup_month(conn, user_id: int) -> str:
    """The last month the user completed the per-month setup for."""
    return get_setting(conn, user_id, "setup_month", "")


def set_setup_month(conn, user_id: int, month: str):
    conn.execute(
        "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value",
        (user_id, "setup_month", month),
    )


def require_onboarding_redirect(conn, uid: int):
    """Returns a RedirectResponse if the user still needs the one-time
    onboarding OR the per-month setup for the current month, else None."""
    if not is_onboarded(conn, uid):
        return RedirectResponse("/onboarding")
    if get_setup_month(conn, uid) != current_month():
        return RedirectResponse("/setup")
    return None


# ---------------------------------------------------------------------------
# Auth pages & API
# ---------------------------------------------------------------------------

@app.get("/login")
def login_page(request: Request):
    if get_user_id(request):
        return RedirectResponse("/")
    return templates.TemplateResponse(request, "login.html", {})


@app.post("/api/register")
def api_register(request: Request, payload: AuthIn):
    username = payload.username.strip().lower()
    with get_conn() as conn:
        exists = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if exists:
            raise HTTPException(400, "That username is already taken.")
        cur = conn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username, hash_password(payload.password)),
        )
        user_id = cur.lastrowid
        seed_defaults_for_user(conn, user_id)
    request.session["user_id"] = user_id
    request.session["username"] = username
    return {"ok": True, "username": username, "onboarded": False}


# ---------------------------------------------------------------------------
# Onboarding
# ---------------------------------------------------------------------------

@app.get("/onboarding")
def onboarding_page(request: Request):
    uid = get_user_id(request)
    if not uid:
        return RedirectResponse("/login")
    with get_conn() as conn:
        if is_onboarded(conn, uid):
            return RedirectResponse("/")
        cats = conn.execute(
            "SELECT id, name, icon, color, kind FROM categories WHERE user_id=? ORDER BY kind DESC, name",
            (uid,),
        ).fetchall()
    return templates.TemplateResponse(
        request, "onboarding.html", {"active": "onboarding", "categories": [dict(c) for c in cats]}
    )


@app.get("/api/onboarding")
def api_onboarding_status(request: Request):
    uid = require_user_api(request)
    with get_conn() as conn:
        return {"onboarded": is_onboarded(conn, uid)}


@app.post("/api/onboarding")
def api_onboarding_save(request: Request, payload: OnboardingIn):
    uid = require_user_api(request)
    today = date.today()
    month = today.strftime("%Y-%m")
    dim = days_in_month(month)

    with get_conn() as conn:
        # 1) Monthly budget
        conn.execute(
            "INSERT INTO budgets (user_id, month, amount) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, month) DO UPDATE SET amount=excluded.amount",
            (uid, month, payload.budget),
        )

        # 2) Savings goal (stored as a setting; carries across months)
        conn.execute(
            "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value",
            (uid, "savings_goal", str(payload.savings_goal or 0)),
        )

        # 3) Recurring spends — create a category (if new) + a recurring template
        for item in payload.recurring:
            cat = conn.execute(
                "SELECT id FROM categories WHERE user_id=? AND name=?", (uid, item.name)
            ).fetchone()
            if not cat:
                cur = conn.execute(
                    "INSERT INTO categories (user_id, name, icon, color, kind, is_predefined) "
                    "VALUES (?,?,?,?,?,0)",
                    (uid, item.name, item.icon, item.color, "expense"),
                )
                cat_id = cur.lastrowid
            else:
                cat_id = cat["id"]

            day = item.day if (item.day and 1 <= item.day <= dim) else today.day
            # Anchor the template in the previous month so the template row is
            # never counted in the current month's spend — only its monthly
            # copy (materialised by apply_recurring) is.
            y, m = today.year, today.month
            m -= 1
            if m == 0:
                m = 12
                y -= 1
            anchor = f"{y:04d}-{m:02d}-{min(day, days_in_month(f'{y:04d}-{m:02d}')):02d}"
            conn.execute(
                "INSERT INTO transactions (user_id, category_id, amount, description, date, type, is_recurring) "
                "VALUES (?,?,?,?,?,?,1)",
                (uid, cat_id, item.amount, item.description or item.name, anchor, "expense"),
            )

        # Materialise this month's copies for any recurring that is already due
        apply_recurring(conn, uid, month)

        # 4) Flip the onboarded flag and mark this month as set up so the
        # user is not immediately bounced to /setup after onboarding.
        conn.execute(
            "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value",
            (uid, "onboarded", "1"),
        )
        set_setup_month(conn, uid, month)
    return {"ok": True}


@app.post("/api/login")
def api_login(request: Request, payload: AuthIn):
    username = payload.username.strip().lower()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, password_hash FROM users WHERE username=?", (username,)
        ).fetchone()
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(401, "Incorrect username or password.")
    request.session["user_id"] = row["id"]
    request.session["username"] = username
    return {"ok": True, "username": username}


@app.post("/api/logout")
def api_logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/me")
def api_me(request: Request):
    uid = get_user_id(request)
    if not uid:
        raise HTTPException(401, "Not signed in")
    return {"user_id": uid, "username": request.session.get("username")}


# ---------------------------------------------------------------------------
# Page routes
# ---------------------------------------------------------------------------

@app.get("/")
def dashboard_page(request: Request):
    redirect = require_user_page(request)
    if redirect:
        return redirect
    uid = get_user_id(request)
    with get_conn() as conn:
        redirect = require_onboarding_redirect(conn, uid)
        if redirect:
            return redirect
    return templates.TemplateResponse(request, "dashboard.html", {"active": "dashboard"})


@app.get("/transactions")
def transactions_page(request: Request):
    redirect = require_user_page(request)
    if redirect:
        return redirect
    uid = get_user_id(request)
    with get_conn() as conn:
        redirect = require_onboarding_redirect(conn, uid)
        if redirect:
            return redirect
    return templates.TemplateResponse(request, "transactions.html", {"active": "transactions"})


@app.get("/analytics")
def analytics_page(request: Request):
    redirect = require_user_page(request)
    if redirect:
        return redirect
    uid = get_user_id(request)
    with get_conn() as conn:
        redirect = require_onboarding_redirect(conn, uid)
        if redirect:
            return redirect
    return templates.TemplateResponse(request, "analytics.html", {"active": "analytics"})


@app.get("/recurring")
def recurring_page(request: Request):
    redirect = require_user_page(request)
    if redirect:
        return redirect
    uid = get_user_id(request)
    with get_conn() as conn:
        redirect = require_onboarding_redirect(conn, uid)
        if redirect:
            return redirect
    return templates.TemplateResponse(request, "recurring.html", {"active": "recurring"})


@app.get("/setup")
def setup_page(request: Request):
    """Per-month setup shown the first time a user logs in during a new
    month. Confirms that month's budget + savings goal; recurring templates
    carry over automatically, so they are summarised, not re-edited."""
    uid = get_user_id(request)
    if not uid:
        return RedirectResponse("/login")
    today = date.today()
    month = today.strftime("%Y-%m")
    month_label = today.strftime("%B %Y")
    with get_conn() as conn:
        if not is_onboarded(conn, uid):
            return RedirectResponse("/onboarding")
        if get_setup_month(conn, uid) == month:
            # Already set up this month — nothing to do here.
            return RedirectResponse("/")
        # Prefill with the most recent budget (falls back to last month's) and
        # the existing savings goal so "Save" = "same as last month" by default.
        prev_budget = get_budget_for_month(conn, uid, month)
        savings = get_savings_goal(conn, uid)
        rec_committed = recurring_committed(conn, uid, "expense")
    setup_data = json.dumps({
        "month": month,
        "month_label": month_label,
        "budget": prev_budget,
        "savings": savings,
        "recurring": rec_committed,
    })
    return templates.TemplateResponse(request, "setup.html", {
        "active": "dashboard",
        "month_label": month_label,
        "setup_data_json": setup_data,
    })


@app.get("/categories")
def categories_page(request: Request):
    redirect = require_user_page(request)
    if redirect:
        return redirect
    uid = get_user_id(request)
    with get_conn() as conn:
        redirect = require_onboarding_redirect(conn, uid)
        if redirect:
            return redirect
    return templates.TemplateResponse(request, "categories.html", {"active": "categories"})


# ---------------------------------------------------------------------------
# API: settings
# ---------------------------------------------------------------------------

@app.get("/api/settings")
def api_get_settings(request: Request):
    uid = require_user_api(request)
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings WHERE user_id=?", (uid,)).fetchall()
        return {r["key"]: r["value"] for r in rows}


@app.post("/api/settings")
def api_update_settings(request: Request, payload: SettingsIn):
    uid = require_user_api(request)
    with get_conn() as conn:
        for k, v in payload.model_dump(exclude_none=True).items():
            conn.execute(
                "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value",
                (uid, k, v),
            )
    return {"ok": True}


# ---------------------------------------------------------------------------
# API: months (dynamic, backend-driven)
# ---------------------------------------------------------------------------

@app.get("/api/months")
def api_months(request: Request):
    uid = require_user_api(request)
    with get_conn() as conn:
        # Exclude recurring *template* rows (is_recurring=1): their dates are
        # anchored in a past month (the month before onboarding, or the month
        # before each cycle), and they are not real activity. Counting them
        # would surface months the user never actually used (e.g. June for a
        # July onboarding).
        tx_months = conn.execute(
            "SELECT DISTINCT substr(date,1,7) m FROM transactions "
            "WHERE user_id=? AND is_recurring=0",
            (uid,),
        ).fetchall()
        budget_months = conn.execute(
            "SELECT DISTINCT month m FROM budgets WHERE user_id=?", (uid,)
        ).fetchall()
        start = account_start_month(conn, uid)
    months = {r["m"] for r in tx_months} | {r["m"] for r in budget_months}
    # Defense in depth: never surface a month before signup, even if stale
    # rows exist (e.g. from a past bug) — filter them out rather than trust
    # the data.
    months = {m for m in months if m >= start}
    months.add(current_month())
    return {"months": sorted(months, reverse=True), "current": current_month()}


# ---------------------------------------------------------------------------
# API: budget & summary
# ---------------------------------------------------------------------------

@app.get("/api/budget")
def api_get_budget(request: Request, month: str = None):
    uid = require_user_api(request)
    month = month or current_month()
    with get_conn() as conn:
        amount = get_budget_for_month(conn, uid, month)
    return {"month": month, "amount": amount}


@app.post("/api/budget")
def api_set_budget(request: Request, payload: BudgetIn):
    uid = require_user_api(request)
    with get_conn() as conn:
        if payload.month < account_start_month(conn, uid):
            raise HTTPException(400, "Can't set a budget for a month before your account started.")
        conn.execute(
            "INSERT INTO budgets (user_id, month, amount) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, month) DO UPDATE SET amount=excluded.amount",
            (uid, payload.month, payload.amount),
        )
    return {"ok": True}


@app.get("/api/savings")
def api_get_savings(request: Request):
    uid = require_user_api(request)
    with get_conn() as conn:
        return {"savings_goal": get_savings_goal(conn, uid)}


@app.post("/api/savings")
def api_set_savings(request: Request, payload: SavingsIn):
    uid = require_user_api(request)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value",
            (uid, "savings_goal", str(max(payload.savings_goal or 0, 0))),
        )
    return {"ok": True}


@app.post("/api/setup")
def api_setup(request: Request, payload: SetupIn):
    """Save the per-month setup: this month's budget + savings goal, and
    mark the current month as set up so the user isn't prompted again
    until the 1st of next month."""
    uid = require_user_api(request)
    month = current_month()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO budgets (user_id, month, amount) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, month) DO UPDATE SET amount=excluded.amount",
            (uid, month, payload.budget),
        )
        conn.execute(
            "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value",
            (uid, "savings_goal", str(max(payload.savings_goal or 0, 0))),
        )
        # Materialise this month's recurring copies for any that are already due.
        apply_recurring(conn, uid, month)
        set_setup_month(conn, uid, month)
    return {"ok": True}


@app.get("/api/summary")
def api_summary(request: Request, month: str = None):
    uid = require_user_api(request)
    month = month or current_month()
    with get_conn() as conn:
        apply_recurring(conn, uid, month)
        budget = get_budget_for_month(conn, uid, month)
        savings_goal = get_savings_goal(conn, uid)

        # Actual spend/income — exclude recurring *templates* (is_recurring=1);
        # their monthly copies (is_recurring=0) are what we count.
        spent = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM transactions "
            "WHERE user_id=? AND type='expense' AND is_recurring=0 AND date LIKE ?",
            (uid, f"{month}%"),
        ).fetchone()["s"]

        income = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM transactions "
            "WHERE user_id=? AND type='income' AND is_recurring=0 AND date LIKE ?",
            (uid, f"{month}%"),
        ).fetchone()["s"]

        rec_committed = recurring_committed(conn, uid, "expense")
        rec_applied = recurring_applied_in_month(conn, uid, month)

        discretionary_spent = max(spent - rec_applied, 0.0)
        free_pool = budget - savings_goal - rec_committed
        fixed_daily = free_pool / days_in_month(month) if days_in_month(month) else 0.0
        remaining_free = free_pool - discretionary_spent

        balance = budget + income - spent
        percent_used = round((spent / budget) * 100, 1) if budget > 0 else 0

        today = date.today()
        dim = days_in_month(month)
        is_current = month == current_month()
        days_left = (dim - today.day + 1) if is_current else dim
        safe_per_day = round(remaining_free / days_left, 2) if days_left > 0 and remaining_free > 0 else 0.0

        # ---- Daily color coding ----
        # The reference point is `fixed_daily`: (budget − recurring − savings) /
        # days in month. Today's *discretionary* spend (today's spend minus any
        # recurring that landed today) is compared against it:
        #   over  → red,   same → green,   under → blue
        # The displayed "safe to spend / day" number is dynamic (it shrinks as
        # the month goes on), but the colour always keys off fixed_daily.
        today_str = today.strftime("%Y-%m-%d")
        today_total = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM transactions "
            "WHERE user_id=? AND type='expense' AND is_recurring=0 AND date=?",
            (uid, today_str),
        ).fetchone()["s"] if is_current else 0.0
        today_recurring = recurring_applied_on_day(conn, uid, today_str) if is_current else 0.0
        today_discretionary = max(today_total - today_recurring, 0.0)

        if budget <= 0 or fixed_daily <= 0:
            day_status = "none"
        elif today_discretionary > fixed_daily * 1.05:
            day_status = "over"
        elif today_discretionary < fixed_daily * 0.95:
            day_status = "under"
        else:
            day_status = "same"

        # Streak: consecutive days (ending today) you stayed within fixed_daily.
        streak = 0
        if is_current and fixed_daily > 0:
            day_cursor = today
            while day_cursor.strftime("%Y-%m") == month:
                d_str = day_cursor.strftime("%Y-%m-%d")
                d_total = conn.execute(
                    "SELECT COALESCE(SUM(amount),0) s FROM transactions "
                    "WHERE user_id=? AND type='expense' AND is_recurring=0 AND date=?",
                    (uid, d_str),
                ).fetchone()["s"]
                d_rec = recurring_applied_on_day(conn, uid, d_str)
                if max(d_total - d_rec, 0.0) <= fixed_daily:
                    streak += 1
                    day_cursor -= timedelta(days=1)
                else:
                    break

        if budget <= 0:
            health = "none"
        elif percent_used < 70:
            health = "good"
        elif percent_used < 100:
            health = "warning"
        else:
            health = "over"

        recent = conn.execute(
            "SELECT t.id, t.amount, t.description, t.date, t.type, c.name cat_name, c.icon cat_icon, c.color cat_color "
            "FROM transactions t JOIN categories c ON c.id = t.category_id "
            "WHERE t.user_id=? AND t.is_recurring=0 AND t.date LIKE ? ORDER BY t.date DESC, t.id DESC LIMIT 6",
            (uid, f"{month}%"),
        ).fetchall()

        return {
            "month": month,
            "budget": budget,
            "spent": spent,
            "income": income,
            "balance": balance,
            "remaining": balance,
            "percent_used": percent_used,
            "recurring_committed": rec_committed,
            "recurring_applied": rec_applied,
            "recurring_remaining": max(rec_committed - rec_applied, 0.0),
            "savings_goal": savings_goal,
            "free_pool": free_pool,
            "discretionary_spent": discretionary_spent,
            "remaining_free": remaining_free,
            "fixed_daily": round(fixed_daily, 2),
            "today_spent": today_total,
            "today_discretionary": round(today_discretionary, 2),
            "day_status": day_status,
            "days_left": days_left,
            "safe_per_day": safe_per_day,
            "streak": streak,
            "health": health,
            "recent": [dict(r) for r in recent],
        }


# ---------------------------------------------------------------------------
# API: categories
# ---------------------------------------------------------------------------

@app.get("/api/categories")
def api_list_categories(request: Request, month: str = None):
    uid = require_user_api(request)
    month = month or current_month()
    with get_conn() as conn:
        cats = conn.execute(
            "SELECT * FROM categories WHERE user_id=? ORDER BY kind DESC, name", (uid,)
        ).fetchall()
        result = []
        for c in cats:
            spent = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM transactions "
                "WHERE user_id=? AND category_id=? AND type='expense' AND is_recurring=0 AND date LIKE ?",
                (uid, c["id"], f"{month}%"),
            ).fetchone()["s"]
            d = dict(c)
            d["spent"] = spent
            result.append(d)
        return result


@app.post("/api/categories")
def api_create_category(request: Request, payload: CategoryIn):
    uid = require_user_api(request)
    with get_conn() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO categories (user_id, name, icon, color, kind, monthly_limit, is_predefined) "
                "VALUES (?,?,?,?,?,?,0)",
                (uid, payload.name, payload.icon, payload.color, payload.kind, payload.monthly_limit),
            )
        except Exception:
            raise HTTPException(400, "A category with that name already exists.")
        cat = conn.execute("SELECT * FROM categories WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(cat)


@app.put("/api/categories/{cat_id}")
def api_update_category(request: Request, cat_id: int, payload: CategoryUpdate):
    uid = require_user_api(request)
    fields = payload.model_dump(exclude_none=True)
    if not fields:
        return {"ok": True}
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT id FROM categories WHERE id=? AND user_id=?", (cat_id, uid)
        ).fetchone()
        if not exists:
            raise HTTPException(404, "Category not found")
        set_clause = ", ".join(f"{k}=?" for k in fields)
        conn.execute(
            f"UPDATE categories SET {set_clause} WHERE id=? AND user_id=?",
            (*fields.values(), cat_id, uid),
        )
    return {"ok": True}


@app.delete("/api/categories/{cat_id}")
def api_delete_category(request: Request, cat_id: int):
    uid = require_user_api(request)
    with get_conn() as conn:
        owned = conn.execute(
            "SELECT id FROM categories WHERE id=? AND user_id=?", (cat_id, uid)
        ).fetchone()
        if not owned:
            raise HTTPException(404, "Category not found")
        in_use = conn.execute(
            "SELECT COUNT(*) c FROM transactions WHERE category_id=? AND user_id=?", (cat_id, uid)
        ).fetchone()["c"]
        if in_use:
            raise HTTPException(
                400, f"Can't delete: {in_use} transaction(s) use this category. Reassign or delete them first."
            )
        conn.execute("DELETE FROM categories WHERE id=? AND user_id=?", (cat_id, uid))
    return {"ok": True}


# ---------------------------------------------------------------------------
# API: transactions
# ---------------------------------------------------------------------------

@app.get("/api/transactions")
def api_list_transactions(
    request: Request, month: str = None, category_id: int = None, type: str = None, search: str = None
):
    uid = require_user_api(request)
    query = (
        "SELECT t.*, c.name cat_name, c.icon cat_icon, c.color cat_color "
        "FROM transactions t JOIN categories c ON c.id = t.category_id WHERE t.user_id = ?"
    )
    params = [uid]
    if month:
        query += " AND t.date LIKE ?"
        params.append(f"{month}%")
    if category_id:
        query += " AND t.category_id = ?"
        params.append(category_id)
    if type:
        query += " AND t.type = ?"
        params.append(type)
    if search:
        query += " AND t.description LIKE ?"
        params.append(f"%{search}%")
    query += " ORDER BY t.date DESC, t.id DESC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/transactions")
def api_create_transaction(request: Request, payload: TransactionIn):
    uid = require_user_api(request)
    with get_conn() as conn:
        cat = conn.execute(
            "SELECT id FROM categories WHERE id=? AND user_id=?", (payload.category_id, uid)
        ).fetchone()
        if not cat:
            raise HTTPException(400, "Unknown category")
        cur = conn.execute(
            "INSERT INTO transactions (user_id, category_id, amount, description, date, type, is_recurring) "
            "VALUES (?,?,?,?,?,?,?)",
            (uid, payload.category_id, payload.amount, payload.description, payload.date, payload.type,
             int(payload.is_recurring)),
        )
        return {"id": cur.lastrowid}


@app.put("/api/transactions/{tx_id}")
def api_update_transaction(request: Request, tx_id: int, payload: TransactionUpdate):
    uid = require_user_api(request)
    fields = payload.model_dump(exclude_none=True)
    if "is_recurring" in fields:
        fields["is_recurring"] = int(fields["is_recurring"])
    if not fields:
        return {"ok": True}
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT id FROM transactions WHERE id=? AND user_id=?", (tx_id, uid)
        ).fetchone()
        if not exists:
            raise HTTPException(404, "Transaction not found")
        set_clause = ", ".join(f"{k}=?" for k in fields)
        conn.execute(
            f"UPDATE transactions SET {set_clause} WHERE id=? AND user_id=?",
            (*fields.values(), tx_id, uid),
        )
    return {"ok": True}


@app.delete("/api/transactions/{tx_id}")
def api_delete_transaction(request: Request, tx_id: int):
    uid = require_user_api(request)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM transactions WHERE id=? AND user_id=?", (tx_id, uid)
        ).fetchone()
        if row and not row["is_recurring"]:
            # If this copy matches an active recurring template, deleting it
            # is the same as marking that month unpaid — remember the skip so
            # apply_recurring doesn't silently recreate it on the next load.
            template = conn.execute(
                "SELECT id FROM transactions WHERE user_id=? AND is_recurring=1 "
                "AND category_id=? AND description=? AND amount=?",
                (uid, row["category_id"], row["description"], row["amount"]),
            ).fetchone()
            if template:
                month = row["date"][:7]
                conn.execute(
                    "INSERT INTO recurring_skips (user_id, category_id, description, amount, month) "
                    "VALUES (?,?,?,?,?) ON CONFLICT(user_id, category_id, description, amount, month) DO NOTHING",
                    (uid, row["category_id"], row["description"], row["amount"], month),
                )
        conn.execute("DELETE FROM transactions WHERE id=? AND user_id=?", (tx_id, uid))
    return {"ok": True}


# ---------------------------------------------------------------------------
# API: recurring
# ---------------------------------------------------------------------------
# A recurring "template" is a transaction row with is_recurring=1. Its date
# is anchored in a past month, but the *day* part is the day-of-month the
# charge lands. For a given month we surface each template with its scheduled
# date and a status:
#   completed — the monthly copy (is_recurring=0) already exists for this month
#   pending   — scheduled date is still in the future
#   missed    — date has passed but no copy exists (apply_recurring normally
#               prevents this; it's a safety state)
# ---------------------------------------------------------------------------

@app.get("/api/recurring")
def api_list_recurring(request: Request, month: str = None):
    uid = require_user_api(request)
    month = month or current_month()
    today = date.today()
    today_str = today.strftime("%Y-%m-%d")
    dim = days_in_month(month)
    with get_conn() as conn:
        # Materialise any copies that are due in this month so "completed"
        # reflects reality rather than waiting for /api/summary to run.
        apply_recurring(conn, uid, month)

        recs = conn.execute(
            "SELECT * FROM transactions WHERE user_id=? AND is_recurring=1 ORDER BY date",
            (uid,),
        ).fetchall()

        # Dedupe by the same key apply_recurring uses (category + description +
        # amount) so a template created twice doesn't show twice.
        seen = set()
        items = []
        for r in recs:
            key = (r["category_id"], r["description"], r["amount"])
            if key in seen:
                continue
            seen.add(key)

            day = min(int(r["date"].split("-")[2]), dim)
            scheduled = f"{month}-{day:02d}"

            # "Completed" = any non-template copy exists in this month for
            # this template (the user may have paid it on a different day).
            copy = conn.execute(
                "SELECT id, date FROM transactions "
                "WHERE user_id=? AND category_id=? AND description=? AND amount=? AND is_recurring=0 AND date LIKE ?",
                (uid, r["category_id"], r["description"], r["amount"], f"{month}%"),
            ).fetchone()

            cat = conn.execute(
                "SELECT name, icon, color FROM categories WHERE id=?", (r["category_id"],)
            ).fetchone()

            if copy:
                status = "completed"
            elif scheduled < today_str:
                status = "missed"
            else:
                status = "pending"

            items.append({
                "id": r["id"],
                "category_id": r["category_id"],
                "cat_name": cat["name"] if cat else "",
                "cat_icon": cat["icon"] if cat else "",
                "cat_color": cat["color"] if cat else "",
                "amount": r["amount"],
                "description": r["description"],
                "type": r["type"],
                "day": day,
                "scheduled_date": scheduled,
                "paid_date": copy["date"] if copy else None,
                "status": status,
                "copy_id": copy["id"] if copy else None,
            })

    items.sort(key=lambda x: x["scheduled_date"])
    return items


@app.post("/api/recurring/{template_id}/pay")
def api_pay_recurring(request: Request, template_id: int, month: str = None):
    """Manually materialise this month's copy of a recurring template,
    e.g. when the user pays a bill before its scheduled day. When paying
    within the current month the copy is dated *today* (the day you actually
    paid it), so it shows up on today's row in the Transactions tab."""
    uid = require_user_api(request)
    month = month or current_month()
    today = date.today()
    today_str = today.strftime("%Y-%m-%d")
    is_current = month == current_month()
    with get_conn() as conn:
        r = conn.execute(
            "SELECT * FROM transactions WHERE id=? AND user_id=? AND is_recurring=1",
            (template_id, uid),
        ).fetchone()
        if not r:
            raise HTTPException(404, "Recurring payment not found")
        # Don't duplicate: if any copy exists in this month already, stop.
        exists = conn.execute(
            "SELECT id FROM transactions "
            "WHERE user_id=? AND category_id=? AND description=? AND amount=? AND is_recurring=0 AND date LIKE ?",
            (uid, r["category_id"], r["description"], r["amount"], f"{month}%"),
        ).fetchone()
        if exists:
            return {"ok": True, "already": True, "id": exists["id"]}
        # Date the copy as today when paying within the current month;
        # otherwise fall back to the scheduled date in the viewed month.
        if is_current:
            copy_date = today_str
        else:
            day = min(int(r["date"].split("-")[2]), days_in_month(month))
            copy_date = f"{month}-{day:02d}"
        cur = conn.execute(
            "INSERT INTO transactions (user_id, category_id, amount, description, date, type, is_recurring) "
            "VALUES (?,?,?,?,?,?,0)",
            (uid, r["category_id"], r["amount"], r["description"], copy_date, r["type"]),
        )
        # Clear any earlier "mark unpaid" for this month so re-paying sticks.
        conn.execute(
            "DELETE FROM recurring_skips WHERE user_id=? AND category_id=? AND description=? AND amount=? AND month=?",
            (uid, r["category_id"], r["description"], r["amount"], month),
        )
        return {"ok": True, "id": cur.lastrowid}


@app.post("/api/recurring/{template_id}/unpay")
def api_unpay_recurring(request: Request, template_id: int, month: str = None):
    """Undo a recurring payment for the given month: delete this month's copy
    (if any) and remember the skip, so the next apply_recurring run doesn't
    silently recreate it just because the due date has already passed."""
    uid = require_user_api(request)
    month = month or current_month()
    with get_conn() as conn:
        r = conn.execute(
            "SELECT * FROM transactions WHERE id=? AND user_id=? AND is_recurring=1",
            (template_id, uid),
        ).fetchone()
        if not r:
            raise HTTPException(404, "Recurring payment not found")
        conn.execute(
            "DELETE FROM transactions WHERE user_id=? AND category_id=? AND description=? AND amount=? "
            "AND is_recurring=0 AND date LIKE ?",
            (uid, r["category_id"], r["description"], r["amount"], f"{month}%"),
        )
        conn.execute(
            "INSERT INTO recurring_skips (user_id, category_id, description, amount, month) VALUES (?,?,?,?,?) "
            "ON CONFLICT(user_id, category_id, description, amount, month) DO NOTHING",
            (uid, r["category_id"], r["description"], r["amount"], month),
        )
    return {"ok": True}


# ---------------------------------------------------------------------------
# API: analytics
# ---------------------------------------------------------------------------

@app.get("/api/analytics/by-category")
def api_analytics_by_category(request: Request, month: str = None):
    uid = require_user_api(request)
    month = month or current_month()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT c.id, c.name, c.icon, c.color, c.monthly_limit, "
            "COALESCE(SUM(t.amount),0) spent "
            "FROM categories c LEFT JOIN transactions t "
            "ON t.category_id = c.id AND t.type='expense' AND t.is_recurring=0 AND t.date LIKE ? AND t.user_id = c.user_id "
            "WHERE c.kind='expense' AND c.user_id = ? "
            "GROUP BY c.id ORDER BY spent DESC",
            (f"{month}%", uid),
        ).fetchall()
        return [dict(r) for r in rows]


@app.get("/api/analytics/trend")
def api_analytics_trend(request: Request, months: int = 6):
    uid = require_user_api(request)
    today = date.today()
    months_list = []
    y, m = today.year, today.month
    for _ in range(months):
        months_list.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months_list.reverse()

    with get_conn() as conn:
        result = []
        for mo in months_list:
            spent = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='expense' AND is_recurring=0 AND date LIKE ?",
                (uid, f"{mo}%"),
            ).fetchone()["s"]
            income = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='income' AND is_recurring=0 AND date LIKE ?",
                (uid, f"{mo}%"),
            ).fetchone()["s"]
            budget = get_budget_for_month(conn, uid, mo)
            result.append({"month": mo, "spent": spent, "income": income, "budget": budget})
        return result


@app.get("/api/analytics/heatmap")
def api_analytics_heatmap(request: Request, month: str = None):
    uid = require_user_api(request)
    month = month or current_month()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT date, COALESCE(SUM(amount),0) s FROM transactions "
            "WHERE user_id=? AND type='expense' AND is_recurring=0 AND date LIKE ? GROUP BY date",
            (uid, f"{month}%"),
        ).fetchall()
        return {r["date"]: r["s"] for r in rows}


@app.get("/api/export/csv")
def api_export_csv(request: Request, month: str = None):
    uid = require_user_api(request)
    with get_conn() as conn:
        query = (
            "SELECT t.date, c.name category, t.type, t.amount, t.description "
            "FROM transactions t JOIN categories c ON c.id = t.category_id WHERE t.user_id = ?"
        )
        params = [uid]
        if month:
            query += " AND t.date LIKE ?"
            params.append(f"{month}%")
        query += " ORDER BY t.date"
        rows = conn.execute(query, params).fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Date", "Category", "Type", "Amount", "Description"])
    for r in rows:
        writer.writerow([r["date"], r["category"], r["type"], r["amount"], r["description"]])
    buf.seek(0)
    filename = f"budgetly_{month or 'all'}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
