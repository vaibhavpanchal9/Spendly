import finance


def plan(**overrides):
    data = {
        "income": {"salary": 20000, "support": 10000},
        "emiActive": True,
        "buckets": [{"id": key, "amount": 1000} for key in finance.BUCKET_KEYS],
    }
    data.update(overrides)
    return data


def test_new_accounts_start_balanced(state, user):
    current = state()
    assert current["income"] == {"salary": 15000, "support": 10000}
    assert current["emiActive"] is False
    assert [b["id"] for b in current["buckets"]] == list(finance.BUCKET_KEYS)
    assert sum(b["amount"] for b in current["buckets"]) == 25000
    assert current["expenses"] == [] and current["goals"] == []


def test_saving_the_plan(api, state, user):
    response = api("PUT", "/api/plan", plan())
    assert response.status_code == 200 and response.get_json()["ok"] is True
    current = state()
    assert current["income"] == {"salary": 20000, "support": 10000}
    assert current["emiActive"] is True
    assert all(b["amount"] == 1000 for b in current["buckets"])


def test_unknown_buckets_are_ignored(api, state, user):
    data = plan(buckets=[{"id": "midcap", "amount": 4000}, {"id": "mystery", "amount": 99}])
    assert api("PUT", "/api/plan", data).status_code == 200
    amounts = {b["id"]: b["amount"] for b in state()["buckets"]}
    assert amounts["midcap"] == 4000 and "mystery" not in amounts


def test_bad_numbers_are_not_saved(api, state, user):
    response = api("PUT", "/api/plan", plan(income={"salary": "lots", "support": 0}))
    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert state()["income"]["salary"] == 15000

    negative = api("PUT", "/api/plan", plan(buckets=[{"id": "midcap", "amount": -1}]))
    assert negative.status_code == 400


def test_scaler_preview_adds_up_to_the_new_income(api, user):
    preview = api("GET", "/api/scaler?salary=30000&include_support=1").get_json()
    assert preview["newTotal"] == 40000
    assert sum(row["scaled"] for row in preview["rows"]) == 40000
    assert len(preview["projection"]["totals"]) == 3

    without_support = api("GET", "/api/scaler?salary=30000&include_support=0").get_json()
    assert without_support["newTotal"] == 30000


def test_applying_the_scaled_plan(api, user):
    response = api("POST", "/api/scaler/apply", {"salary": 30000, "includeSupport": True})
    assert response.status_code == 200
    new_state = response.get_json()["state"]
    assert new_state["income"] == {"salary": 30000, "support": 10000}
    assert sum(b["amount"] for b in new_state["buckets"]) == 40000


def test_applying_without_parental_support_drops_it(api, user):
    new_state = api("POST", "/api/scaler/apply", {"salary": 40000, "includeSupport": False}).get_json()["state"]
    assert new_state["income"]["support"] == 0
    assert sum(b["amount"] for b in new_state["buckets"]) == 40000
