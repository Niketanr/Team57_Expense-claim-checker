"""Comprehensive pytest suite covering all 20 required policy & transaction scenarios."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

MEMBER3_DIR = Path(__file__).resolve().parent.parent
if str(MEMBER3_DIR) not in sys.path:
    sys.path.insert(0, str(MEMBER3_DIR))

from database.db_connection import create_db_engine, get_database_url, init_database
from engine.decision_engine import DecisionEngine


def _ensure_test_database() -> Engine:
    """Create and initialize an isolated PostgreSQL test database."""
    try:
        test_url_str = get_database_url(use_test_db=True)
    except RuntimeError:
        test_url_str = os.getenv(
            "TEST_DATABASE_URL",
            "postgresql+psycopg2://expense_user:expense_pass@localhost:5432/expense_checker_test",
        )

    test_url = make_url(test_url_str)
    test_db_name = test_url.database
    admin_url = test_url.set(database="postgres")

    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :db_name"),
                {"db_name": test_db_name},
            ).scalar_one_or_none()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{test_db_name}"'))
    finally:
        admin_engine.dispose()

    engine = create_db_engine(test_url_str)
    init_database(engine)
    return engine


@pytest.fixture(scope="module")
def db_engine() -> Engine:
    engine = _ensure_test_database()
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_state(db_engine: Engine) -> None:
    """Truncate transactional tables and reset seed rules before every test."""
    with db_engine.begin() as conn:
        conn.execute(
            text("TRUNCATE TABLE audit_logs, decisions, bills, claims RESTART IDENTITY CASCADE;")
        )
    init_database(db_engine)


@pytest.fixture
def engine_instance(db_engine: Engine) -> DecisionEngine:
    return DecisionEngine(engine=db_engine)


def _base_claim(
    claim_id: str,
    employee_id: str = "E01",
    travel_start: str = "2026-01-08",
    travel_end: str = "2026-01-12",
    business_purpose: str = "Client deployment visit",
    is_official_business: bool = True,
    manager_approval_evidence: str | None = None,
    weekend_manager_note: str | None = None,
    requires_prior_approval: bool = False,
) -> dict:
    return {
        "claim_id": claim_id,
        "employee_id": employee_id,
        "business_purpose": business_purpose,
        "is_official_business": is_official_business,
        "travel_start_date": travel_start,
        "travel_end_date": travel_end,
        "submission_date": "2026-01-13",
        "manager_approval_evidence": manager_approval_evidence,
        "weekend_manager_note": weekend_manager_note,
        "requires_prior_approval": requires_prior_approval,
    }


def _base_bill(
    vendor: str = "Green Leaf Bistro",
    bill_number: str | None = "B100",
    expense_date: str = "2026-01-10",
    amount: float | int = 500,
    category: str = "meal",
    gst_number: str | None = "29ABCDE1234F1Z5",
    receipt_available: bool = True,
    receipt_clarity: str = "clear",
    cab_trip_time: str | None = None,
    is_airport_trip: bool | None = None,
    contains_alcohol: bool = False,
    hotel_nights: int | None = None,
) -> dict:
    return {
        "vendor": vendor,
        "bill_number": bill_number,
        "date": expense_date,
        "amount": amount,
        "category": category,
        "gst_number": gst_number,
        "receipt_available": receipt_available,
        "receipt_clarity": receipt_clarity,
        "cab_trip_time": cab_trip_time,
        "is_airport_trip": is_airport_trip,
        "contains_alcohol": contains_alcohol,
        "hotel_nights": hotel_nights,
    }


# 1. Valid meal expense below INR 800
def test_01_valid_meal_below_800(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C001"),
        _base_bill(amount=650, category="meal"),
    )
    assert res["claim_id"] == "C001"
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R001"


# 2. Meal expense exceeding INR 800 without approval
def test_02_meal_exceeding_800_without_approval(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C002", manager_approval_evidence=None),
        _base_bill(bill_number="B102", amount=950, category="meal"),
    )
    assert res["decision"] == "NEEDS_MORE_INFO"
    assert res["rule_number"] == "R001"
    triggered = {r["rule_number"] for r in res["violated_rules"]}
    assert {"R001", "R010"}.issubset(triggered)


# 3. Meal expense exceeding INR 800 with approval
def test_03_meal_exceeding_800_with_approval(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C003", manager_approval_evidence="APPR-MGR-7781"),
        _base_bill(bill_number="B103", amount=950, category="meal"),
    )
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R001"


# 4. Alcohol expense
def test_04_alcohol_expense_rejected(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C004", manager_approval_evidence="APPR-MGR-9999"),
        _base_bill(bill_number="B104", amount=400, category="meal", contains_alcohol=True),
    )
    assert res["decision"] == "REJECT"
    assert res["rule_number"] == "R001"


# 5. Cab after 9 PM
def test_05_cab_after_9pm_approved(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C005"),
        _base_bill(
            vendor="CityRide Cabs",
            bill_number="CAB-5",
            amount=420,
            category="cab",
            cab_trip_time="21:30",
            is_airport_trip=False,
        ),
    )
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R002"


# 6. Cab before 9 PM without airport travel
def test_06_cab_before_9pm_without_airport_rejected(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C006"),
        _base_bill(
            vendor="CityRide Cabs",
            bill_number="CAB-6",
            amount=350,
            category="cab",
            cab_trip_time="14:15",
            is_airport_trip=False,
        ),
    )
    assert res["decision"] == "REJECT"
    assert res["rule_number"] == "R002"


# 7. Airport cab trip
def test_07_airport_cab_trip_approved(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C007"),
        _base_bill(
            vendor="Airport Shuttle Co",
            bill_number="CAB-7",
            amount=980,
            category="cab",
            cab_trip_time="11:00",
            is_airport_trip=True,
        ),
    )
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R002"


# 8. Hotel within INR 4,000 per night (multi-night duration calculation)
def test_08_hotel_within_4000_per_night_approved(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C008"),
        _base_bill(
            vendor="Hotel Sunrise",
            bill_number="HTL-8",
            amount=7500,
            category="hotel",
            hotel_nights=2,
        ),
    )
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R003"


# 9. Hotel exceeding INR 4,000 without approval
def test_09_hotel_exceeding_4000_without_approval(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C009", manager_approval_evidence=None),
        _base_bill(
            vendor="Hotel Sunrise",
            bill_number="HTL-9",
            amount=9600,
            category="hotel",
            hotel_nights=2,
        ),
    )
    assert res["decision"] == "NEEDS_MORE_INFO"
    assert res["rule_number"] == "R003"


# 10. Hotel exceeding INR 4,000 with approval
def test_10_hotel_exceeding_4000_with_approval(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C010", manager_approval_evidence="APPR-HTL-441"),
        _base_bill(
            vendor="Hotel Sunrise",
            bill_number="HTL-10",
            amount=5200,
            category="hotel",
            hotel_nights=1,
        ),
    )
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R003"


# 11. Valid train ticket
def test_11_valid_train_ticket_approved(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C011"),
        _base_bill(
            vendor="National Rail Booking",
            bill_number="TRN-11",
            amount=1450,
            category="train",
        ),
    )
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R004"


# 12. Duplicate bill
def test_12_duplicate_bill_rejected(engine_instance: DecisionEngine) -> None:
    first = engine_instance.evaluate_claim(
        _base_claim("C012A", employee_id="E01"),
        _base_bill(
            vendor="Hotel Sunrise",
            bill_number="B123",
            expense_date="2026-01-10",
            amount=3500,
            category="hotel",
        ),
    )
    assert first["decision"] == "APPROVE"

    second = engine_instance.evaluate_claim(
        _base_claim("C012B", employee_id="E02"),
        _base_bill(
            vendor="hotel sunrise",
            bill_number=" b123 ",
            expense_date="2026-01-10",
            amount=3500,
            category="hotel",
        ),
    )
    assert second["decision"] == "REJECT"
    assert second["rule_number"] == "R005"

    # Unrelated bills missing bill_number must NOT be rejected as duplicates
    no_num_1 = engine_instance.evaluate_claim(
        _base_claim("C012C", employee_id="E01"),
        _base_bill(vendor="Local Tea Stall", bill_number=None, amount=120, category="meal"),
    )
    no_num_2 = engine_instance.evaluate_claim(
        _base_claim("C012D", employee_id="E02"),
        _base_bill(vendor="Local Tea Stall", bill_number=None, amount=120, category="meal"),
    )
    assert no_num_1["decision"] == "APPROVE"
    assert no_num_2["decision"] == "APPROVE"


# 13. Missing receipt (and unclear receipt)
def test_13_missing_or_unclear_receipt_needs_more_info(engine_instance: DecisionEngine) -> None:
    missing = engine_instance.evaluate_claim(
        _base_claim("C013A"),
        _base_bill(bill_number="B13A", receipt_available=False),
    )
    assert missing["decision"] == "NEEDS_MORE_INFO"
    assert missing["rule_number"] == "R006"

    unclear = engine_instance.evaluate_claim(
        _base_claim("C013B"),
        _base_bill(bill_number="B13B", receipt_available=True, receipt_clarity="blurry"),
    )
    assert unclear["decision"] == "NEEDS_MORE_INFO"
    assert unclear["rule_number"] == "R006"


# 14. Missing GST number
def test_14_missing_gst_number_still_approved(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C014"),
        _base_bill(
            vendor="Hotel Sunrise",
            bill_number="B140",
            expense_date="2026-01-10",
            amount=3500,
            category="hotel",
            gst_number=None,
        ),
    )
    assert res["decision"] == "APPROVE"
    assert res["rule_number"] == "R003"


# 15. Non-business expense
def test_15_non_business_expense_rejected(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim(
            "C015",
            business_purpose="Personal family dinner",
            is_official_business=False,
        ),
        _base_bill(bill_number="B150", amount=450, category="meal"),
    )
    assert res["decision"] == "REJECT"
    assert res["rule_number"] == "R008"


# 16. Expense outside declared travel dates
def test_16_expense_outside_travel_dates_rejected(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C016", travel_start="2026-01-10", travel_end="2026-01-12"),
        _base_bill(bill_number="B160", expense_date="2026-01-15", amount=300, category="meal"),
    )
    assert res["decision"] == "REJECT"
    assert res["rule_number"] == "R009"


# 17. Missing manager approval
def test_17_missing_manager_approval_needs_more_info(engine_instance: DecisionEngine) -> None:
    res = engine_instance.evaluate_claim(
        _base_claim("C017", manager_approval_evidence=None, requires_prior_approval=True),
        _base_bill(bill_number="B170", amount=500, category="train"),
    )
    assert res["decision"] == "NEEDS_MORE_INFO"
    assert res["rule_number"] == "R010"


# 18. Multiple meal claims on the same day (SQL GROUP BY cumulative cap)
def test_18_multiple_meal_claims_same_day_sql_cap(engine_instance: DecisionEngine) -> None:
    # Claim 1: INR 500 -> within INR 800
    c1 = engine_instance.evaluate_claim(
        _base_claim("C018A", employee_id="EMP_MULTI"),
        _base_bill(vendor="Cafe Morning", bill_number="M18A", expense_date="2026-01-10", amount=500),
    )
    assert c1["decision"] == "APPROVE"
    assert c1["rule_number"] == "R001"

    # Claim 2 same employee, same day: INR 450 -> cumulative SQL total = 950 > 800 without approval
    c2 = engine_instance.evaluate_claim(
        _base_claim("C018B", employee_id="EMP_MULTI", manager_approval_evidence=None),
        _base_bill(vendor="Cafe Evening", bill_number="M18B", expense_date="2026-01-10", amount=450),
    )
    assert c2["decision"] == "NEEDS_MORE_INFO"
    assert c2["rule_number"] == "R001"

    # Claim 3 same employee, same day WITH manager approval -> cumulative total approved
    c3 = engine_instance.evaluate_claim(
        _base_claim("C018C", employee_id="EMP_MULTI", manager_approval_evidence="MGR-DAY-OK"),
        _base_bill(vendor="Cafe Night", bill_number="M18C", expense_date="2026-01-10", amount=150),
    )
    assert c3["decision"] == "APPROVE"
    assert c3["rule_number"] == "R001"


# 19. Weekend claim with missing manager note once R011 is finalized
def test_19_weekend_claim_after_r011_finalized(
    db_engine: Engine,
    engine_instance: DecisionEngine,
) -> None:
    # 2026-01-10 is a Saturday
    # Before R011 is finalized/activated, unapproved draft rules must NOT be enforced
    before_res = engine_instance.evaluate_claim(
        _base_claim("C019A", travel_start="2026-01-09", travel_end="2026-01-11", weekend_manager_note=None),
        _base_bill(bill_number="W19A", expense_date="2026-01-10", amount=400, category="meal"),
    )
    assert before_res["decision"] == "APPROVE"

    # Simulate team confirming & finalizing R011 in PostgreSQL rules table
    with db_engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE rules
                SET is_active = TRUE,
                    is_finalized = TRUE
                WHERE rule_number = 'R011'
                """
            )
        )

    missing_note = engine_instance.evaluate_claim(
        _base_claim("C019B", travel_start="2026-01-09", travel_end="2026-01-11", weekend_manager_note=None),
        _base_bill(bill_number="W19B", expense_date="2026-01-10", amount=400, category="meal"),
    )
    assert missing_note["decision"] == "NEEDS_MORE_INFO"
    assert missing_note["rule_number"] == "R011"

    with_note = engine_instance.evaluate_claim(
        _base_claim(
            "C019C",
            employee_id="E03",
            travel_start="2026-01-09",
            travel_end="2026-01-11",
            weekend_manager_note="Approved weekend production cutover support",
        ),
        _base_bill(bill_number="W19C", expense_date="2026-01-10", amount=400, category="meal"),
    )
    assert with_note["decision"] == "APPROVE"


# 20. Transaction rollback when audit insertion fails
def test_20_transaction_rollback_when_audit_fails(db_engine: Engine) -> None:
    def failing_audit_hook(_session, _decision) -> None:
        raise RuntimeError("Simulated audit_logs write failure")

    failing_engine = DecisionEngine(
        engine=db_engine,
        before_audit_insert_hook=failing_audit_hook,
    )

    with pytest.raises(RuntimeError, match="Simulated audit_logs write failure"):
        failing_engine.evaluate_claim(
            _base_claim("C020_ROLLBACK"),
            _base_bill(bill_number="RB20", amount=300, category="meal"),
        )

    # Verify Claim, Bill, Decision, and AuditLog were ALL rolled back atomically
    with db_engine.connect() as conn:
        claim_cnt = conn.execute(
            text("SELECT COUNT(*) FROM claims WHERE claim_id = 'C020_ROLLBACK'")
        ).scalar_one()
        dec_cnt = conn.execute(
            text("SELECT COUNT(*) FROM decisions WHERE claim_id = 'C020_ROLLBACK'")
        ).scalar_one()
        aud_cnt = conn.execute(
            text("SELECT COUNT(*) FROM audit_logs WHERE claim_id = 'C020_ROLLBACK'")
        ).scalar_one()

    assert claim_cnt == 0
    assert dec_cnt == 0
    assert aud_cnt == 0


# Additional resilience & configurable DB limit tests
def test_common_json_format_and_malformed_inputs(
    db_engine: Engine,
    engine_instance: DecisionEngine,
) -> None:
    # Unified common JSON format missing claim-form fields returns NEEDS_MORE_INFO safely
    common_payload = {
        "claim_id": "C_COMMON_1",
        "employee_id": "E01",
        "vendor": "Hotel Sunrise",
        "bill_number": "BC1",
        "date": "2026-01-10",
        "amount": 3500,
        "category": "hotel",
        "gst_number": None,
    }
    res_common = engine_instance.evaluate_claim(common_payload)
    assert res_common["claim_id"] == "C_COMMON_1"
    assert res_common["decision"] == "NEEDS_MORE_INFO"

    # Malformed non-numeric amount & bad date
    res_bad = engine_instance.evaluate_claim(
        _base_claim("C_MALFORMED"),
        {"vendor": "Cafe", "bill_number": "BM1", "date": "not-a-date", "amount": "abc", "category": "meal"},
    )
    assert res_bad["decision"] == "NEEDS_MORE_INFO"
    assert res_bad["rule_number"] == "R006"

    # Configurable rules check: raise R001 daily cap in DB to 1000 without code changes
    with db_engine.begin() as conn:
        conn.execute(text("UPDATE rules SET max_amount = 1000.00 WHERE rule_number = 'R001'"))

    res_updated_cap = engine_instance.evaluate_claim(
        _base_claim("C_DYNAMIC_CAP", manager_approval_evidence=None),
        _base_bill(bill_number="DC1", amount=950, category="meal"),
    )
    assert res_updated_cap["decision"] == "APPROVE"
    assert res_updated_cap["rule_number"] == "R001"
