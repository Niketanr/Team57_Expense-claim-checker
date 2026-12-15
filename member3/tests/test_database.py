"""Database schema, constraints, SQL aggregation, and transaction tests for Member 3."""

from __future__ import annotations

import os
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError

MEMBER3_DIR = Path(__file__).resolve().parent.parent
if str(MEMBER3_DIR) not in sys.path:
    sys.path.insert(0, str(MEMBER3_DIR))

from database.db_connection import (
    AuditLog,
    Bill,
    Claim,
    Decision,
    check_db_connection,
    create_db_engine,
    create_session_factory,
    get_database_url,
    init_database,
)
from engine.policy_checks import calculate_daily_meal_total_sql


def _ensure_test_database() -> Engine:
    """Create and initialize an isolated PostgreSQL test database so production data is untouched."""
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
    """Provide an isolated initialized PostgreSQL engine for database tests."""
    engine = _ensure_test_database()
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables(db_engine: Engine) -> None:
    """Reset active transactional tables and rules before each test."""
    with db_engine.begin() as conn:
        conn.execute(
            text("TRUNCATE TABLE audit_logs, decisions, bills, claims RESTART IDENTITY CASCADE;")
        )
    init_database(db_engine)


def test_database_connection(db_engine: Engine) -> None:
    assert check_db_connection(db_engine) is True


def test_core_tables_and_seed_rules_exist(db_engine: Engine) -> None:
    with db_engine.connect() as conn:
        tables = set(
            conn.execute(
                text(
                    """
                    SELECT tablename
                    FROM pg_tables
                    WHERE schemaname = 'public'
                    """
                )
            ).scalars()
        )
        assert {"claims", "bills", "rules", "decisions", "audit_logs"}.issubset(tables)

        active_rules = set(
            conn.execute(
                text(
                    """
                    SELECT rule_number
                    FROM rules
                    WHERE is_active = TRUE AND is_finalized = TRUE
                    """
                )
            ).scalars()
        )
        expected_baseline = {f"R{i:03d}" for i in range(1, 11)}
        assert expected_baseline == active_rules

        pending_rules = set(
            conn.execute(
                text(
                    """
                    SELECT rule_number
                    FROM rules
                    WHERE is_active = FALSE AND is_finalized = FALSE
                    """
                )
            ).scalars()
        )
        assert {"R011", "R012", "R013"}.issubset(pending_rules)


def test_numeric_precision_and_check_constraints(db_engine: Engine) -> None:
    session_factory = create_session_factory(db_engine)

    # Negative bill amount must violate chk_bills_amount_non_negative
    with session_factory() as session:
        session.add(Claim(claim_id="TEST_CHK_1", employee_id="E01"))
        session.flush()
        session.add(
            Bill(
                claim_id="TEST_CHK_1",
                vendor="Cafe",
                bill_number="B1",
                expense_date=date(2026, 1, 10),
                amount=Decimal("-10.00"),
                category="meal",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    # Invalid decision status must violate chk_decisions_status_valid
    with session_factory() as session:
        session.add(Claim(claim_id="TEST_CHK_2", employee_id="E01"))
        session.flush()
        session.add(
            Decision(
                claim_id="TEST_CHK_2",
                decision="MAYBE",
                primary_rule_number="R001",
                reason="Invalid status check",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    # Reversed travel dates must violate chk_claims_travel_dates
    with session_factory() as session:
        session.add(
            Claim(
                claim_id="TEST_CHK_3",
                employee_id="E01",
                travel_start_date=date(2026, 1, 15),
                travel_end_date=date(2026, 1, 10),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_duplicate_bill_partial_unique_index(db_engine: Engine) -> None:
    session_factory = create_session_factory(db_engine)

    with session_factory() as session:
        session.add(Claim(claim_id="TEST_DUP_1", employee_id="E01"))
        session.add(Claim(claim_id="TEST_DUP_2", employee_id="E02"))
        session.flush()

        session.add(
            Bill(
                claim_id="TEST_DUP_1",
                vendor="Hotel Sunrise",
                bill_number="B123",
                expense_date=date(2026, 1, 10),
                amount=Decimal("3500.00"),
                category="hotel",
            )
        )
        session.commit()

        # Case/whitespace variation of same bill must trigger uq_bills_duplicate_identity
        session.add(
            Bill(
                claim_id="TEST_DUP_2",
                vendor="  hotel sunrise ",
                bill_number="b123",
                expense_date=date(2026, 1, 10),
                amount=Decimal("3500.00"),
                category="hotel",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Unrelated bills with missing bill_number must NOT be blocked as duplicates
        session.add(
            Bill(
                claim_id="TEST_DUP_1",
                vendor="Street Cafe",
                bill_number=None,
                expense_date=date(2026, 1, 11),
                amount=Decimal("250.00"),
                category="meal",
            )
        )
        session.add(
            Bill(
                claim_id="TEST_DUP_2",
                vendor="Street Cafe",
                bill_number=None,
                expense_date=date(2026, 1, 11),
                amount=Decimal("250.00"),
                category="meal",
            )
        )
        session.commit()


def test_sql_daily_meal_aggregation(db_engine: Engine) -> None:
    session_factory = create_session_factory(db_engine)
    target_date = date(2026, 2, 5)

    with session_factory() as session:
        session.add_all(
            [
                Claim(claim_id="TEST_MEAL_C1", employee_id="EMP_SQL_1"),
                Claim(claim_id="TEST_MEAL_C2", employee_id="EMP_SQL_1"),
                Claim(claim_id="TEST_MEAL_OTHER", employee_id="EMP_SQL_2"),
            ]
        )
        session.flush()
        session.add_all(
            [
                Bill(
                    claim_id="TEST_MEAL_C1",
                    vendor="Cafe A",
                    bill_number="M-1",
                    expense_date=target_date,
                    amount=Decimal("320.50"),
                    category="meal",
                    contains_alcohol=False,
                ),
                Bill(
                    claim_id="TEST_MEAL_C2",
                    vendor="Cafe B",
                    bill_number="M-2",
                    expense_date=target_date,
                    amount=Decimal("510.25"),
                    category="meal",
                    contains_alcohol=False,
                ),
                Bill(
                    claim_id="TEST_MEAL_OTHER",
                    vendor="Cafe C",
                    bill_number="M-3",
                    expense_date=target_date,
                    amount=Decimal("400.00"),
                    category="meal",
                    contains_alcohol=False,
                ),
            ]
        )
        session.commit()

        total, count = calculate_daily_meal_total_sql(
            session=session,
            employee_id="EMP_SQL_1",
            expense_date=target_date,
            current_claim_id="TEST_MEAL_C2",
        )
        assert total == Decimal("830.75")
        assert count == 2


def test_atomic_decision_and_audit_persistence(db_engine: Engine) -> None:
    session_factory = create_session_factory(db_engine)
    with session_factory() as session:
        session.add(Claim(claim_id="TEST_AUD_1", employee_id="E01"))
        session.flush()
        dec = Decision(
            claim_id="TEST_AUD_1",
            decision="APPROVE",
            primary_rule_number="R004",
            reason="Valid train ticket",
        )
        session.add(dec)
        session.flush()
        session.add(
            AuditLog(
                claim_id="TEST_AUD_1",
                decision_id=dec.decision_id,
                decision="APPROVE",
                rule_number="R004",
                reason="Valid train ticket",
            )
        )
        session.commit()

        dec_count = session.execute(
            text("SELECT COUNT(*) FROM decisions WHERE claim_id = 'TEST_AUD_1'")
        ).scalar_one()
        aud_count = session.execute(
            text("SELECT COUNT(*) FROM audit_logs WHERE claim_id = 'TEST_AUD_1'")
        ).scalar_one()
        assert dec_count == 1
        assert aud_count == 1
