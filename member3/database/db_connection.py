"""Database connection, configuration, and SQLAlchemy ORM setup for Member 3."""

from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, Generator, Optional

from dotenv import load_dotenv
from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

# Load environment variables from member3/.env if present
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SCHEMA_SQL_PATH = Path(__file__).resolve().parent / "schema.sql"
SEED_RULES_SQL_PATH = Path(__file__).resolve().parent / "seed_rules.sql"


class Base(DeclarativeBase):
    """Base declarative class for Member 3 ORM models."""


class Claim(Base):
    """ORM mapping for the claims table."""

    __tablename__ = "claims"

    claim_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    employee_id: Mapped[str] = mapped_column(String(64), nullable=False)
    business_purpose: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_official_business: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    travel_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    travel_end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    submission_date: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=func.current_date()
    )
    manager_approval_evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    weekend_manager_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expense_category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    raw_claim_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    bills: Mapped[list["Bill"]] = relationship(
        "Bill", back_populates="claim", cascade="all, delete-orphan"
    )
    decisions: Mapped[list["Decision"]] = relationship(
        "Decision", back_populates="claim", cascade="all, delete-orphan"
    )


class Bill(Base):
    """ORM mapping for the bills table."""

    __tablename__ = "bills"

    bill_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("claims.claim_id", ondelete="CASCADE"), nullable=False
    )
    vendor: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    bill_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    expense_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    gst_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    receipt_available: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    receipt_clarity: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    cab_trip_time: Mapped[Optional[time]] = mapped_column(Time, nullable=True)
    is_airport_trip: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    contains_alcohol: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    hotel_nights: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    raw_bill_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    claim: Mapped["Claim"] = relationship("Claim", back_populates="bills")


class Rule(Base):
    """ORM mapping for the rules table."""

    __tablename__ = "rules"

    rule_number: Mapped[str] = mapped_column(String(16), primary_key=True)
    rule_name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    max_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    time_threshold: Mapped[Optional[time]] = mapped_column(Time, nullable=True)
    requires_approval_above_limit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_finalized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Decision(Base):
    """ORM mapping for the decisions table."""

    __tablename__ = "decisions"

    decision_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("claims.claim_id", ondelete="CASCADE"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    primary_rule_number: Mapped[str] = mapped_column(
        String(16), ForeignKey("rules.rule_number"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    violated_rules: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    claim: Mapped["Claim"] = relationship("Claim", back_populates="decisions")


class AuditLog(Base):
    """ORM mapping for the audit_logs table."""

    __tablename__ = "audit_logs"

    audit_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("claims.claim_id", ondelete="CASCADE"), nullable=False
    )
    decision_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("decisions.decision_id", ondelete="SET NULL"), nullable=True
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_number: Mapped[str] = mapped_column(
        String(16), ForeignKey("rules.rule_number"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    actor: Mapped[str] = mapped_column(
        String(64), nullable=False, default="decision_engine"
    )
    logged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


def get_database_url(use_test_db: bool = False) -> str:
    """Resolve database connection URL from environment variables.

    Never embeds real credentials in source code; requires .env or environment
    variables to be configured.
    """
    if use_test_db and os.getenv("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]

    if not use_test_db and os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]

    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    db_name = os.getenv("POSTGRES_DB")
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")

    if not all([db_name, user, password]):
        raise RuntimeError(
            "Database configuration is incomplete. Set DATABASE_URL or "
            "POSTGRES_DB, POSTGRES_USER, and POSTGRES_PASSWORD in .env."
        )

    if use_test_db:
        db_name = f"{db_name}_test"

    return f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{db_name}"


def create_db_engine(database_url: Optional[str] = None, echo: bool = False) -> Engine:
    """Create a configured SQLAlchemy Engine for PostgreSQL."""
    url = database_url or get_database_url()
    return create_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        future=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a SQLAlchemy sessionmaker bound to the provided engine."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@contextmanager
def get_db_session(
    engine: Optional[Engine] = None,
) -> Generator[Session, None, None]:
    """Yield a database session with safe rollback on error and guaranteed close."""
    active_engine = engine or create_db_engine()
    session_factory = create_session_factory(active_engine)
    session = session_factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_db_connection(engine: Optional[Engine] = None) -> bool:
    """Verify PostgreSQL connectivity using a lightweight SELECT 1 query."""
    active_engine = engine or create_db_engine()
    with active_engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar_one()
    return result == 1


def execute_sql_file(engine: Engine, sql_path: Path) -> None:
    """Execute a multi-statement PostgreSQL SQL script cleanly via raw DBAPI."""
    sql_content = sql_path.read_text(encoding="utf-8")
    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cursor:
            cursor.execute(sql_content)
        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()


def init_database(engine: Optional[Engine] = None) -> None:
    """Initialize schema tables and seed baseline reimbursement rules idempotently."""
    active_engine = engine or create_db_engine()
    execute_sql_file(active_engine, SCHEMA_SQL_PATH)
    execute_sql_file(active_engine, SEED_RULES_SQL_PATH)
