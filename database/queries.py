"""Data access for RupeeFlow.

Every function that reads or changes someone's data takes their user_id and
filters by it, so one account can never see or edit another account's rows.
Writes run inside `with db:`, which commits on success and rolls back on error.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from werkzeug.security import check_password_hash, generate_password_hash

import finance
from .db import get_db

# --------------------------------------------------------------------------- #
# Users                                                                       #
# --------------------------------------------------------------------------- #


def create_user(name: str, email: str, password: str, salary: int, other_income: int) -> int:
    """Create an account with a starter plan scaled to its income. Returns the new user's id."""
    db = get_db()
    with db:
        cursor = db.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email.strip().lower(), generate_password_hash(password)),
        )
        user_id = cursor.lastrowid
        write_plan(db, user_id, salary, other_income, False, finance.starter_plan(salary, other_income))
    return user_id


def get_user(user_id: int) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT id, name, email, created_at FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def get_user_by_email(email: str) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
    ).fetchone()


def authenticate(email: str, password: str) -> sqlite3.Row | None:
    """The user with this email and password, or None."""
    user = get_user_by_email(email)
    if user is not None and check_password_hash(user["password_hash"], password):
        return user
    return None


# --------------------------------------------------------------------------- #
# The page's state                                                            #
# --------------------------------------------------------------------------- #


def get_state(user_id: int) -> dict:
    """Everything the RupeeFlow page needs, shaped like the original app's state."""
    plan = get_plan(user_id)
    db = get_db()
    expenses = db.execute(
        """
        SELECT id, date, description, category, amount FROM expenses
        WHERE user_id = ? ORDER BY date DESC, id DESC
        """,
        (user_id,),
    ).fetchall()
    goals = db.execute(
        "SELECT id, name, icon, target, saved, monthly FROM goals WHERE user_id = ? ORDER BY id",
        (user_id,),
    ).fetchall()
    return {
        "income": {"salary": plan["salary"], "support": plan["other_income"]},
        "emiActive": plan["emi_active"],
        "buckets": [
            {"id": b["key"], "name": b["name"], "category": b["category"],
             "amount": b["amount"], "color": b["color"]}
            for b in plan["buckets"]
        ],
        "expenses": [expense_json(row) for row in expenses],
        "goals": [goal_json(row) for row in goals],
    }


def expense_json(row) -> dict:
    return {"id": row["id"], "date": row["date"], "desc": row["description"],
            "cat": row["category"], "amount": row["amount"]}


def goal_json(row) -> dict:
    return {"id": row["id"], "name": row["name"], "target": row["target"], "saved": row["saved"],
            "monthly": row["monthly"], "icon": row["icon"]}


# --------------------------------------------------------------------------- #
# Budget plan                                                                 #
# --------------------------------------------------------------------------- #


def get_plan(user_id: int) -> dict:
    """Income, the EMI toggle and the nine buckets (display order, amounts filled in)."""
    db = get_db()
    settings = db.execute(
        "SELECT salary, other_income, emi_active FROM budget_settings WHERE user_id = ?", (user_id,)
    ).fetchone()
    amounts = {
        row["key"]: row["amount"]
        for row in db.execute("SELECT key, amount FROM budget_buckets WHERE user_id = ?", (user_id,))
    }
    return {
        "salary": settings["salary"] if settings else 0,
        "other_income": settings["other_income"] if settings else 0,
        "emi_active": bool(settings["emi_active"]) if settings else False,
        "buckets": finance.template_buckets(amounts),
    }


def save_plan(user_id: int, salary: int, other_income: int, emi_active: bool, amounts: dict) -> None:
    db = get_db()
    with db:
        write_plan(db, user_id, salary, other_income, emi_active, amounts)


def reset_plan(user_id: int) -> None:
    """Back to the starter plan for the current income, EMI off. Expenses and goals are kept."""
    plan = get_plan(user_id)
    salary, other = plan["salary"], plan["other_income"]
    save_plan(user_id, salary, other, False, finance.starter_plan(salary, other))


def write_plan(db: sqlite3.Connection, user_id: int, salary: int, other_income: int,
               emi_active: bool, amounts: dict) -> None:
    """Upsert income, the EMI toggle and all nine bucket amounts (call inside a transaction)."""
    db.execute(
        """
        INSERT INTO budget_settings (user_id, salary, other_income, emi_active)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (user_id) DO UPDATE SET
            salary = excluded.salary,
            other_income = excluded.other_income,
            emi_active = excluded.emi_active,
            updated_at = datetime('now')
        """,
        (user_id, int(salary), int(other_income), int(bool(emi_active))),
    )
    db.executemany(
        """
        INSERT INTO budget_buckets (user_id, key, amount) VALUES (?, ?, ?)
        ON CONFLICT (user_id, key) DO UPDATE SET amount = excluded.amount
        """,
        [(user_id, key, int(amounts.get(key, 0))) for key in finance.BUCKET_KEYS],
    )


# --------------------------------------------------------------------------- #
# Expenses                                                                    #
# --------------------------------------------------------------------------- #


def get_expense(user_id: int, expense_id: int) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT id, date, description, category, amount FROM expenses WHERE id = ? AND user_id = ?",
        (expense_id, user_id),
    ).fetchone()


def add_expense(user_id: int, day: date, description: str, category: str, amount: int) -> int:
    db = get_db()
    with db:
        cursor = db.execute(
            "INSERT INTO expenses (user_id, date, description, category, amount) VALUES (?, ?, ?, ?, ?)",
            (user_id, day.isoformat(), description, category, int(amount)),
        )
    return cursor.lastrowid


def delete_expense(user_id: int, expense_id: int) -> sqlite3.Row | None:
    """Delete one expense. Returns the deleted row, or None if it isn't this user's."""
    db = get_db()
    with db:
        row = get_expense(user_id, expense_id)
        if row is not None:
            db.execute("DELETE FROM expenses WHERE id = ? AND user_id = ?", (expense_id, user_id))
    return row


# --------------------------------------------------------------------------- #
# Goals                                                                       #
# --------------------------------------------------------------------------- #


def get_goal(user_id: int, goal_id: int) -> sqlite3.Row | None:
    return get_db().execute(
        "SELECT id, name, icon, target, saved, monthly FROM goals WHERE id = ? AND user_id = ?",
        (goal_id, user_id),
    ).fetchone()


def create_goal(user_id: int, name: str, icon: str, target: int, saved: int, monthly: int) -> int:
    db = get_db()
    with db:
        cursor = db.execute(
            "INSERT INTO goals (user_id, name, icon, target, saved, monthly) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, name, icon, int(target), int(saved), int(monthly)),
        )
    return cursor.lastrowid


def update_goal(user_id: int, goal_id: int, name: str, icon: str, target: int,
                saved: int, monthly: int) -> bool:
    db = get_db()
    with db:
        cursor = db.execute(
            """
            UPDATE goals SET name = ?, icon = ?, target = ?, saved = ?, monthly = ?
            WHERE id = ? AND user_id = ?
            """,
            (name, icon, int(target), int(saved), int(monthly), goal_id, user_id),
        )
    return cursor.rowcount == 1


def delete_goal(user_id: int, goal_id: int) -> sqlite3.Row | None:
    """Delete a goal and its contribution history. Returns the deleted goal, or None."""
    db = get_db()
    with db:
        row = get_goal(user_id, goal_id)
        if row is not None:
            db.execute("DELETE FROM goals WHERE id = ? AND user_id = ?", (goal_id, user_id))
    return row


def add_contribution(user_id: int, goal_id: int, amount: int, day: date) -> bool:
    """Add `amount` to the goal's saved total and record it. False if the goal isn't this user's."""
    db = get_db()
    with db:
        cursor = db.execute(
            "UPDATE goals SET saved = saved + ? WHERE id = ? AND user_id = ?",
            (int(amount), goal_id, user_id),
        )
        if cursor.rowcount != 1:
            return False
        db.execute(
            "INSERT INTO goal_contributions (goal_id, amount, date) VALUES (?, ?, ?)",
            (goal_id, int(amount), day.isoformat()),
        )
    return True
