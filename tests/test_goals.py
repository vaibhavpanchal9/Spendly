import json

import pytest


def new_goal(api, **fields):
    data = {"name": "MacBook Air", "target": 90000, "saved": 10000, "monthly": 5000, "icon": "💻"}
    data.update(fields)
    response = api("POST", "/api/goals", data)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["goal"]


def test_create_goal(api, state, user):
    goal = new_goal(api)
    assert {k: goal[k] for k in ("name", "target", "saved", "monthly", "icon")} == {
        "name": "MacBook Air", "target": 90000, "saved": 10000, "monthly": 5000, "icon": "💻",
    }
    assert state()["goals"] == [goal]


def test_edit_keeps_the_icon_when_the_form_has_none(api, user):
    goal = new_goal(api)
    response = api("PUT", f"/api/goals/{goal['id']}", {"name": "MacBook Pro", "target": 150000, "saved": 12000, "monthly": 6000})
    updated = response.get_json()["goal"]
    assert (updated["name"], updated["target"], updated["saved"], updated["monthly"], updated["icon"]) == (
        "MacBook Pro", 150000, 12000, 6000, "💻")


def test_contribution_adds_the_monthly_amount_and_is_recorded(client, api, user):
    goal = new_goal(api)
    response = api("POST", f"/api/goals/{goal['id']}/contribute")
    assert response.get_json()["goal"]["saved"] == 15000

    backup = json.loads(client.get("/api/export").data)
    contributions = backup["goals"][0]["contributions"]
    assert [c["amount"] for c in contributions] == [5000]


def test_goal_without_a_monthly_amount_cannot_log_a_contribution(api, state, user):
    goal = new_goal(api, monthly=0)
    response = api("POST", f"/api/goals/{goal['id']}/contribute")
    assert response.status_code == 400
    assert "monthly contribution" in response.get_json()["error"]
    assert state()["goals"][0]["saved"] == 10000


def test_delete_goal(api, state, user):
    goal = new_goal(api)
    assert api("DELETE", f"/api/goals/{goal['id']}").status_code == 200
    assert state()["goals"] == []


@pytest.mark.parametrize("fields, message", [
    ({"name": ""}, "Goal name is required"),
    ({"target": 0}, "at least ₹1"),
    ({"saved": -5}, "at least ₹0"),
    ({"icon": "🎯" * 9}, "8 characters or fewer"),
])
def test_invalid_goals_are_refused(api, user, fields, message):
    data = {"name": "Bike", "target": 1000, "saved": 0, "monthly": 100}
    data.update(fields)
    response = api("POST", "/api/goals", data)
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_goals_belong_to_their_owner(client, api, signup, state):
    signup(email="first@example.com")
    goal = new_goal(api, name="Secret plan")

    client.post("/logout")
    signup(email="second@example.com")
    assert api("PUT", f"/api/goals/{goal['id']}", {"name": "Mine now", "target": 1}).status_code == 404
    assert api("POST", f"/api/goals/{goal['id']}/contribute").status_code == 404
    assert api("DELETE", f"/api/goals/{goal['id']}").status_code == 404
    assert state()["goals"] == []
