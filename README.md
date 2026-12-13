# RupeeFlow — Personal Money OS

A personal budgeting web app in Indian rupees. You split your monthly income across nine
budget "buckets", log daily expenses against this month's spending budget, track savings
goals, and see what a salary raise would do to your plan.

It started as a single HTML file that kept data in the browser. This version is a Flask app
with the same page and layout, and it keeps each user's data in a SQLite database.

## What it does

The app is one page with four tabs:

1. **Dashboard & Budget Plan**: enter salary and parental support, then split them across
   nine buckets (SIPs, stocks, gold, emergency fund, EMI, travel and short-term goals, daily
   spends) with sliders. A banner says whether every rupee is assigned, and a doughnut chart
   shows the split. Changes save automatically.
2. **Daily Expense Log**: log expenses by date, description, category and amount. It shows
   how much of this month's daily-spend budget is left and a safe amount per day for the
   rest of the month. You can filter by category and search.
3. **Goals & Portfolio**: savings goals with progress bars and months to target. Logging a
   monthly contribution adds to the saved amount.
4. **Promotion & Salary Scaler**: pick a new salary. Income above the current plan is split
   50% investments, 25% goals and emergency fund, 25% daily spends, and the EMI is capped
   at 10% of salary. It also shows a 1, 3 and 5-year projection of the invested amounts.
   You can apply the new plan.

In the header: **Export JSON** (download a backup), **Import JSON** (restore one, including
backups from the original single-file version), **Reset** (back to the starter plan, after
a confirmation) and **Sign out**.

## Tech stack

- **Backend:** Python, Flask, Werkzeug (password hashing), Jinja templates
- **Database:** SQLite through Python's built-in `sqlite3`, plain SQL, no ORM
- **Frontend:** HTML, CSS and plain JavaScript; Chart.js for the charts
- **Tests:** pytest and pytest-flask

## Project structure

```
app.py            Flask app: pages, sign-in, the JSON API under /api
finance.py        money math: salary scaler, wealth projection, ₹ formatting
database/
  db.py           SQLite connection, tables, demo data
  queries.py      all SQL reads and writes, always filtered by user
  backup.py       JSON export and import
templates/        HTML pages (index.html is the four-tab app)
static/           style.css, main.js (shared helpers), app.js (page logic and charts)
tests/            pytest tests
```

## Run it locally

```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py                  # opens on http://127.0.0.1:5001
```

Optional demo account with sample data:

```
flask --app app seed-db        # sign in with demo@example.com / demo1234
```

The database and the secret key are created in `instance/`, which is not committed.

## Tests

```
pytest
```

The tests cover the money math, sign-in, the JSON API, users not reaching each other's
data, CSRF protection, and backup import and export.

## Security basics

- Passwords are stored hashed, never as plain text.
- Every database query is filtered by the signed-in user.
- Changes need a CSRF token (a secret per session that stops other sites from sending
  requests as you).
- User text is escaped before it is shown on the page.

## What does not work / limitations

- **Not deployed.** It runs only on your own computer with Flask's development server.
- **Needs internet** for Chart.js and the Inter font, which load from CDNs.
- **The nine buckets are fixed.** You can change their amounts, but not add, remove or
  rename them.
- **Expenses can't be edited**, only deleted and added again.
- **One active plan.** Changing the plan mid-month changes the whole month; there is no
  history of past months' plans.
- **Whole rupees only.** Paise are rounded.
- **No password reset** and no email verification.
- **The dashboard totals are computed in JavaScript and have no automated tests.** The
  pytest tests cover the server only.
- **The wealth projection assumes fixed yearly returns** (12% equity, 9% gold, 6% emergency
  fund). It is an illustration, not financial advice.
