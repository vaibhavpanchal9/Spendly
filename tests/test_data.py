import json
from datetime import date

import finance

# Shaped like a backup exported by the original single-file RupeeFlow (its localStorage state).
ORIGINAL_BACKUP = {
    "income": {"salary": 18000, "support": 7000},
    "emiActive": True,
    "buckets": [
        {"id": spec["key"], "name": spec["name"], "category": spec["category"],
         "amount": spec["amount"], "color": spec["color"]}
        for spec in finance.BUCKET_TEMPLATE
    ] + [{"id": "mystery", "amount": 5}],
    "expenses": [
        {"id": "exp_2", "date": "2026-12-02", "desc": "Metro / Commute Pass", "cat": "Transit", "amount": 180},
        {"id": "exp_1", "date": "2026-12-01", "desc": "<b>Coffee</b>", "cat": "Food", "amount": 120},
        {"id": "exp_0", "date": "yesterday", "desc": "Broken row", "cat": "Food", "amount": 50},
    ],
    "goals": [
        {"id": "goal_1", "name": "Home Projector", "target": 25000, "saved": 2500, "monthly": 2500, "icon": "🎬"},
    ],
}


def upload(client, payload):
    raw = payload if isinstance(payload, (bytes, str)) else json.dumps(payload)
    return client.post("/api/import", data=raw, content_type="application/json")


def test_importing_an_original_rupeeflow_backup(client, user):
    response = upload(client, ORIGINAL_BACKUP)
    assert response.status_code == 200
    body = response.get_json()
    assert "Skipped 2 entries" in body["message"]  # the unknown bucket and the bad date

    state = body["state"]
    assert state["income"] == {"salary": 18000, "support": 7000}
    assert state["emiActive"] is True
    assert sum(b["amount"] for b in state["buckets"]) == 25000
    assert [(e["desc"], e["cat"]) for e in state["expenses"]] == [
        ("Metro / Commute Pass", "Transport"),  # "Transit" was renamed
        ("<b>Coffee</b>", "Food"),  # kept as text; the page escapes it when showing it
    ]
    assert [g["name"] for g in state["goals"]] == ["Home Projector"]


def test_files_that_are_not_backups_are_refused(client, user):
    for payload, message in (
        (b"not json", "isn't valid JSON"),
        (b"[]", "doesn't look like a RupeeFlow backup"),
        (json.dumps({"income": {}}), "doesn't look like a RupeeFlow backup"),
        (json.dumps({"income": {"salary": "lots"}, "buckets": []}), "income isn't a valid amount"),
    ):
        response = upload(client, payload)
        assert response.status_code == 400
        assert message in response.get_json()["error"]
    assert client.get("/api/state").get_json()["income"]["salary"] == 15000  # nothing changed


def test_export_then_import_round_trips(client, api, user):
    api("POST", "/api/expenses", {"date": date.today().isoformat(), "desc": "Lunch", "cat": "Food", "amount": 250})
    goal = api("POST", "/api/goals", {"name": "Trip", "target": 30000, "saved": 0, "monthly": 2500}).get_json()["goal"]
    api("POST", f"/api/goals/{goal['id']}/contribute")

    exported = client.get("/api/export")
    assert exported.headers["Content-Disposition"].startswith("attachment;")
    payload = json.loads(exported.data)
    assert payload["income"] == {"salary": 15000, "support": 10000}
    assert len(payload["buckets"]) == 9
    assert payload["expenses"][0]["desc"] == "Lunch"
    assert payload["goals"][0]["contributions"][0]["amount"] == 2500

    assert upload(client, payload).status_code == 200
    again = json.loads(client.get("/api/export").data)
    strip = lambda rows: [{k: v for k, v in row.items() if k != "id"} for row in rows]  # noqa: E731
    assert strip(again["expenses"]) == strip(payload["expenses"])
    assert strip(again["goals"]) == strip(payload["goals"])
    assert again["buckets"] == payload["buckets"]


def test_reset_restores_the_plan_and_keeps_expenses_and_goals(api, user):
    zeros = [{"id": key, "amount": 0} for key in finance.BUCKET_KEYS]
    api("PUT", "/api/plan", {"income": {"salary": 15000, "support": 10000}, "emiActive": True, "buckets": zeros})
    api("POST", "/api/expenses", {"date": date.today().isoformat(), "desc": "Keep me", "cat": "Food", "amount": 99})
    api("POST", "/api/goals", {"name": "Keep this goal", "target": 1000})

    state = api("POST", "/api/reset").get_json()["state"]
    assert sum(b["amount"] for b in state["buckets"]) == 25000
    assert state["emiActive"] is False
    assert [e["desc"] for e in state["expenses"]] == ["Keep me"]
    assert [g["name"] for g in state["goals"]] == ["Keep this goal"]
