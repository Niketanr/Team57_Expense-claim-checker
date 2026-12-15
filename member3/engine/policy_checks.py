"""Individual policy evaluation functions and SQL-based aggregations for Member 3.

All policy limits and thresholds (e.g., daily meal cap, hotel per-night cap,
cab time cutoff) are retrieved dynamically from the PostgreSQL ``rules`` table
rather than hardcoded across Python logic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal
from typing import Any, Literal, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

DecisionStatus = Literal["APPROVE", "REJECT", "NEEDS_MORE_INFO"]
FindingStatus = Literal["PASS", "REJECT", "NEEDS_MORE_INFO"]

UNCLEAR_CLARITY_VALUES = {"unclear", "blurry", "illegible", "missing"}
NON_BUSINESS_KEYWORDS = {"personal", "non-business", "private", "vacation", "holiday"}

MEAL_CATEGORIES = {"meal", "meals", "food", "dining"}
CAB_CATEGORIES = {"cab", "taxi", "uber", "ola", "auto"}
HOTEL_CATEGORIES = {"hotel", "lodging", "stay", "accommodation"}
DEFAULT_TRAIN_CATEGORIES = {"train", "public_transport", "metro", "bus", "rail"}


@dataclass
class RuleDefinition:
    """In-memory representation of an active, finalized row from ``rules``."""

    rule_number: str
    rule_name: str
    category: str
    description: str
    max_amount: Optional[Decimal]
    time_threshold: Optional[time]
    requires_approval_above_limit: bool
    is_active: bool
    is_finalized: bool
    priority: int
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class RuleFinding:
    """Outcome of evaluating a single policy rule against a claim/bill."""

    rule_number: str
    status: FindingStatus
    priority: int
    reason: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_number": self.rule_number,
            "status": self.status,
            "priority": self.priority,
            "reason": self.reason,
            "details": self.details,
        }


def normalize_category(raw_category: Optional[str]) -> Optional[str]:
    """Normalize category aliases into canonical policy categories."""
    if raw_category is None:
        return None
    cleaned = str(raw_category).strip().lower()
    if not cleaned:
        return None
    if cleaned in MEAL_CATEGORIES:
        return "meal"
    if cleaned in CAB_CATEGORIES:
        return "cab"
    if cleaned in HOTEL_CATEGORIES:
        return "hotel"
    if cleaned in DEFAULT_TRAIN_CATEGORIES:
        return "train"
    return cleaned


def load_active_rules(session: Session) -> dict[str, RuleDefinition]:
    """Load all active AND finalized policy rules ordered by priority."""
    query = text(
        """
        SELECT
            rule_number,
            rule_name,
            category,
            description,
            max_amount,
            time_threshold,
            requires_approval_above_limit,
            is_active,
            is_finalized,
            priority,
            config
        FROM rules
        WHERE is_active = TRUE
          AND is_finalized = TRUE
        ORDER BY priority ASC, rule_number ASC
        """
    )
    rows = session.execute(query).mappings().all()
    rules: dict[str, RuleDefinition] = {}
    for row in rows:
        rules[row["rule_number"]] = RuleDefinition(
            rule_number=row["rule_number"],
            rule_name=row["rule_name"],
            category=row["category"],
            description=row["description"],
            max_amount=Decimal(str(row["max_amount"])) if row["max_amount"] is not None else None,
            time_threshold=row["time_threshold"],
            requires_approval_above_limit=bool(row["requires_approval_above_limit"]),
            is_active=bool(row["is_active"]),
            is_finalized=bool(row["is_finalized"]),
            priority=int(row["priority"]),
            config=dict(row["config"] or {}),
        )
    return rules


def calculate_daily_meal_total_sql(
    session: Session,
    employee_id: str,
    expense_date: date,
    current_claim_id: Optional[str] = None,
) -> tuple[Decimal, int]:
    """Calculate combined daily meal expenses for an employee using PostgreSQL GROUP BY.

    Aggregates all non-alcohol meal bills across all non-rejected claims for the
    given employee on ``expense_date`` (including ``current_claim_id`` within the
    active transaction).
    """
    query = text(
        """
        SELECT
            c.employee_id,
            b.expense_date,
            COALESCE(SUM(b.amount), 0) AS total_daily_meal_amount,
            COUNT(b.bill_id) AS meal_bill_count
        FROM bills b
        JOIN claims c ON c.claim_id = b.claim_id
        WHERE c.employee_id = :employee_id
          AND b.expense_date = :expense_date
          AND LOWER(TRIM(b.category)) IN ('meal', 'meals', 'food', 'dining')
          AND COALESCE(b.contains_alcohol, FALSE) = FALSE
          AND (
              (:current_claim_id IS NOT NULL AND c.claim_id = :current_claim_id)
              OR NOT EXISTS (
                  SELECT 1
                  FROM decisions d
                  WHERE d.claim_id = c.claim_id
                    AND d.decision = 'REJECT'
              )
          )
        GROUP BY c.employee_id, b.expense_date
        """
    )
    row = (
        session.execute(
            query,
            {
                "employee_id": employee_id,
                "expense_date": expense_date,
                "current_claim_id": current_claim_id,
            },
        )
        .mappings()
        .first()
    )
    if row is None:
        return Decimal("0.00"), 0
    return Decimal(str(row["total_daily_meal_amount"])), int(row["meal_bill_count"])


def check_duplicate_bill_sql(
    session: Session,
    vendor: Optional[str],
    bill_number: Optional[str],
    expense_date: Optional[date],
    amount: Optional[Decimal],
    exclude_claim_id: Optional[str] = None,
) -> Optional[int]:
    """Check if an identical bill already exists in ``bills`` using parameterized SQL.

    Matches the same four-field composite key enforced by ``uq_bills_duplicate_identity``
    and intentionally skips checks when ``bill_number`` or other key fields are missing.
    """
    if (
        not vendor
        or not vendor.strip()
        or not bill_number
        or not bill_number.strip()
        or expense_date is None
        or amount is None
    ):
        return None

    query = text(
        """
        SELECT bill_id
        FROM bills
        WHERE LOWER(TRIM(vendor)) = LOWER(TRIM(:vendor))
          AND LOWER(TRIM(bill_number)) = LOWER(TRIM(:bill_number))
          AND expense_date = :expense_date
          AND amount = :amount
          AND (:exclude_claim_id IS NULL OR claim_id <> :exclude_claim_id)
        LIMIT 1
        """
    )
    return session.execute(
        query,
        {
            "vendor": vendor,
            "bill_number": bill_number,
            "expense_date": expense_date,
            "amount": amount,
            "exclude_claim_id": exclude_claim_id,
        },
    ).scalar_one_or_none()


def check_official_business(
    rule: RuleDefinition,
    is_official_business: Optional[bool],
    business_purpose: Optional[str],
) -> RuleFinding:
    """R008: Verify expense is for official business."""
    purpose_clean = str(business_purpose).strip() if business_purpose is not None else ""

    if is_official_business is False or purpose_clean.lower() in NON_BUSINESS_KEYWORDS:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="REJECT",
            priority=rule.priority,
            reason="Expense is marked or described as non-business/personal and is not reimbursable under R008.",
            details={"is_official_business": is_official_business, "business_purpose": business_purpose},
        )

    if is_official_business is None and not purpose_clean:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason="Business purpose is missing; cannot confirm official business relevance under R008.",
            details={"missing_field": "business_purpose"},
        )

    return RuleFinding(
        rule_number=rule.rule_number,
        status="PASS",
        priority=rule.priority,
        reason="Official business purpose confirmed under R008.",
        details={"business_purpose": purpose_clean or "confirmed"},
    )


def check_missing_documents(
    rule: RuleDefinition,
    vendor: Optional[str],
    expense_date: Optional[date],
    amount: Optional[Decimal],
    category: Optional[str],
    receipt_available: Optional[bool],
    receipt_clarity: Optional[str],
    malformed_errors: list[str],
) -> RuleFinding:
    """R006: Ensure essential receipts and required bill details are present and clear."""
    if malformed_errors:
        # Negative monetary amounts are invalid claims; unparseable/malformed fields need clarification
        has_negative = any("negative" in err.lower() for err in malformed_errors)
        return RuleFinding(
            rule_number=rule.rule_number,
            status="REJECT" if has_negative else "NEEDS_MORE_INFO",
            priority=rule.priority,
            reason=f"Invalid or malformed input fields: {'; '.join(malformed_errors)}.",
            details={"malformed_errors": malformed_errors},
        )

    if receipt_available is False:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason="Supporting receipt is missing (receipt_available=false); cannot verify claim under R006.",
            details={"receipt_available": False},
        )

    if receipt_clarity is not None and receipt_clarity.strip().lower() in UNCLEAR_CLARITY_VALUES:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason=f"Receipt image/details are '{receipt_clarity}'; a clear receipt is required under R006.",
            details={"receipt_clarity": receipt_clarity},
        )

    missing_fields: list[str] = []
    if not vendor or not str(vendor).strip():
        missing_fields.append("vendor")
    if expense_date is None:
        missing_fields.append("expense_date")
    if amount is None:
        missing_fields.append("amount")
    if not category or not str(category).strip():
        missing_fields.append("category")

    if missing_fields:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason=f"Essential bill details missing ({', '.join(missing_fields)}) under R006.",
            details={"missing_fields": missing_fields},
        )

    return RuleFinding(
        rule_number=rule.rule_number,
        status="PASS",
        priority=rule.priority,
        reason="Essential receipt and bill details are present and clear under R006.",
    )


def check_gst_record(rule: RuleDefinition, gst_number: Optional[str]) -> RuleFinding:
    """R007: Record GST number when present; missing GST never causes rejection."""
    cleaned_gst = str(gst_number).strip() if gst_number else None
    if cleaned_gst:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="PASS",
            priority=rule.priority,
            reason=f"GST invoice number '{cleaned_gst}' recorded under R007.",
            details={"gst_number": cleaned_gst},
        )
    return RuleFinding(
        rule_number=rule.rule_number,
        status="PASS",
        priority=rule.priority,
        reason="GST number not provided; recorded as null without penalty per R007.",
        details={"gst_number": None},
    )


def check_travel_dates(
    rule: RuleDefinition,
    travel_start_date: Optional[date],
    travel_end_date: Optional[date],
    expense_date: Optional[date],
) -> RuleFinding:
    """R009: Verify expense_date falls within declared travel start and end dates."""
    if travel_start_date is None or travel_end_date is None:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason="Declared travel start or end date is missing; cannot verify travel window under R009.",
            details={
                "travel_start_date": str(travel_start_date) if travel_start_date else None,
                "travel_end_date": str(travel_end_date) if travel_end_date else None,
            },
        )

    if travel_end_date < travel_start_date:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="REJECT",
            priority=rule.priority,
            reason="Declared travel_end_date is earlier than travel_start_date under R009.",
            details={
                "travel_start_date": str(travel_start_date),
                "travel_end_date": str(travel_end_date),
            },
        )

    if expense_date is None:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason="Expense date is missing; cannot verify travel date window under R009.",
        )

    if expense_date < travel_start_date or expense_date > travel_end_date:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="REJECT",
            priority=rule.priority,
            reason=(
                f"Expense date {expense_date} falls outside declared travel window "
                f"({travel_start_date} to {travel_end_date}) under R009."
            ),
            details={
                "expense_date": str(expense_date),
                "travel_start_date": str(travel_start_date),
                "travel_end_date": str(travel_end_date),
            },
        )

    return RuleFinding(
        rule_number=rule.rule_number,
        status="PASS",
        priority=rule.priority,
        reason=f"Expense date {expense_date} is within declared travel window under R009.",
    )


def check_meal_policy(
    session: Session,
    rule: RuleDefinition,
    employee_id: str,
    claim_id: str,
    expense_date: Optional[date],
    amount: Optional[Decimal],
    contains_alcohol: Optional[bool],
    has_manager_approval: bool,
) -> tuple[RuleFinding, bool]:
    """R001: Enforce alcohol exclusion and SQL-based daily meal cap.

    Returns ``(RuleFinding, requires_manager_approval)``.
    """
    alcohol_allowed = bool(rule.config.get("alcohol_allowed", False))
    if contains_alcohol is True and not alcohol_allowed:
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="REJECT",
                priority=rule.priority,
                reason="Alcohol expenses are strictly non-reimbursable under R001.",
                details={"contains_alcohol": True},
            ),
            False,
        )

    if expense_date is None or amount is None:
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="NEEDS_MORE_INFO",
                priority=rule.priority,
                reason="Cannot compute SQL daily meal total without expense_date and amount under R001.",
            ),
            False,
        )

    daily_cap = rule.max_amount if rule.max_amount is not None else Decimal("800.00")
    daily_total, bill_count = calculate_daily_meal_total_sql(
        session=session,
        employee_id=employee_id,
        expense_date=expense_date,
        current_claim_id=claim_id,
    )

    if daily_total <= daily_cap:
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="PASS",
                priority=rule.priority,
                reason=(
                    f"Combined daily meal total (INR {daily_total:.2f} across {bill_count} bill(s)) "
                    f"is within the INR {daily_cap:.2f} limit under R001."
                ),
                details={
                    "daily_total": str(daily_total),
                    "daily_cap": str(daily_cap),
                    "bill_count": bill_count,
                },
            ),
            False,
        )

    # Exceeds daily cap
    if rule.requires_approval_above_limit:
        if has_manager_approval:
            return (
                RuleFinding(
                    rule_number=rule.rule_number,
                    status="PASS",
                    priority=rule.priority,
                    reason=(
                        f"Combined daily meal total (INR {daily_total:.2f}) exceeds INR {daily_cap:.2f}, "
                        f"and valid manager approval evidence was provided under R001/R010."
                    ),
                    details={
                        "daily_total": str(daily_total),
                        "daily_cap": str(daily_cap),
                        "bill_count": bill_count,
                        "manager_approved": True,
                    },
                ),
                True,
            )
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="NEEDS_MORE_INFO",
                priority=rule.priority,
                reason=(
                    f"Combined daily meal total (INR {daily_total:.2f} across {bill_count} bill(s)) "
                    f"exceeds the INR {daily_cap:.2f} limit and requires manager approval evidence under R001."
                ),
                details={
                    "daily_total": str(daily_total),
                    "daily_cap": str(daily_cap),
                    "bill_count": bill_count,
                    "manager_approved": False,
                },
            ),
            True,
        )

    return (
        RuleFinding(
            rule_number=rule.rule_number,
            status="REJECT",
            priority=rule.priority,
            reason=f"Combined daily meal total (INR {daily_total:.2f}) exceeds INR {daily_cap:.2f} under R001.",
            details={"daily_total": str(daily_total), "daily_cap": str(daily_cap)},
        ),
        False,
    )


def check_cab_policy(
    rule: RuleDefinition,
    cab_trip_time: Optional[time],
    is_airport_trip: Optional[bool],
) -> RuleFinding:
    """R002: Cab trips are reimbursable only after 9 PM (21:00) or for airport travel."""
    cutoff = rule.time_threshold or time(21, 0, 0)
    airport_exempt = bool(rule.config.get("airport_exempt", True))

    if is_airport_trip is True and airport_exempt:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="PASS",
            priority=rule.priority,
            reason="Airport cab travel is reimbursable under R002.",
            details={"is_airport_trip": True},
        )

    if cab_trip_time is None:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason="Cab trip time is missing for non-airport travel; cannot verify post-9 PM eligibility under R002.",
            details={"cab_trip_time": None, "is_airport_trip": is_airport_trip},
        )

    if cab_trip_time >= cutoff:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="PASS",
            priority=rule.priority,
            reason=f"Cab trip at {cab_trip_time.strftime('%H:%M')} meets the {cutoff.strftime('%H:%M')} threshold under R002.",
            details={"cab_trip_time": cab_trip_time.strftime("%H:%M:%S")},
        )

    return RuleFinding(
        rule_number=rule.rule_number,
        status="REJECT",
        priority=rule.priority,
        reason=(
            f"Cab trip at {cab_trip_time.strftime('%H:%M')} is before {cutoff.strftime('%H:%M')} "
            f"and is not marked as airport travel under R002."
        ),
        details={
            "cab_trip_time": cab_trip_time.strftime("%H:%M:%S"),
            "cutoff": cutoff.strftime("%H:%M:%S"),
            "is_airport_trip": bool(is_airport_trip),
        },
    )


def check_hotel_policy(
    rule: RuleDefinition,
    amount: Optional[Decimal],
    hotel_nights: Optional[int],
    has_manager_approval: bool,
) -> tuple[RuleFinding, bool]:
    """R003: Enforce per-night hotel limit (INR 4,000/night) and prior approval."""
    if amount is None:
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="NEEDS_MORE_INFO",
                priority=rule.priority,
                reason="Hotel amount is missing; cannot evaluate per-night limit under R003.",
            ),
            False,
        )

    nights = hotel_nights if hotel_nights is not None else 1
    if nights <= 0:
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="NEEDS_MORE_INFO",
                priority=rule.priority,
                reason="Hotel duration (nights) must be a positive integer under R003.",
                details={"hotel_nights": hotel_nights},
            ),
            False,
        )

    per_night_cap = rule.max_amount if rule.max_amount is not None else Decimal("4000.00")
    per_night_cost = (amount / Decimal(nights)).quantize(Decimal("0.01"))

    if per_night_cost <= per_night_cap:
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="PASS",
                priority=rule.priority,
                reason=(
                    f"Hotel rate of INR {per_night_cost:.2f}/night ({nights} night(s)) is within "
                    f"the INR {per_night_cap:.2f}/night limit under R003."
                ),
                details={
                    "per_night_cost": str(per_night_cost),
                    "hotel_nights": nights,
                    "per_night_cap": str(per_night_cap),
                },
            ),
            False,
        )

    if rule.requires_approval_above_limit:
        if has_manager_approval:
            return (
                RuleFinding(
                    rule_number=rule.rule_number,
                    status="PASS",
                    priority=rule.priority,
                    reason=(
                        f"Hotel rate of INR {per_night_cost:.2f}/night exceeds INR {per_night_cap:.2f}, "
                        f"and prior manager approval evidence was provided under R003/R010."
                    ),
                    details={
                        "per_night_cost": str(per_night_cost),
                        "hotel_nights": nights,
                        "per_night_cap": str(per_night_cap),
                        "manager_approved": True,
                    },
                ),
                True,
            )
        return (
            RuleFinding(
                rule_number=rule.rule_number,
                status="NEEDS_MORE_INFO",
                priority=rule.priority,
                reason=(
                    f"Hotel rate of INR {per_night_cost:.2f}/night ({nights} night(s)) exceeds "
                    f"INR {per_night_cap:.2f}/night and requires prior manager approval under R003."
                ),
                details={
                    "per_night_cost": str(per_night_cost),
                    "hotel_nights": nights,
                    "per_night_cap": str(per_night_cap),
                    "manager_approved": False,
                },
            ),
            True,
        )

    return (
        RuleFinding(
            rule_number=rule.rule_number,
            status="REJECT",
            priority=rule.priority,
            reason=f"Hotel rate of INR {per_night_cost:.2f}/night exceeds INR {per_night_cap:.2f}/night under R003.",
            details={"per_night_cost": str(per_night_cost), "hotel_nights": nights},
        ),
        False,
    )


def check_train_transport_policy(
    rule: RuleDefinition,
    receipt_available: Optional[bool],
    receipt_clarity: Optional[str],
) -> RuleFinding:
    """R004: Official train and public transport travel is reimbursable with valid tickets/receipts."""
    if receipt_available is False or (
        receipt_clarity is not None and receipt_clarity.strip().lower() in UNCLEAR_CLARITY_VALUES
    ):
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason="Valid train/public transport ticket or clear receipt is required under R004.",
        )

    return RuleFinding(
        rule_number=rule.rule_number,
        status="PASS",
        priority=rule.priority,
        reason="Official train/public transport expense supported by valid ticket/receipt under R004.",
    )


def check_manager_approval(
    rule: RuleDefinition,
    requires_prior_approval: bool,
    manager_approval_evidence: Optional[str],
) -> RuleFinding:
    """R010: Expenses requiring prior approval cannot be approved without approval evidence."""
    has_evidence = bool(manager_approval_evidence and str(manager_approval_evidence).strip())
    if requires_prior_approval and not has_evidence:
        return RuleFinding(
            rule_number=rule.rule_number,
            status="NEEDS_MORE_INFO",
            priority=rule.priority,
            reason="Prior manager approval evidence is required before this expense can be approved under R010.",
            details={"requires_prior_approval": True, "manager_approval_evidence": None},
        )
    return RuleFinding(
        rule_number=rule.rule_number,
        status="PASS",
        priority=rule.priority,
        reason="Manager approval requirement satisfied under R010.",
        details={"requires_prior_approval": requires_prior_approval, "has_evidence": has_evidence},
    )


def check_extensible_rule(
    rule: RuleDefinition,
    expense_date: Optional[date],
    amount: Optional[Decimal],
    category: Optional[str],
    weekend_manager_note: Optional[str],
    manager_approval_evidence: Optional[str],
) -> Optional[RuleFinding]:
    """Evaluate finalized database-configured additional rules (e.g., R011, R012, R013).

    Only executed when the rule has ``is_active=TRUE`` AND ``is_finalized=TRUE`` in
    PostgreSQL, ensuring unapproved rules are never silently enforced.
    """
    check_type = rule.config.get("check_type")

    if check_type == "weekend_manager_note":
        if expense_date is None:
            return None
        weekend_days = set(rule.config.get("weekend_days", [5, 6]))
        if expense_date.weekday() in weekend_days:
            has_note = bool(weekend_manager_note and str(weekend_manager_note).strip())
            if not has_note:
                outcome: FindingStatus = rule.config.get("on_missing", "NEEDS_MORE_INFO")
                if outcome not in ("REJECT", "NEEDS_MORE_INFO"):
                    outcome = "NEEDS_MORE_INFO"
                return RuleFinding(
                    rule_number=rule.rule_number,
                    status=outcome,
                    priority=rule.priority,
                    reason=(
                        f"Expense date {expense_date} falls on a weekend and requires a "
                        f"weekend manager note under {rule.rule_number}."
                    ),
                    details={"expense_date": str(expense_date), "weekday": expense_date.weekday()},
                )
        return RuleFinding(
            rule_number=rule.rule_number,
            status="PASS",
            priority=rule.priority,
            reason=f"Weekend manager note check satisfied under {rule.rule_number}.",
        )

    if check_type == "configurable_threshold":
        if rule.category != "general" and normalize_category(rule.category) != category:
            return None
        if rule.max_amount is None or amount is None:
            return None
        if amount > rule.max_amount:
            has_approval = bool(
                manager_approval_evidence and str(manager_approval_evidence).strip()
            )
            if rule.requires_approval_above_limit and not has_approval:
                return RuleFinding(
                    rule_number=rule.rule_number,
                    status="NEEDS_MORE_INFO",
                    priority=rule.priority,
                    reason=(
                        f"Amount INR {amount:.2f} exceeds {rule.rule_number} limit "
                        f"INR {rule.max_amount:.2f} without manager approval."
                    ),
                )
            if not rule.requires_approval_above_limit:
                return RuleFinding(
                    rule_number=rule.rule_number,
                    status="REJECT",
                    priority=rule.priority,
                    reason=(
                        f"Amount INR {amount:.2f} exceeds {rule.rule_number} maximum "
                        f"limit INR {rule.max_amount:.2f}."
                    ),
                )
        return RuleFinding(
            rule_number=rule.rule_number,
            status="PASS",
            priority=rule.priority,
            reason=f"Configurable threshold satisfied under {rule.rule_number}.",
        )

    return None
