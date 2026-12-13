import json
import re
from datetime import date

from database import db


def app_data(page_html: str) -> dict:
    """The state the server embeds in the RupeeFlow page."""
    match = re.search(r'<script type="application/json" id="app-data">(.*?)</script>', page_html, re.S)
    assert match, "the page should embed its data"
    return json.loads(match.group(1))


def test_the_app_needs_sign_in(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_the_api_needs_sign_in(client):
    response = client.get("/api/state")
    assert response.status_code == 401
    assert response.get_json()["ok"] is False


def test_register_opens_the_rupeeflow_page(client, user):
    page = client.get("/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    for text in ("Built for Asha Verma", "Dashboard &amp; Budget Plan", "Daily Expense Log",
                 "Goals &amp; Portfolio", "Promotion &amp; Salary Scaler", "Export JSON", "Import JSON"):
        assert text in html
    data = app_data(html)
    assert data["state"]["income"] == {"salary": 15000, "support": 10000}
    assert sum(b["amount"] for b in data["state"]["buckets"]) == 25000


def test_register_validates_every_field(signup):
    response = signup(email="not-an-email", password="short", salary="lots")
    assert response.status_code == 400
    text = response.get_data(as_text=True)
    assert "valid email" in text
    assert "at least 8 characters" in text
    assert "must be a number" in text


def test_register_rejects_a_taken_email(client, signup, user):
    client.post("/logout")
    response = signup(email="ASHA@example.com")
    assert response.status_code == 400
    assert "already exists" in response.get_data(as_text=True)


def test_login_and_logout(client, user):
    client.post("/logout")
    assert client.get("/").status_code == 302

    wrong = client.post("/login", data={"email": user["email"], "password": "not-the-password"})
    assert wrong.status_code == 401

    right = client.post("/login", data={"email": "ASHA@example.com", "password": user["password"]})
    assert right.status_code == 302
    assert right.headers["Location"].endswith("/")


def test_login_never_redirects_off_site(client, user):
    client.post("/logout")
    response = client.post("/login", data={**user, "next": "//evil.example/steal"})
    assert response.headers["Location"] == "/"


def test_logout_needs_post(client, user):
    assert client.get("/logout").status_code == 405


def test_changes_need_the_csrf_token_when_protection_is_on(app, client, user):
    app.config["CSRF_ENABLED"] = True
    client.get("/")  # rendering the page issues the token
    with client.session_transaction() as session:
        token = session["_csrf"]
    expense = {"date": date.today().isoformat(), "desc": "Forged chai", "cat": "Food", "amount": 10}

    forged = client.post("/api/expenses", json=expense)
    assert forged.status_code == 400
    assert forged.get_json()["ok"] is False

    genuine = client.post("/api/expenses", json=expense, headers={"X-CSRF-Token": token})
    assert genuine.status_code == 201
    assert [e["desc"] for e in client.get("/api/state").get_json()["expenses"]] == ["Forged chai"]


def test_seed_command_creates_a_working_demo_account(app, client):
    result = app.test_cli_runner().invoke(args=["seed-db"])
    assert "Demo account created" in result.output
    again = app.test_cli_runner().invoke(args=["seed-db"])
    assert "already exists" in again.output

    signed_in = client.post("/login", data={"email": db.DEMO_EMAIL, "password": db.DEMO_PASSWORD})
    assert signed_in.status_code == 302
    assert client.get("/").status_code == 200
    state = client.get("/api/state").get_json()
    assert len(state["expenses"]) == 12
    assert [g["name"] for g in state["goals"]] == ["Home Projector", "Trip Fund", "Emergency Fund (6 Months)"]
    assert sum(b["amount"] for b in state["buckets"]) == 25000


def test_unknown_pages_get_the_error_page(client):
    response = client.get("/no-such-page")
    assert response.status_code == 404
    assert "Page not found" in response.get_data(as_text=True)


def test_unknown_api_routes_answer_in_json(client, user):
    response = client.get("/api/nothing-here")
    assert response.status_code == 404
    assert response.get_json()["ok"] is False
