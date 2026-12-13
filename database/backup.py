"""Export and import RupeeFlow JSON backups.

The file keeps the keys of the original single-page RupeeFlow (income.salary,
income.support, emiActive, buckets[].id/amount, expenses[].desc/cat, goals[]),
so a backup exported from that app imports here, and this app's exports still
open there.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime

import finance
from .db import get_db
from .queries import get_plan, write_plan

MAX_AMOUNT = 10_00_00_000  # ₹10 crore, the upper bound for any single amount
MAX_EXPENSES = 20_000
MAX_GOALS = 500
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BackupError(ValueError):
    """The file can't be imported. The message is safe to show to the user."""


# --------------------------------------------------------------------------- #
# Export                                                                      #
# --------------------------------------------------------------------------- #


def export_user_data(user_id: int) -> dict:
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
    contributions: dict[int, list] = {}
    for row in db.execute(
        """
        SELECT c.goal_id, c.date, c.amount FROM goal_contributions AS c
        JOIN goals AS g ON g.id = c.goal_id
        WHERE g.user_id = ? ORDER BY c.id
        """,
        (user_id,),
    ):
        contributions.setdefault(row["goal_id"], []).append({"date": row["date"], "amount": row["amount"]})

    return {
        "app": "RupeeFlow",
        "version": 2,
        "exportedAt": datetime.now().replace(microsecond=0).isoformat(),
        "income": {"salary": plan["salary"], "support": plan["other_income"]},
        "emiActive": plan["emi_active"],
        "buckets": [
            {"id": b["key"], "name": b["name"], "category": b["category"],
             "amount": b["amount"], "color": b["color"]}
            for b in plan["buckets"]
        ],
        "expenses": [
            {"id": f"exp_{e['id']}", "date": e["date"], "desc": e["description"],
             "cat": e["category"], "amount": e["amount"]}
            for e in expenses
        ],
        "goals": [
            {"id": f"goal_{g['id']}", "name": g["name"], "target": g["target"], "saved": g["saved"],
             "monthly": g["monthly"], "icon": g["icon"], "contributions": contributions.get(g["id"], [])}
            for g in goals
        ],
    }


# --------------------------------------------------------------------------- #
# Import                                                                      #
# --------------------------------------------------------------------------- #


def load_backup(raw: bytes) -> dict:
    """Parse and check a backup file before anything is written.

    Raises BackupError when the file as a whole can't be used. A single bad row
    (say, an expense with no amount) is skipped and counted instead.
    """
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BackupError("That file isn't valid JSON. Choose a RupeeFlow backup (.json).") from None

    if not isinstance(data, dict) or not isinstance(data.get("income"), dict) \
            or not isinstance(data.get("buckets"), list):
        raise BackupError("That file doesn't look like a RupeeFlow backup: it has no income or buckets.")

    expenses_in = data.get("expenses") or []
    goals_in = data.get("goals") or []
    if not isinstance(expenses_in, list) or not isinstance(goals_in, list):
        raise BackupError("That backup's expenses or goals aren't lists, so it can't be imported.")
    if len(expenses_in) > MAX_EXPENSES or len(goals_in) > MAX_GOALS:
        raise BackupError(f"That backup is too large (the limit is {MAX_EXPENSES:,} expenses and {MAX_GOALS} goals).")

    income = data["income"]
    try:
        salary = _amount(income.get("salary", 0))
        other_income = _amount(income.get("support", income.get("other_income", 0)))
    except ValueError:
        raise BackupError("That backup's income isn't a valid amount.") from None

    skipped = 0
    amounts = {key: 0 for key in finance.BUCKET_KEYS}
    for item in data["buckets"]:
        key = item.get("id") if isinstance(item, dict) else None
        if key not in amounts:
            skipped += 1
            continue
        try:
            amounts[key] = _amount(item.get("amount", 0))
        except ValueError:
            skipped += 1

    expenses = []
    for item in expenses_in:
        try:
            expenses.append(_expense(item))
        except ValueError:
            skipped += 1

    goals = []
    for item in goals_in:
        try:
            goals.append(_goal(item))
        except ValueError:
            skipped += 1

    return {
        "salary": salary,
        "other_income": other_income,
        "emi_active": data.get("emiActive") in (True, "true"),
        "amounts": amounts,
        "expenses": expenses,
        "goals": goals,
        "skipped": skipped,
    }


def restore_backup(user_id: int, backup: dict) -> dict:
    """Replace the user's plan, expenses and goals with a checked backup, in one transaction."""
    db = get_db()
    with db:
        write_plan(db, user_id, backup["salary"], backup["other_income"],
                   backup["emi_active"], backup["amounts"])
        db.execute("DELETE FROM expenses WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM goals WHERE user_id = ?", (user_id,))  # contributions cascade
        # Backups list expenses newest first; insert oldest first so ids keep the same order.
        db.executemany(
            "INSERT INTO expenses (user_id, date, description, category, amount) VALUES (?, ?, ?, ?, ?)",
            [(user_id, e["date"], e["description"], e["category"], e["amount"])
             for e in reversed(backup["expenses"])],
        )
        for goal in backup["goals"]:
            cursor = db.execute(
                "INSERT INTO goals (user_id, name, icon, target, saved, monthly) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, goal["name"], goal["icon"], goal["target"], goal["saved"], goal["monthly"]),
            )
            db.executemany(
                "INSERT INTO goal_contributions (goal_id, amount, date) VALUES (?, ?, ?)",
                [(cursor.lastrowid, c["amount"], c["date"]) for c in goal["contributions"]],
            )
    return {"expenses": len(backup["expenses"]), "goals": len(backup["goals"]), "skipped": backup["skipped"]}


# --------------------------------------------------------------------------- #
# Field checks (each raises ValueError for a bad value)                       #
# --------------------------------------------------------------------------- #


def _amount(value, minimum: int = 0) -> int:
    """A whole-rupee amount between `minimum` and MAX_AMOUNT."""
    if isinstance(value, bool):
        raise ValueError("not an amount")
    if isinstance(value, str):
        value = value.replace(",", "").replace("₹", "").strip()
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("not an amount") from None
    if not math.isfinite(number):
        raise ValueError("not an amount")
    amount = finance.round_half_up(number)
    if amount < minimum or amount > MAX_AMOUNT:
        raise ValueError("amount out of range")
    return amount


def _date(value) -> str:
    text = str(value or "").strip()[:10]  # tolerate full ISO timestamps
    if not _ISO_DATE.match(text):
        raise ValueError("not a date")
    date.fromisoformat(text)  # rejects impossible dates like 2026-02-31
    return text


def _text(value, limit: int) -> str:
    text = " ".join(str(value).split()) if isinstance(value, (str, int, float)) else ""
    if not text:
        raise ValueError("empty text")
    return text[:limit]


def _expense(item) -> dict:
    if not isinstance(item, dict):
        raise ValueError("not an expense")
    return {
        "date": _date(item.get("date")),
        "description": _text(item.get("desc", item.get("description")), 120),
        "category": finance.normalize_category(item.get("cat", item.get("category"))),
        "amount": _amount(item.get("amount"), minimum=1),
    }


def _goal(item) -> dict:
    if not isinstance(item, dict):
        raise ValueError("not a goal")
    icon = item.get("icon")
    icon = icon.strip()[:8] if isinstance(icon, str) and icon.strip() else "🎯"
    history = item.get("contributions")
    contributions = []
    for entry in history if isinstance(history, list) else []:
        if not isinstance(entry, dict):
            continue
        try:
            contributions.append({"date": _date(entry.get("date")),
                                  "amount": _amount(entry.get("amount"), minimum=1)})
        except ValueError:
            continue
    return {
        "name": _text(item.get("name"), 80),
        "icon": icon,
        "target": _amount(item.get("target"), minimum=1),
        "saved": _amount(item.get("saved", 0)),
        "monthly": _amount(item.get("monthly", 0)),
        "contributions": contributions,
    }
