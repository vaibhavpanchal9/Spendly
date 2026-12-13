from datetime import date

import pytest


def expense(**fields):
    data = {"date": date.today().isoformat(), "desc": "Lunch", "cat": "Food", "amount": 250}
    data.update(fields)
    return data


def test_add_expense(api, state, user):
    response = api("POST", "/api/expenses", expense(desc="Masala dosa", amount=180))
    assert response.status_code == 201
    created = response.get_json()["expense"]
    assert {k: created[k] for k in ("desc", "cat", "amount")} == {"desc": "Masala dosa", "cat": "Food", "amount": 180}
    assert state()["expenses"] == [created]


@pytest.mark.parametrize("fields, message", [
    ({"amount": 0}, "at least ₹1"),
    ({"amount": "lots"}, "must be a number"),
    ({"cat": "Crypto"}, "category from the list"),
    ({"date": "2026-02-31"}, "valid date"),
    ({"date": "yesterday"}, "valid date"),
    ({"desc": "   "}, "Description is required"),
    ({"desc": "x" * 121}, "120 characters or fewer"),
])
def test_invalid_expenses_are_refused(api, state, user, fields, message):
    response = api("POST", "/api/expenses", expense(**fields))
    assert response.status_code == 400
    assert message in response.get_json()["error"]
    assert state()["expenses"] == []


def test_expenses_come_newest_first(api, state, user):
    api("POST", "/api/expenses", expense(desc="Old", date="2026-01-05"))
    api("POST", "/api/expenses", expense(desc="New", date="2026-03-01"))
    api("POST", "/api/expenses", expense(desc="Middle", date="2026-02-10"))
    assert [e["desc"] for e in state()["expenses"]] == ["New", "Middle", "Old"]


def test_delete_expense(api, state, user):
    expense_id = api("POST", "/api/expenses", expense()).get_json()["expense"]["id"]
    assert api("DELETE", f"/api/expenses/{expense_id}").status_code == 200
    assert state()["expenses"] == []
    assert api("DELETE", f"/api/expenses/{expense_id}").status_code == 404


def test_users_cannot_touch_each_others_expenses(client, api, signup, state):
    signup(email="first@example.com")
    expense_id = api("POST", "/api/expenses", expense(desc="Private purchase")).get_json()["expense"]["id"]

    client.post("/logout")
    signup(email="second@example.com")
    assert api("DELETE", f"/api/expenses/{expense_id}").status_code == 404
    assert state()["expenses"] == []

    client.post("/logout")
    client.post("/login", data={"email": "first@example.com", "password": "secret123"})
    assert [e["desc"] for e in state()["expenses"]] == ["Private purchase"]


def test_text_in_the_embedded_page_data_cannot_break_out_of_its_script_tag(client, api, user):
    api("POST", "/api/expenses", expense(desc="</script><script>alert(1)</script>"))
    html = client.get("/").get_data(as_text=True)
    assert "</script><script>alert(1)" not in html
    assert "\\u003c/script\\u003e" in html
