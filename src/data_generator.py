"""Generate 120 deterministic synthetic expense claims for the hackathon prototype."""
from pathlib import Path
import random
import pandas as pd

SEED = 42
OUT = Path(__file__).resolve().parents[1] / "data" / "raw" / "all_claims_with_labels.csv"

VENDORS = {
    "MEAL": ["Cafe Aroma", "Spice Route", "Food Plaza", "Metro Diner"],
    "CAB": ["City Cabs", "QuickRide", "Metro Taxi"],
    "HOTEL": ["Grand Residency", "City Inn", "Business Suites"],
    "TRAIN": ["IRCTC", "South Rail Travels"],
    "OTHER": ["Office Supplies Hub", "Print Point"]
}

def make_claim(i, category, amount, **overrides):
    rng = random.Random(SEED + i)
    travel_start = "2026-12-01"
    travel_end = "2026-12-05"
    row = {
        "claim_id": f"CLM{i:04d}",
        "employee_id": f"EMP{rng.randint(100, 129)}",
        "employee_grade": rng.choice(["G1", "G2", "G3", "G4"]),
        "trip_purpose": rng.choice(["Client meeting", "Project review", "Training", "Site visit"]),
        "travel_start_date": travel_start,
        "travel_end_date": travel_end,
        "expense_date": rng.choice(["2026-12-02", "2026-12-03", "2026-12-04"]),
        "category": category,
        "vendor": rng.choice(VENDORS[category]),
        "bill_number": f"BILL-{i:04d}",
        "amount": float(amount),
        "currency": "INR",
        "receipt_present": True,
        "receipt_readable": True,
        "gst_number": "33ABCDE1234F1Z5" if i % 3 else "",
        "is_alcohol": False,
        "is_airport_trip": False,
        "trip_time": "18:30",
        "business_purpose": True,
        "manager_approval": False,
        "approval_reference": "",
        "is_personal": False,
        "is_duplicate": False,
        "notes": ""
    }
    row.update(overrides)
    return row

def generate_claims():
    rows = []
    # 120 varied scenarios. The first 80 are development; last 40 are sealed test.
    for i in range(1, 121):
        category = ["MEAL", "CAB", "HOTEL", "TRAIN", "OTHER"][(i - 1) % 5]
        if category == "MEAL":
            amount = [450, 650, 800, 950, 1200][(i // 5) % 5]
        elif category == "CAB":
            amount = [250, 450, 700][(i // 5) % 3]
        elif category == "HOTEL":
            amount = [2800, 3500, 4000, 4500, 5500][(i // 5) % 5]
        elif category == "TRAIN":
            amount = [600, 1200, 1800][(i // 5) % 3]
        else:
            amount = [300, 500, 900][(i // 5) % 3]

        overrides = {}
        # Deterministic edge cases distributed through both splits.
        if i % 17 == 0:
            overrides.update(receipt_present=False, notes="Receipt missing")
        elif i % 19 == 0:
            overrides.update(receipt_readable=False, notes="Receipt image is unclear")
        elif i % 13 == 0:
            overrides.update(is_personal=True, business_purpose=False, notes="Personal expense")
        elif i % 11 == 0:
            overrides.update(business_purpose=False, notes="No official business purpose")
        elif i % 23 == 0 and category == "MEAL":
            overrides.update(is_alcohol=True, notes="Contains alcohol")
        elif i % 7 == 0 and category == "CAB":
            overrides.update(trip_time="22:15", notes="Late-night official cab")
        elif i % 9 == 0 and category == "CAB":
            overrides.update(is_airport_trip=True, notes="Airport transfer")
        elif i % 10 == 0 and category in ("MEAL", "HOTEL"):
            overrides.update(manager_approval=True, approval_reference=f"APR-{i:04d}", notes="Manager approval attached")
        elif i % 29 == 0:
            overrides.update(expense_date="2026-11-28", notes="Expense outside declared travel dates")
        rows.append(make_claim(i, category, amount, **overrides))

    # Create two confirmed duplicate pairs wholly within their respective splits.
    # Duplicate claims use identical vendor, bill number, date and amount.
    for a, b in [(31, 32), (91, 92)]:
        source = rows[a-1].copy()
        source["claim_id"] = f"CLM{b:04d}"
        source["employee_id"] = f"EMP{100 + (b % 30)}"
        source["is_duplicate"] = True
        source["notes"] = "Confirmed duplicate bill of " + source["claim_id"]
        rows[b-1] = source

    df = pd.DataFrame(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"Generated {len(df)} claims: {OUT}")
    return df

if __name__ == "__main__":
    generate_claims()
