"""SQLite connection, schema and demo data.

    get_db()   this request's connection (rows act like dicts, foreign keys on)
    init_db()  create every table; safe to run again
    seed_db()  add a demo account with a month of sample data

CLI:  flask --app app init-db    |    flask --app app seed-db
"""

from __future__ import annotations

import os
import sqlite3
from datetime import date, timedelta

import click
from flask import current_app, g

import finance

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Monthly income and the "EMI active this month?" toggle (one row per user).
CREATE TABLE IF NOT EXISTS budget_settings (
    user_id      INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    salary       INTEGER NOT NULL DEFAULT 0 CHECK (salary >= 0),
    other_income INTEGER NOT NULL DEFAULT 0 CHECK (other_income >= 0),
    emi_active   INTEGER NOT NULL DEFAULT 0 CHECK (emi_active IN (0, 1)),
    updated_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- One amount per plan bucket; names, categories and colours live in finance.BUCKET_TEMPLATE.
CREATE TABLE IF NOT EXISTS budget_buckets (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key     TEXT    NOT NULL,
    amount  INTEGER NOT NULL DEFAULT 0 CHECK (amount >= 0),
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS expenses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    date        TEXT    NOT NULL,
    description TEXT    NOT NULL,
    category    TEXT    NOT NULL,
    amount      INTEGER NOT NULL CHECK (amount > 0),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses (user_id, date);

CREATE TABLE IF NOT EXISTS goals (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT    NOT NULL,
    icon       TEXT    NOT NULL DEFAULT '🎯',
    target     INTEGER NOT NULL CHECK (target > 0),
    saved      INTEGER NOT NULL DEFAULT 0 CHECK (saved >= 0),
    monthly    INTEGER NOT NULL DEFAULT 0 CHECK (monthly >= 0),
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Each "Log Monthly Contribution" click, so it can be reviewed and undone.
CREATE TABLE IF NOT EXISTS goal_contributions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id    INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    amount     INTEGER NOT NULL CHECK (amount > 0),
    date       TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_contributions_goal ON goal_contributions (goal_id);
"""


def get_db() -> sqlite3.Connection:
    """This request's SQLite connection, with dict-like rows and foreign keys enabled."""
    if "db" not in g:
        path = current_app.config["DATABASE"]
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _ensure_schema(conn)
        g.db = conn
    return g.db


def _ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the tables the first time a database file is used (or after it was deleted)."""
    if conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()


def close_db(exc: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db() -> None:
    """Create every table. Safe to run on an existing database."""
    conn = get_db()
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


# --------------------------------------------------------------------------- #
# Demo data                                                                   #
# --------------------------------------------------------------------------- #

DEMO_NAME = "Demo User"
DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo1234"

# (days after the 1st of this month, description, category, amount)
_SAMPLE_EXPENSES = (
    (0, "Monthly groceries", "Food", 1450),
    (0, "Metro / Commute Pass", "Transport", 180),
    (1, "Morning Coffee & Breakfast", "Food", 120),
    (2, "Electricity bill", "Bills", 1200),
    (3, "Gym membership", "Gym", 1000),
    (5, "Pharmacy", "Health", 340),
    (6, "Movie night", "Outings", 600),
    (8, "Mobile recharge", "Bills", 299),
    (10, "Cotton t-shirt", "Shopping", 799),
    (11, "Chai & snacks", "Food", 80),
)
# Last month's spends: listed in history, but not counted against this month's budget.
_LAST_MONTH_EXPENSES = (
    (-3, "Weekend trip snacks", "Outings", 450),
    (-9, "Auto rickshaw", "Transport", 120),
)
_SAMPLE_GOALS = (
    {"name": "Home Projector", "icon": "🎬", "target": 25000, "saved": 2500, "monthly": 2500},
    {"name": "Trip Fund", "icon": "✈️", "target": 30000, "saved": 2500, "monthly": 2500},
    {"name": "Emergency Fund (6 Months)", "icon": "🛡️", "target": 70000, "saved": 3000, "monthly": 500},
)


def seed_db() -> bool:
    """Add the demo account with sample data. Returns False if it already exists."""
    from . import queries  # imported here to avoid a circular import

    if queries.get_user_by_email(DEMO_EMAIL):
        return False

    salary, other = finance.TEMPLATE_SALARY, finance.TEMPLATE_OTHER_INCOME
    user_id = queries.create_user(DEMO_NAME, DEMO_EMAIL, DEMO_PASSWORD, salary, other)
    # The demo shows RupeeFlow's original ₹25,000 plan exactly.
    queries.save_plan(user_id, salary, other, False,
                      {spec["key"]: spec["amount"] for spec in finance.BUCKET_TEMPLATE})

    today = date.today()
    first = today.replace(day=1)
    for offset, description, category, amount in _SAMPLE_EXPENSES:
        day = min(first + timedelta(days=offset), today)
        queries.add_expense(user_id, day, description, category, amount)
    for offset, description, category, amount in _LAST_MONTH_EXPENSES:
        queries.add_expense(user_id, first + timedelta(days=offset), description, category, amount)
    for goal in _SAMPLE_GOALS:
        queries.create_goal(user_id, **goal)
    return True


# --------------------------------------------------------------------------- #
# Flask wiring                                                                #
# --------------------------------------------------------------------------- #


@click.command("init-db")
def init_db_command() -> None:
    """Create the database tables."""
    init_db()
    click.echo(f"Database ready: {current_app.config['DATABASE']}")


@click.command("seed-db")
def seed_db_command() -> None:
    """Add a demo account with sample data."""
    if seed_db():
        click.echo(f"Demo account created. Sign in with {DEMO_EMAIL} / {DEMO_PASSWORD}")
    else:
        click.echo(f"The demo account already exists ({DEMO_EMAIL} / {DEMO_PASSWORD}).")


def init_app(app) -> None:
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(seed_db_command)
