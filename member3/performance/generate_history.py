"""Generate 50,000 reproducible synthetic historical expense records for performance testing.

Populates ``historical_claims`` and ``historical_bills`` (logically separate from
active ``claims`` and ``bills``) using a fixed random seed and bulk insertion.
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from datetime import date, time as dt_time, timedelta
from decimal import Decimal
from pathlib import Path

from psycopg2.extras import execute_values
from sqlalchemy import text

# Ensure member3/ is importable regardless of current working directory
MEMBER3_DIR = Path(__file__).resolve().parent.parent
if str(MEMBER3_DIR) not in sys.path:
    sys.path.insert(0, str(MEMBER3_DIR))

from database.db_connection import create_db_engine, init_database

RANDOM_SEED = 42
TOTAL_RECORDS = 50_000
BATCH_SIZE = 5_000

CATEGORIES = ("meal", "cab", "hotel", "train", "public_transport")
CATEGORY_WEIGHTS = (0.35, 0.25, 0.20, 0.12, 0.08)

VENDORS_BY_CATEGORY = {
    "meal": [
        "Green Leaf Bistro",
        "South Spice Kitchen",
        "Metro Cafe Express",
        "Urban Tiffin House",
        "Saffron Bowl",
    ],
    "cab": [
        "CityRide Cabs",
        "Airport Shuttle Co",
        "QuickCab Mobility",
        "MetroLink Taxi",
    ],
    "hotel": [
        "Hotel Sunrise",
        "Harbor View Inn",
        "TechPark Residency",
        "Central Stay Suites",
    ],
    "train": [
        "National Rail Booking",
        "Express Intercity Rail",
    ],
    "public_transport": [
        "City Metro Transit",
        "State Express Bus",
    ],
}

PURPOSES = [
    "Client requirements workshop",
    "Quarterly regional review",
    "Production deployment support",
    "Vendor onboarding audit",
    "Customer training session",
]


def generate_synthetic_batches(
    total_records: int = TOTAL_RECORDS,
    seed: int = RANDOM_SEED,
) -> tuple[list[tuple], list[tuple]]:
    """Generate deterministic synthetic claim and bill tuples using a fixed RNG seed."""
    rng = random.Random(seed)
    base_date = date(2025, 1, 1)

    claim_rows: list[tuple] = []
    bill_rows: list[tuple] = []

    for idx in range(1, total_records + 1):
        claim_id = f"HIST_C{idx:06d}"
        employee_id = f"HIST_E{rng.randint(1, 500):04d}"
        category = rng.choices(CATEGORIES, weights=CATEGORY_WEIGHTS, k=1)[0]

        travel_start = base_date + timedelta(days=rng.randint(0, 700))
        trip_len = rng.randint(0, 5)
        travel_end = travel_start + timedelta(days=trip_len)
        expense_date = travel_start + timedelta(days=rng.randint(0, trip_len))
        submission_date = travel_end + timedelta(days=rng.randint(0, 7))

        if category == "meal":
            amount = Decimal(str(round(rng.uniform(120, 1200), 2)))
            hotel_nights = None
            cab_time = None
            is_airport = None
            contains_alcohol = rng.random() < 0.03
        elif category == "cab":
            amount = Decimal(str(round(rng.uniform(180, 1800), 2)))
            hotel_nights = None
            is_airport = rng.random() < 0.35
            hour = rng.choice([8, 10, 14, 18, 21, 22, 23])
            cab_time = dt_time(hour, rng.randint(0, 59), 0)
            contains_alcohol = False
        elif category == "hotel":
            hotel_nights = rng.randint(1, 4)
            per_night = rng.uniform(1800, 5500)
            amount = Decimal(str(round(per_night * hotel_nights, 2)))
            cab_time = None
            is_airport = None
            contains_alcohol = False
        else:
            amount = Decimal(str(round(rng.uniform(60, 2500), 2)))
            hotel_nights = None
            cab_time = None
            is_airport = None
            contains_alcohol = False

        needs_approval = (category == "meal" and amount > 800) or (
            category == "hotel" and hotel_nights is not None and (amount / hotel_nights) > 4000
        )
        approval_ev = f"MGR-APPR-{rng.randint(1000, 9999)}" if needs_approval and rng.random() < 0.8 else None

        vendor = rng.choice(VENDORS_BY_CATEGORY[category])
        bill_number = f"HB-{idx:06d}"
        gst_number = (
            f"29SYNTH{rng.randint(1000, 9999)}A1Z{rng.randint(1, 9)}"
            if rng.random() < 0.65
            else None
        )

        claim_rows.append(
            (
                claim_id,
                employee_id,
                rng.choice(PURPOSES),
                travel_start,
                travel_end,
                submission_date,
                approval_ev,
                category,
            )
        )
        bill_rows.append(
            (
                claim_id,
                vendor,
                bill_number,
                expense_date,
                amount,
                category,
                gst_number,
                True,
                cab_time,
                is_airport,
                contains_alcohol,
                hotel_nights,
            )
        )

    return claim_rows, bill_rows


def populate_historical_data(
    total_records: int = TOTAL_RECORDS,
    seed: int = RANDOM_SEED,
    reset: bool = True,
) -> tuple[int, int, float]:
    """Bulk-insert synthetic historical claims and bills into PostgreSQL."""
    engine = create_db_engine()
    init_database(engine)

    start_time = time.perf_counter()
    claim_rows, bill_rows = generate_synthetic_batches(total_records=total_records, seed=seed)

    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cursor:
            if reset:
                cursor.execute("TRUNCATE TABLE historical_bills, historical_claims RESTART IDENTITY;")

            claim_insert_sql = """
                INSERT INTO historical_claims (
                    claim_id,
                    employee_id,
                    business_purpose,
                    travel_start_date,
                    travel_end_date,
                    submission_date,
                    manager_approval_evidence,
                    expense_category
                ) VALUES %s
            """
            for offset in range(0, len(claim_rows), BATCH_SIZE):
                execute_values(
                    cursor,
                    claim_insert_sql,
                    claim_rows[offset : offset + BATCH_SIZE],
                    page_size=BATCH_SIZE,
                )

            bill_insert_sql = """
                INSERT INTO historical_bills (
                    claim_id,
                    vendor,
                    bill_number,
                    expense_date,
                    amount,
                    category,
                    gst_number,
                    receipt_available,
                    cab_trip_time,
                    is_airport_trip,
                    contains_alcohol,
                    hotel_nights
                ) VALUES %s
            """
            for offset in range(0, len(bill_rows), BATCH_SIZE):
                execute_values(
                    cursor,
                    bill_insert_sql,
                    bill_rows[offset : offset + BATCH_SIZE],
                    page_size=BATCH_SIZE,
                )

        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()

    with engine.connect() as conn:
        claims_count = conn.execute(text("SELECT COUNT(*) FROM historical_claims")).scalar_one()
        bills_count = conn.execute(text("SELECT COUNT(*) FROM historical_bills")).scalar_one()

    elapsed = time.perf_counter() - start_time
    return int(claims_count), int(bills_count), elapsed


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate 50,000 synthetic historical expense claims in PostgreSQL."
    )
    parser.add_argument("--count", type=int, default=TOTAL_RECORDS, help="Number of records (default: 50000)")
    parser.add_argument("--seed", type=int, default=RANDOM_SEED, help="Random seed (default: 42)")
    parser.add_argument(
        "--no-reset",
        action="store_true",
        help="Do not truncate historical tables before inserting",
    )
    args = parser.parse_args()

    claims_count, bills_count, elapsed = populate_historical_data(
        total_records=args.count,
        seed=args.seed,
        reset=not args.no_reset,
    )
    print(
        f"Populated historical_claims={claims_count}, historical_bills={bills_count} "
        f"(seed={args.seed}) in {elapsed:.2f}s"
    )


if __name__ == "__main__":
    main()
