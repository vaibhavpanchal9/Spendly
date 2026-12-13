"""RupeeFlow money math that runs on the server.

The page itself computes the dashboard totals as you type (static/js/app.js,
same as the original single-file app). The server owns what must be exact:
the starter plan for new accounts, the promotion & salary scaler and the
wealth projection. Every amount is whole rupees.
"""

from __future__ import annotations

import math

# --------------------------------------------------------------------------- #
# Numbers & formatting                                                        #
# --------------------------------------------------------------------------- #


def round_half_up(value: float, step: int = 1) -> int:
    """Round like JavaScript's Math.round (halves go up), to a multiple of `step`."""
    return int(math.floor(value / step + 0.5)) * step


def format_inr(value) -> str:
    """Rupees with Indian digit grouping, rounded to whole rupees: 1234567 -> '₹12,34,567'."""
    try:
        amount = round_half_up(float(value))
    except (TypeError, ValueError, OverflowError):
        amount = 0
    digits = str(abs(amount))
    if len(digits) > 3:
        head, groups = digits[:-3], [digits[-3:]]
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        digits = ",".join(groups)
    return ("-" if amount < 0 else "") + "₹" + digits


# --------------------------------------------------------------------------- #
# Expense categories                                                          #
# --------------------------------------------------------------------------- #

EXPENSE_CATEGORIES = ("Food", "Transport", "Bills", "Health", "Gym", "Outings", "Shopping", "Misc")

# Names used by older RupeeFlow backups ("Transit") and common synonyms.
_CATEGORY_ALIASES = {
    "transit": "Transport",
    "commute": "Transport",
    "fitness": "Gym",
    "medical": "Health",
    "utilities": "Bills",
    "entertainment": "Outings",
    "other": "Misc",
    "others": "Misc",
    "miscellaneous": "Misc",
}


def normalize_category(value) -> str:
    """Map an imported category onto EXPENSE_CATEGORIES ('Transit' -> 'Transport', unknown -> 'Misc')."""
    text = str(value or "").strip().lower()
    for category in EXPENSE_CATEGORIES:
        if text == category.lower():
            return category
    return _CATEGORY_ALIASES.get(text, "Misc")


# --------------------------------------------------------------------------- #
# The nine-bucket plan                                                        #
# --------------------------------------------------------------------------- #

# RupeeFlow's starter plan for ₹25,000 a month (₹15,000 salary + ₹10,000 parental support).
#   weight: the bucket's share of its group when the salary scaler hands out a raise
#           (groups: Investment | Goals + Safety | Expenses)
#   asset:  the wealth-projection series the bucket feeds (None = not projected)
BUCKET_TEMPLATE = (
    {"key": "midcap", "name": "Mid Cap SIP", "category": "Investment",
     "amount": 1500, "color": "#10b981", "weight": 0.25, "asset": "equity"},
    {"key": "flexicap", "name": "Flexi Cap SIP", "category": "Investment",
     "amount": 1000, "color": "#14b8a6", "weight": 0.20, "asset": "equity"},
    {"key": "emergency", "name": "Emergency Fund SIP", "category": "Safety",
     "amount": 500, "color": "#38bdf8", "weight": 0.30, "asset": "emergency"},
    {"key": "stocks", "name": "Direct Indian Stocks (Reliance, Blue-chips)", "category": "Investment",
     "amount": 2000, "color": "#6366f1", "weight": 0.35, "asset": "equity"},
    {"key": "gold", "name": "Gold & Silver (ETFs/Digital)", "category": "Investment",
     "amount": 1500, "color": "#eab308", "weight": 0.20, "asset": "gold"},
    {"key": "emi", "name": "EMI / Buffer Cap", "category": "Debt/Buffer",
     "amount": 2000, "color": "#f43f5e", "weight": 0.0, "asset": None},
    {"key": "travel", "name": "Travel Sinking Fund", "category": "Goals",
     "amount": 2500, "color": "#a855f7", "weight": 0.35, "asset": None},
    {"key": "shortterm", "name": "Short-Term Goals (Projector)", "category": "Goals",
     "amount": 2500, "color": "#ec4899", "weight": 0.35, "asset": None},
    {"key": "daily", "name": "Daily Spends & Living Expenses", "category": "Expenses",
     "amount": 11500, "color": "#f59e0b", "weight": 1.0, "asset": None},
)
BUCKET_KEYS = tuple(spec["key"] for spec in BUCKET_TEMPLATE)
TEMPLATE_SALARY = 15000
TEMPLATE_OTHER_INCOME = 10000

EMI_SALARY_SHARE = 0.10  # safe EMI cap: 10% of earned salary


def template_buckets(amounts: dict | None = None) -> list[dict]:
    """The nine buckets in display order.

    With `amounts`, each bucket's amount comes from there (missing keys -> 0);
    without it, the template's starter amounts are kept.
    """
    buckets = []
    for spec in BUCKET_TEMPLATE:
        bucket = dict(spec)
        if amounts is not None:
            bucket["amount"] = int(amounts.get(spec["key"], 0))
        buckets.append(bucket)
    return buckets


# --------------------------------------------------------------------------- #
# Wealth projection                                                           #
# --------------------------------------------------------------------------- #

ASSET_CLASSES = (
    {"key": "equity", "label": "Equity (12% CAGR)", "rate": 0.12, "color": "#10b981"},
    {"key": "gold", "label": "Gold/Silver (9%)", "rate": 0.09, "color": "#ca8a04"},
    {"key": "emergency", "label": "Emergency (6%)", "rate": 0.06, "color": "#0ea5e9"},
)
PROJECTION_YEARS = (1, 3, 5)


def sip_future_value(monthly: float, annual_rate: float, years: int) -> float:
    """Future value of a monthly SIP paid at the start of each month.

    P × [((1 + r)^n − 1) / r] × (1 + r), with r = annual_rate / 12 and n = years × 12.
    """
    if monthly <= 0:
        return 0.0
    months = years * 12
    if annual_rate == 0:
        return float(monthly * months)
    rate = annual_rate / 12
    return monthly * (((1 + rate) ** months - 1) / rate) * (1 + rate)


def wealth_projection(buckets: list[dict]) -> dict:
    """1, 3 and 5-year corpus for the plan's equity, gold and emergency-fund buckets."""
    monthly = {asset["key"]: 0 for asset in ASSET_CLASSES}
    for bucket in buckets:
        if bucket.get("asset") in monthly:
            monthly[bucket["asset"]] += int(bucket["amount"])

    series = []
    for asset in ASSET_CLASSES:
        values = [round_half_up(sip_future_value(monthly[asset["key"]], asset["rate"], years))
                  for years in PROJECTION_YEARS]
        series.append({**asset, "monthly": monthly[asset["key"]], "values": values})

    totals = [sum(item["values"][i] for item in series) for i in range(len(PROJECTION_YEARS))]
    labels = [f"{years} Year" if years == 1 else f"{years} Years" for years in PROJECTION_YEARS]
    return {"years": list(PROJECTION_YEARS), "labels": labels, "series": series, "totals": totals}


# --------------------------------------------------------------------------- #
# Promotion & salary scaler                                                   #
# --------------------------------------------------------------------------- #

# How a raise is shared out: (share of the raise, bucket categories that get it).
RAISE_SPLIT = (
    (0.50, ("Investment",)),
    (0.25, ("Goals", "Safety")),
    (0.25, ("Expenses",)),
)


def scale_plan(buckets: list[dict], new_salary: int, other_income: int = 0) -> dict[str, int]:
    """Scale a plan to a new monthly income with RupeeFlow's 50/25/25 increment rule.

    Income above the current plan's total goes 50% to Investment buckets, 25% to
    Goals and Safety buckets and 25% to Expenses buckets, split by each bucket's
    template weight. EMI/Buffer is reset to 10% of earned salary (rounded to
    ₹100), and that change comes out of (or goes back to) Expenses. If the new
    income is below the current total, every bucket shrinks in proportion
    (rounded to ₹50). The result always adds up to new_salary + other_income,
    with no bucket below zero.
    """
    new_total = max(0, int(new_salary) + int(other_income))
    current = {b["key"]: int(b["amount"]) for b in buckets}
    allocated = sum(current.values())
    living = [b for b in buckets if b["category"] == "Expenses"]
    emi = [b for b in buckets if b["category"] == "Debt/Buffer"]

    if new_total >= allocated:
        scaled = {key: float(amount) for key, amount in current.items()}
        increment = new_total - allocated
        for share, categories in RAISE_SPLIT:
            _spread(scaled, [b for b in buckets if b["category"] in categories], increment * share)
        if emi:
            target = round_half_up(max(0, new_salary) * EMI_SALARY_SHARE, 100)
            change = target - sum(current[b["key"]] for b in emi)
            _spread(scaled, emi, change)
            _spread(scaled, living, -change)
        result = {key: round_half_up(value) for key, value in scaled.items()}
    else:
        ratio = new_total / allocated
        result = {key: round_half_up(amount * ratio, 50) for key, amount in current.items()}

    _settle(result, new_total, living, emi)
    return result


def starter_plan(salary: int, other_income: int = 0) -> dict[str, int]:
    """The template plan scaled to someone's income (new accounts and plan resets)."""
    return scale_plan(template_buckets(), salary, other_income)


def _shares(members: list[dict]) -> list[float]:
    """Each member's fraction of its group: template weights, else current amounts, else equal."""
    if not members:
        return []
    weights = [float(m.get("weight") or 0) for m in members]
    if sum(weights) <= 0:
        weights = [float(m["amount"]) for m in members]
    if sum(weights) <= 0:
        weights = [1.0] * len(members)
    total = sum(weights)
    return [weight / total for weight in weights]


def _spread(values: dict, members: list[dict], amount: float) -> None:
    for member, share in zip(members, _shares(members)):
        values[member["key"]] += amount * share


def _settle(values: dict, total: int, living: list[dict], emi: list[dict]) -> None:
    """Make `values` add up to exactly `total` with no bucket below zero.

    Rounding differences land on the largest Expenses bucket. If that pushes a
    bucket below zero, the shortfall comes from EMI first, then the largest buckets.
    """
    if not values:
        return
    pool = [b["key"] for b in living] or list(values)
    anchor = max(pool, key=lambda key: values[key])
    values[anchor] += total - sum(values.values())

    emi_keys = [b["key"] for b in emi]
    for key in list(values):
        if values[key] >= 0:
            continue
        deficit, values[key] = -values[key], 0
        donors = emi_keys + sorted((k for k in values if k not in emi_keys), key=lambda k: -values[k])
        for donor in donors:
            take = min(deficit, values[donor])
            values[donor] -= take
            deficit -= take
            if deficit == 0:
                break
