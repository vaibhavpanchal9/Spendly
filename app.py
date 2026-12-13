"""RupeeFlow — Personal Money OS.

The page at / is the RupeeFlow app: the same single page, four tabs and
layout as the original rupeeflow_personal_money_os.html. Instead of keeping
data in the browser's localStorage, the page saves it through the JSON API
under /api into a SQLite database, one account per person.

    python app.py                 run the app at http://127.0.0.1:5001
    flask --app app seed-db       add a demo account (demo@example.com / demo1234)
    pytest                        run the tests
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
from datetime import date
from functools import wraps
from urllib.parse import urlsplit

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from markupsafe import Markup

import finance
from database import backup, db, queries

app = Flask(__name__, instance_relative_config=True)


def _load_secret_key() -> str:
    """SECRET_KEY from the environment, else a random key kept in instance/secret_key."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    os.makedirs(app.instance_path, exist_ok=True)
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, encoding="utf-8") as handle:
            key = handle.read().strip()
        if key:
            return key
    key = secrets.token_hex(32)
    descriptor = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(key)
    return key


app.config.from_mapping(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.path.join(app.instance_path, "rupeeflow.db"),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,  # backup imports up to 2 MB
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    CSRF_ENABLED=True,
)
db.init_app(app)

MAX_AMOUNT = backup.MAX_AMOUNT
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SCALER_MIN, SCALER_MAX = 15_000, 2_00_000  # salary slider range, as in the original page
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #

class ApiError(Exception):
    """A request the API refuses. The message is shown to the user as a toast."""


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """'1 goal', '3 goals', '2 entries'."""
    return f"{count} {singular if count == 1 else (plural_form or singular + 's')}"


def csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = session["_csrf"] = secrets.token_urlsafe(32)
    return token


def csrf_field() -> Markup:
    return Markup('<input type="hidden" name="csrf_token" value="{}">').format(csrf_token())


app.jinja_env.globals.update(csrf_token=csrf_token, csrf_field=csrf_field)


def wants_json() -> bool:
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def safe_next(target: str | None) -> str | None:
    """`target` if it is a path on this site, else None (blocks open redirects)."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return None
    return target


def same_site_path(url: str | None) -> str | None:
    """A same-host absolute URL (like the Referer header) as a local path."""
    if not url:
        return None
    parts = urlsplit(url)
    if parts.netloc and parts.netloc != request.host:
        return None
    return safe_next(parts.path + (f"?{parts.query}" if parts.query else ""))


def parse_iso_date(raw: str | None) -> date | None:
    text = (raw or "").strip()
    if not ISO_DATE_RE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def to_amount(value, label: str, *, minimum: int = 0) -> int:
    """A whole-rupee amount from a form or JSON value ('1,500', '₹1500', 1500.4 are accepted)."""
    if isinstance(value, bool):
        raise ApiError(f"{label} must be a number.")
    text = str(value).replace(",", "").replace("₹", "").strip()
    try:
        number = float(text)
    except ValueError:
        raise ApiError(f"{label} must be a number.") from None
    if not math.isfinite(number):
        raise ApiError(f"{label} must be a number.")
    amount = finance.round_half_up(number)
    if amount < minimum:
        raise ApiError(f"{label} must be at least {finance.format_inr(minimum)}.")
    if amount > MAX_AMOUNT:
        raise ApiError(f"{label} must be at most {finance.format_inr(MAX_AMOUNT)}.")
    return amount


def json_amount(data: dict, key: str, label: str, *, minimum: int = 0, default: int | None = None) -> int:
    value = data.get(key)
    if value is None or value == "":
        if default is None:
            raise ApiError(f"{label} is required.")
        return default
    return to_amount(value, label, minimum=minimum)


def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Send the data as a JSON object.")
    return data


def clean_text(value, label: str, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise ApiError(f"{label} is required.")
    if len(text) > limit:
        raise ApiError(f"{label} must be {limit} characters or fewer.")
    return text


# ------------------------------------------------------------------ #
# Request hooks: current user and CSRF protection                     #
# ------------------------------------------------------------------ #

@app.before_request
def load_user():
    g.user = None
    if request.endpoint == "static":
        return
    user_id = session.get("user_id")
    if user_id:
        g.user = queries.get_user(user_id)
        if g.user is None:  # the account no longer exists
            session.pop("user_id", None)


@app.before_request
def check_csrf():
    if request.method in SAFE_METHODS or not app.config["CSRF_ENABLED"]:
        return None
    expected = session.get("_csrf", "")
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token") or ""
    if expected and sent and secrets.compare_digest(expected.encode(), sent.encode()):
        return None
    message = "Your session expired, so that wasn't saved. Reload the page and try again."
    if wants_json():
        return jsonify(ok=False, error=message), 400
    flash(message, "error")
    return redirect(same_site_path(request.referrer) or url_for("index"))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if wants_json():
                return jsonify(ok=False, error="Please sign in again."), 401
            next_path = request.full_path.rstrip("?")
            return redirect(url_for("login", next=None if next_path == "/" else next_path))
        return view(*args, **kwargs)
    return wrapped


# ------------------------------------------------------------------ #
# The RupeeFlow page                                                  #
# ------------------------------------------------------------------ #

@app.route("/")
@login_required
def index():
    state = queries.get_state(g.user["id"])
    app_data = {
        "state": state,
        "categories": finance.EXPENSE_CATEGORIES,
        "scaler": {"min": SCALER_MIN, "max": SCALER_MAX, "start": suggested_salary(state["income"]["salary"])},
    }
    return render_template("index.html", app_data=app_data, categories=finance.EXPENSE_CATEGORIES,
                           scaler=app_data["scaler"])


# ------------------------------------------------------------------ #
# Accounts                                                            #
# ------------------------------------------------------------------ #

@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("index"))
    if request.method == "GET":
        return render_template("register.html", errors=[], form={})

    form = request.form
    errors: list[str] = []
    name = " ".join((form.get("name") or "").split())
    if not name:
        errors.append("Full name is required.")
    elif len(name) > 80:
        errors.append("Full name must be 80 characters or fewer.")
    email = (form.get("email") or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        errors.append("Enter a valid email address.")
    password = form.get("password") or ""
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    elif len(password) > 200:
        errors.append("Password must be 200 characters or fewer.")
    salary = support = 0
    try:
        salary = to_amount(form.get("salary") or "", "Monthly salary")
    except ApiError as error:
        errors.append("Monthly salary is required." if not form.get("salary") else str(error))
    try:
        support = to_amount(form.get("other_income") or "0", "Parental support")
    except ApiError as error:
        errors.append(str(error))
    if not errors and queries.get_user_by_email(email):
        errors.append("An account with that email already exists. Try signing in instead.")
    if errors:
        return render_template("register.html", errors=errors, form=form), 400

    user_id = queries.create_user(name, email, password, salary, support)
    session.clear()
    session["user_id"] = user_id
    flash(f"Welcome to RupeeFlow, {name.split()[0]}! Your starter plan is ready.", "success")
    return redirect(url_for("index"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("index"))
    next_url = safe_next(request.values.get("next"))
    if request.method == "GET":
        return render_template("login.html", next_url=next_url, email="")

    email = (request.form.get("email") or "").strip()
    user = queries.authenticate(email, request.form.get("password") or "")
    if user is None:
        return render_template("login.html", next_url=next_url, email=email,
                               error="That email and password don't match an account."), 401

    session.clear()
    session["user_id"] = user["id"]
    flash(f"Welcome back, {user['name'].split()[0]}!", "success")
    return redirect(next_url or url_for("index"))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You've been signed out.", "info")
    return redirect(url_for("login"))


# ------------------------------------------------------------------ #
# API — Dashboard & Budget Plan                                       #
# ------------------------------------------------------------------ #

@app.get("/api/state")
@login_required
def api_state():
    return jsonify(queries.get_state(g.user["id"]))


@app.put("/api/plan")
@login_required
def api_save_plan():
    """Save income, the EMI toggle and bucket amounts (the page autosaves as you edit)."""
    data = json_body()
    income = data.get("income")
    if not isinstance(income, dict):
        raise ApiError("Income must be sent as an object.")
    salary = json_amount(income, "salary", "Earned salary", default=0)
    support = json_amount(income, "support", "Parental support", default=0)

    plan = queries.get_plan(g.user["id"])
    names = {b["key"]: b["name"] for b in plan["buckets"]}
    amounts = {b["key"]: b["amount"] for b in plan["buckets"]}
    buckets = data.get("buckets", [])
    if not isinstance(buckets, list):
        raise ApiError("Buckets must be sent as a list.")
    for item in buckets:
        if isinstance(item, dict) and item.get("id") in amounts:
            amounts[item["id"]] = json_amount(item, "amount", names[item["id"]], default=0)

    queries.save_plan(g.user["id"], salary, support, data.get("emiActive") is True, amounts)
    return jsonify(ok=True)


# ------------------------------------------------------------------ #
# API — Daily Expense Log                                             #
# ------------------------------------------------------------------ #

@app.post("/api/expenses")
@login_required
def api_add_expense():
    data = json_body()
    day = parse_iso_date(str(data.get("date") or ""))
    if day is None:
        raise ApiError("Choose a valid date.")
    description = clean_text(data.get("desc"), "Description", 120)
    category = data.get("cat")
    if category not in finance.EXPENSE_CATEGORIES:
        raise ApiError("Choose a category from the list.")
    amount = json_amount(data, "amount", "Amount", minimum=1)
    expense_id = queries.add_expense(g.user["id"], day, description, category, amount)
    expense = {"id": expense_id, "date": day.isoformat(), "desc": description, "cat": category, "amount": amount}
    return jsonify(ok=True, expense=expense), 201


@app.delete("/api/expenses/<int:expense_id>")
@login_required
def api_delete_expense(expense_id):
    if queries.delete_expense(g.user["id"], expense_id) is None:
        abort(404)
    return jsonify(ok=True)


# ------------------------------------------------------------------ #
# API — Goals & Portfolio                                             #
# ------------------------------------------------------------------ #

def read_goal(data: dict, current=None) -> dict:
    icon = str(data.get("icon") or "").strip() or (current["icon"] if current else "🎯")
    if len(icon) > 8:
        raise ApiError("Emoji icon must be 8 characters or fewer.")
    return {
        "name": clean_text(data.get("name"), "Goal name", 80),
        "icon": icon,
        "target": json_amount(data, "target", "Target amount", minimum=1),
        "saved": json_amount(data, "saved", "Saved amount", default=0),
        "monthly": json_amount(data, "monthly", "Monthly contribution", default=0),
    }


@app.post("/api/goals")
@login_required
def api_create_goal():
    values = read_goal(json_body())
    goal_id = queries.create_goal(g.user["id"], **values)
    return jsonify(ok=True, goal=queries.goal_json(queries.get_goal(g.user["id"], goal_id))), 201


@app.put("/api/goals/<int:goal_id>")
@login_required
def api_update_goal(goal_id):
    current = queries.get_goal(g.user["id"], goal_id)
    if current is None:
        abort(404)
    values = read_goal(json_body(), current)  # the edit form has no icon field, so keep the old one
    queries.update_goal(g.user["id"], goal_id, **values)
    return jsonify(ok=True, goal=queries.goal_json(queries.get_goal(g.user["id"], goal_id)))


@app.delete("/api/goals/<int:goal_id>")
@login_required
def api_delete_goal(goal_id):
    if queries.delete_goal(g.user["id"], goal_id) is None:
        abort(404)
    return jsonify(ok=True)


@app.post("/api/goals/<int:goal_id>/contribute")
@login_required
def api_contribute(goal_id):
    goal = queries.get_goal(g.user["id"], goal_id)
    if goal is None:
        abort(404)
    if goal["monthly"] <= 0:
        raise ApiError("Set a monthly contribution for this goal first.")
    queries.add_contribution(g.user["id"], goal_id, goal["monthly"], date.today())
    return jsonify(ok=True, goal=queries.goal_json(queries.get_goal(g.user["id"], goal_id)))


# ------------------------------------------------------------------ #
# API — Promotion & Salary Scaler                                     #
# ------------------------------------------------------------------ #

def suggested_salary(current: int) -> int:
    """Where the scaler slider starts: ₹30,000 as in the original page, or a 20% raise if that's higher."""
    return min(SCALER_MAX, max(30_000, finance.round_half_up(max(0, current) * 1.2, 1000)))


def salary_arg(raw: str | None, default: int) -> int:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return min(MAX_AMOUNT, max(0, finance.round_half_up(value)))


def scaler_preview(plan: dict, salary: int, include_support: bool) -> dict:
    support = plan["other_income"] if include_support else 0
    scaled = finance.scale_plan(plan["buckets"], salary, support)
    rows = [
        {"id": b["key"], "name": b["name"], "current": b["amount"], "scaled": scaled[b["key"]],
         "diff": scaled[b["key"]] - b["amount"]}
        for b in plan["buckets"]
    ]
    return {
        "salary": salary,
        "includeSupport": include_support,
        "support": plan["other_income"],
        "newTotal": salary + support,
        "currentTotal": sum(b["amount"] for b in plan["buckets"]),
        "rows": rows,
        "projection": finance.wealth_projection(finance.template_buckets(scaled)),
    }


@app.get("/api/scaler")
@login_required
def api_scaler_preview():
    plan = queries.get_plan(g.user["id"])
    salary = salary_arg(request.args.get("salary"), plan["salary"])
    return jsonify(scaler_preview(plan, salary, request.args.get("include_support", "1") != "0"))


@app.post("/api/scaler/apply")
@login_required
def api_apply_scaler():
    data = json_body()
    salary = json_amount(data, "salary", "New salary")
    plan = queries.get_plan(g.user["id"])
    support = plan["other_income"] if data.get("includeSupport", True) is not False else 0
    scaled = finance.scale_plan(plan["buckets"], salary, support)
    queries.save_plan(g.user["id"], salary, support, plan["emi_active"], scaled)
    return jsonify(ok=True, state=queries.get_state(g.user["id"]))


# ------------------------------------------------------------------ #
# API — Export / Import / Reset                                       #
# ------------------------------------------------------------------ #

@app.get("/api/export")
@login_required
def api_export():
    payload = json.dumps(backup.export_user_data(g.user["id"]), indent=2, ensure_ascii=False)
    filename = f"rupeeflow-backup-{date.today().isoformat()}.json"
    return Response(payload, mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.post("/api/import")
@login_required
def api_import():
    """Replace the plan, expenses and goals with a backup file (sent as the request body)."""
    try:
        data = backup.load_backup(request.get_data())
    except backup.BackupError as error:
        raise ApiError(str(error)) from None
    counts = backup.restore_backup(g.user["id"], data)
    message = f"Data imported: {plural(counts['expenses'], 'expense')} and {plural(counts['goals'], 'goal')}."
    if counts["skipped"]:
        message += f" Skipped {plural(counts['skipped'], 'entry', 'entries')} that weren't valid."
    return jsonify(ok=True, message=message, counts=counts, state=queries.get_state(g.user["id"]))


@app.post("/api/reset")
@login_required
def api_reset():
    queries.reset_plan(g.user["id"])
    return jsonify(ok=True, state=queries.get_state(g.user["id"]))


# ------------------------------------------------------------------ #
# Errors                                                              #
# ------------------------------------------------------------------ #

ERROR_PAGES = {
    404: ("Page not found", "That page doesn't exist, or it belongs to another account."),
    405: ("Not allowed", "That address can't be opened directly. Use the buttons in the app."),
    500: ("Something went wrong", "RupeeFlow hit an unexpected error. Your saved data is safe; please try again."),
}


@app.errorhandler(ApiError)
def api_error(error):
    return jsonify(ok=False, error=str(error)), 400


@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def error_page(error):
    code = getattr(error, "code", 500) or 500
    title, message = ERROR_PAGES.get(code, ERROR_PAGES[500])
    if wants_json():
        return jsonify(ok=False, error=title), code
    return render_template("error.html", code=code, title=title, message=message), code


@app.errorhandler(413)
def file_too_large(_error):
    message = "That file is too large to import (the limit is 2 MB)."
    if wants_json():
        return jsonify(ok=False, error=message), 413
    flash(message, "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True, port=5001)
