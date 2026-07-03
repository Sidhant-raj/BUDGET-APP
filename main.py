import calendar
import csv
import io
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def current_month() -> str:
    return date.today().strftime("%Y-%m")


def days_in_month(month: str) -> int:
    y, m = map(int, month.split("-"))
    return calendar.monthrange(y, m)[1]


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
        day = min(int(r["date"].split("-")[2]), days_in_month(month))
        target_date = f"{month}-{day:02d}"
        if target_date > today.strftime("%Y-%m-%d"):
            continue
        exists = conn.execute(
            "SELECT id FROM transactions WHERE user_id=? AND category_id=? AND description=? AND amount=? AND date=?",
            (user_id, r["category_id"], r["description"], r["amount"], target_date),
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO transactions (user_id, category_id, amount, description, date, type, is_recurring) "
                "VALUES (?,?,?,?,?,?,0)",
                (user_id, r["category_id"], r["amount"], r["description"], target_date, r["type"]),
            )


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
    return {"ok": True, "username": username}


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
    return templates.TemplateResponse(request, "dashboard.html", {"active": "dashboard"})


@app.get("/transactions")
def transactions_page(request: Request):
    redirect = require_user_page(request)
    if redirect:
        return redirect
    return templates.TemplateResponse(request, "transactions.html", {"active": "transactions"})


@app.get("/analytics")
def analytics_page(request: Request):
    redirect = require_user_page(request)
    if redirect:
        return redirect
    return templates.TemplateResponse(request, "analytics.html", {"active": "analytics"})


@app.get("/categories")
def categories_page(request: Request):
    redirect = require_user_page(request)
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
        tx_months = conn.execute(
            "SELECT DISTINCT substr(date,1,7) m FROM transactions WHERE user_id=?", (uid,)
        ).fetchall()
        budget_months = conn.execute(
            "SELECT DISTINCT month m FROM budgets WHERE user_id=?", (uid,)
        ).fetchall()
    months = {r["m"] for r in tx_months} | {r["m"] for r in budget_months}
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
        conn.execute(
            "INSERT INTO budgets (user_id, month, amount) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, month) DO UPDATE SET amount=excluded.amount",
            (uid, payload.month, payload.amount),
        )
    return {"ok": True}


@app.get("/api/summary")
def api_summary(request: Request, month: str = None):
    uid = require_user_api(request)
    month = month or current_month()
    with get_conn() as conn:
        apply_recurring(conn, uid, month)
        budget = get_budget_for_month(conn, uid, month)

        spent = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='expense' AND date LIKE ?",
            (uid, f"{month}%"),
        ).fetchone()["s"]

        income = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='income' AND date LIKE ?",
            (uid, f"{month}%"),
        ).fetchone()["s"]

        # remaining = budget - spent
        # percent_used = round((spent / budget) * 100, 1) if budget > 0 else 0

        remaining = budget + income - spent
        percent_used = round((spent / budget) * 100, 1) if budget > 0 else 0

        today = date.today()
        dim = days_in_month(month)
        is_current = month == current_month()
        days_left = (dim - today.day + 1) if is_current else dim
        safe_per_day = round(remaining / days_left, 2) if days_left > 0 else 0

        avg_daily_budget = budget / dim if dim else 0
        streak = 0
        if is_current:
            day_cursor = today
            while day_cursor.strftime("%Y-%m") == month:
                d_str = day_cursor.strftime("%Y-%m-%d")
                day_spent = conn.execute(
                    "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='expense' AND date=?",
                    (uid, d_str),
                ).fetchone()["s"]
                if day_spent <= avg_daily_budget:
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
            "WHERE t.user_id=? AND t.date LIKE ? ORDER BY t.date DESC, t.id DESC LIMIT 6",
            (uid, f"{month}%"),
        ).fetchall()

        return {
            "month": month,
            "budget": budget,
            "spent": spent,
            "income": income,
            "remaining": remaining,
            "balance": budget + income - spent,
            "percent_used": percent_used,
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
                "WHERE user_id=? AND category_id=? AND type='expense' AND date LIKE ?",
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
        conn.execute("DELETE FROM transactions WHERE id=? AND user_id=?", (tx_id, uid))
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
            "ON t.category_id = c.id AND t.type='expense' AND t.date LIKE ? AND t.user_id = c.user_id "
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
                "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='expense' AND date LIKE ?",
                (uid, f"{mo}%"),
            ).fetchone()["s"]
            income = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE user_id=? AND type='income' AND date LIKE ?",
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
            "WHERE user_id=? AND type='expense' AND date LIKE ? GROUP BY date",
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
