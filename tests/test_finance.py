import pytest

import finance


@pytest.mark.parametrize("value, expected", [
    (0, "₹0"),
    (999, "₹999"),
    (1000, "₹1,000"),
    (25000, "₹25,000"),
    (100000, "₹1,00,000"),
    (1234567, "₹12,34,567"),
    (12345678, "₹1,23,45,678"),
    (-1500, "-₹1,500"),
    (1499.5, "₹1,500"),
    ("not a number", "₹0"),
])
def test_format_inr_uses_indian_digit_grouping(value, expected):
    assert finance.format_inr(value) == expected


def test_template_is_the_original_25k_plan():
    buckets = finance.template_buckets()
    assert [b["key"] for b in buckets] == [
        "midcap", "flexicap", "emergency", "stocks", "gold", "emi", "travel", "shortterm", "daily",
    ]
    total = sum(b["amount"] for b in buckets)
    assert total == finance.TEMPLATE_SALARY + finance.TEMPLATE_OTHER_INCOME == 25000


def test_sip_future_value():
    assert finance.sip_future_value(1000, 0.12, 1) == pytest.approx(12809.33, abs=0.01)
    assert finance.sip_future_value(0, 0.12, 5) == 0
    assert finance.sip_future_value(500, 0, 1) == 6000


def test_scale_plan_matches_the_original_rupeeflow_scaler():
    # What the single-file app showed for its default plan at ₹30,000 salary + ₹10,000 support.
    scaled = finance.scale_plan(finance.template_buckets(), 30000, 10000)
    assert scaled == {
        "midcap": 3375, "flexicap": 2500, "emergency": 1625, "stocks": 4625, "gold": 3000,
        "emi": 3000, "travel": 3813, "shortterm": 3813, "daily": 14249,
    }


def test_scale_plan_shrinks_in_proportion_below_the_current_total():
    scaled = finance.scale_plan(finance.template_buckets(), 15000, 0)
    assert scaled == {
        "midcap": 900, "flexicap": 600, "emergency": 300, "stocks": 1200, "gold": 900,
        "emi": 1200, "travel": 1500, "shortterm": 1500, "daily": 6900,
    }


@pytest.mark.parametrize("salary", [0, 5000, 15000, 25000, 31337, 60000, 150000, 200000])
@pytest.mark.parametrize("other", [0, 10000])
def test_scale_plan_always_adds_up_with_no_negative_bucket(salary, other):
    scaled = finance.scale_plan(finance.template_buckets(), salary, other)
    assert sum(scaled.values()) == salary + other
    assert min(scaled.values()) >= 0


def test_scale_plan_starts_from_the_users_own_buckets():
    amounts = {spec["key"]: spec["amount"] for spec in finance.BUCKET_TEMPLATE}
    amounts["midcap"], amounts["daily"] = 5000, 8000  # customised, still ₹25,000 in total
    scaled = finance.scale_plan(finance.template_buckets(amounts), 30000, 10000)
    assert scaled["midcap"] == 5000 + 1875
    assert sum(scaled.values()) == 40000


def test_scale_plan_never_lets_the_emi_cap_push_spending_negative():
    amounts = {key: 0 for key in finance.BUCKET_KEYS}
    amounts["midcap"] = 25000  # everything invested, nothing left for daily spends
    scaled = finance.scale_plan(finance.template_buckets(amounts), 16000, 10000)
    assert sum(scaled.values()) == 26000
    assert min(scaled.values()) >= 0


def test_starter_plan_follows_the_10_percent_emi_rule():
    plan = finance.starter_plan(15000, 10000)
    assert plan["emi"] == 1500 and plan["daily"] == 12000
    assert sum(plan.values()) == 25000


def test_wealth_projection_groups_equity_gold_and_emergency():
    projection = finance.wealth_projection(finance.template_buckets())
    assert {s["key"]: s["monthly"] for s in projection["series"]} == {"equity": 4500, "gold": 1500, "emergency": 500}
    assert projection["labels"] == ["1 Year", "3 Years", "5 Years"]
    assert projection["totals"][0] == sum(s["values"][0] for s in projection["series"])
    assert projection["totals"] == sorted(projection["totals"])


def test_normalize_category_maps_old_names():
    assert finance.normalize_category("Transit") == "Transport"
    assert finance.normalize_category("food") == "Food"
    assert finance.normalize_category("Crypto") == "Misc"
