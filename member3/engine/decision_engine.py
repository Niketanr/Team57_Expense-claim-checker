"""Decision Engine coordinating PostgreSQL persistence, policy checks, and atomic auditing.

Accepts claim and extracted bill JSON (either as separate dicts or as a unified
payload matching the team's common JSON format), evaluates all active & finalized
rules loaded from PostgreSQL, persists decisions and audit logs atomically in a
single database transaction, and returns a structured decision payload.
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Optional

from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.db_connection import (
    AuditLog,
    Bill,
    Claim,
    Decision,
    create_db_engine,
    create_session_factory,
)
from engine.policy_checks import (
    RuleDefinition,
    RuleFinding,
    check_cab_policy,
    check_duplicate_bill_sql,
    check_extensible_rule,
    check_gst_record,
    check_hotel_policy,
    check_manager_approval,
    check_meal_policy,
    check_missing_documents,
    check_official_business,
    check_train_transport_policy,
    check_travel_dates,
    load_active_rules,
    normalize_category,
)

logger = logging.getLogger(__name__)

BASELINE_RULE_NUMBERS = {
    "R001",
    "R002",
    "R003",
    "R004",
    "R005",
    "R006",
    "R007",
    "R008",
    "R009",
    "R010",
}


def _parse_date(value: Any, field_name: str, errors: list[str]) -> Optional[date]:
    """Safely parse a date from date/datetime/ISO string."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(cleaned, fmt).date()
            except ValueError:
                continue
        try:
            return date.fromisoformat(cleaned[:10])
        except ValueError:
            errors.append(f"Invalid date format for '{field_name}': {value!r}")
            return None
    errors.append(f"Unsupported type for '{field_name}': {type(value).__name__}")
    return None


def _parse_time(value: Any, field_name: str, errors: list[str]) -> Optional[time]:
    """Safely parse a time from time/24h string/12h string."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p"):
            try:
                return datetime.strptime(cleaned, fmt).time()
            except ValueError:
                continue
        errors.append(f"Invalid time format for '{field_name}': {value!r}")
        return None
    errors.append(f"Unsupported type for '{field_name}': {type(value).__name__}")
    return None


def _parse_decimal(value: Any, field_name: str, errors: list[str]) -> Optional[Decimal]:
    """Safely parse monetary values into Decimal (never float)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        errors.append(f"Invalid boolean for monetary field '{field_name}'")
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        errors.append(f"Non-finite numeric value for '{field_name}'")
        return None
    try:
        dec = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        errors.append(f"Malformed monetary amount for '{field_name}': {value!r}")
        return None
    if dec < Decimal("0"):
        errors.append(f"Negative monetary amount is not allowed for '{field_name}': {dec}")
        return None
    return dec.quantize(Decimal("0.01"))


def _parse_bool(value: Any) -> Optional[bool]:
    """Safely parse optional boolean values."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "y"}:
            return True
        if lowered in {"false", "0", "no", "n"}:
            return False
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return None


def _parse_positive_int(value: Any, field_name: str, errors: list[str]) -> Optional[int]:
    """Safely parse positive integers (e.g., hotel_nights)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        errors.append(f"Invalid boolean for integer field '{field_name}'")
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        errors.append(f"Invalid integer for '{field_name}': {value!r}")
        return None
    if parsed <= 0:
        errors.append(f"'{field_name}' must be positive, got {parsed}")
        return None
    return parsed


def _is_unique_violation(exc: IntegrityError) -> bool:
    """Return True if SQLAlchemy IntegrityError wraps PostgreSQL SQLSTATE 23505."""
    orig = getattr(exc, "orig", None)
    pgcode = getattr(orig, "pgcode", None)
    if pgcode == "23505":
        return True
    return "uq_bills_duplicate_identity" in str(exc).lower() or "duplicate key" in str(exc).lower()


class DecisionEngine:
    """Evaluates expense claims against database-configured rules with atomic audit logging.

    Rule Precedence:
      1. Confirmed ``REJECT`` violations (ordered by ascending rule ``priority``).
         Examples: duplicate bill (R005), non-business (R008), alcohol (R001),
         outside travel dates (R009), pre-9 PM non-airport cab (R002).
      2. ``NEEDS_MORE_INFO`` findings (ordered by ascending rule ``priority``).
         Examples: missing/unclear receipt or missing fields (R006), limit exceeded
         without manager approval (R001/R003/R010), finalized weekend note missing (R011).
      3. ``APPROVE`` when all applicable checks pass.
    """

    def __init__(
        self,
        engine: Optional[Engine] = None,
        before_audit_insert_hook: Optional[Callable[[Session, Decision], None]] = None,
    ) -> None:
        self.engine = engine or create_db_engine()
        self.session_factory = create_session_factory(self.engine)
        # Optional hook (primarily for transaction rollback tests) executed after
        # inserting the Decision row and before inserting the AuditLog row.
        self.before_audit_insert_hook = before_audit_insert_hook

    def evaluate_claim(
        self,
        claim_data: Any,
        bill_data: Any = None,
        actor: str = "decision_engine",
    ) -> dict[str, Any]:
        """Evaluate a claim and extracted bill(s), persist decision + audit log atomically."""
        if not isinstance(claim_data, dict):
            return {
                "claim_id": None,
                "decision": "NEEDS_MORE_INFO",
                "rule_number": "R006",
                "reason": "Malformed input: claim_data must be a JSON object/dictionary.",
                "violated_rules": [],
            }

        raw_claim_id = claim_data.get("claim_id")
        raw_employee_id = claim_data.get("employee_id")
        claim_id = str(raw_claim_id).strip() if raw_claim_id is not None else ""
        employee_id = str(raw_employee_id).strip() if raw_employee_id is not None else ""

        if not claim_id or not employee_id:
            missing = []
            if not claim_id:
                missing.append("claim_id")
            if not employee_id:
                missing.append("employee_id")
            return {
                "claim_id": claim_id or None,
                "decision": "NEEDS_MORE_INFO",
                "rule_number": "R006",
                "reason": f"Missing mandatory identifier(s): {', '.join(missing)}.",
                "violated_rules": [
                    {
                        "rule_number": "R006",
                        "status": "NEEDS_MORE_INFO",
                        "priority": 15,
                        "reason": f"Missing mandatory identifier(s): {', '.join(missing)}.",
                    }
                ],
            }

        # Normalize bill_data: support separate bill_data dict, list of bills,
        # claim_data["bills"], or unified common JSON format inside claim_data.
        if bill_data is None:
            if isinstance(claim_data.get("bills"), list):
                bill_items = claim_data["bills"]
            else:
                bill_items = [claim_data]
        elif isinstance(bill_data, list):
            bill_items = bill_data
        elif isinstance(bill_data, dict):
            bill_items = [bill_data]
        else:
            return {
                "claim_id": claim_id,
                "decision": "NEEDS_MORE_INFO",
                "rule_number": "R006",
                "reason": "Malformed input: bill_data must be a JSON object or list of objects.",
                "violated_rules": [],
            }

        session = self.session_factory()
        try:
            with session.begin():
                result = self._evaluate_in_transaction(
                    session=session,
                    claim_id=claim_id,
                    employee_id=employee_id,
                    claim_data=claim_data,
                    bill_items=bill_items,
                    actor=actor,
                )
            return result
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _evaluate_in_transaction(
        self,
        session: Session,
        claim_id: str,
        employee_id: str,
        claim_data: dict[str, Any],
        bill_items: list[Any],
        actor: str,
    ) -> dict[str, Any]:
        """Execute claim/bill persistence, policy evaluation, decision & audit insert."""
        rules = load_active_rules(session)
        claim_errors: list[str] = []

        travel_start = _parse_date(
            claim_data.get("travel_start_date"), "travel_start_date", claim_errors
        )
        travel_end = _parse_date(
            claim_data.get("travel_end_date"), "travel_end_date", claim_errors
        )
        submission_date = _parse_date(
            claim_data.get("submission_date"), "submission_date", claim_errors
        ) or date.today()

        business_purpose = claim_data.get("business_purpose")
        is_official_business = _parse_bool(claim_data.get("is_official_business"))
        manager_approval_evidence = claim_data.get("manager_approval_evidence")
        weekend_manager_note = claim_data.get("weekend_manager_note")
        explicit_prior_approval_req = bool(_parse_bool(claim_data.get("requires_prior_approval")))

        raw_claim_category = claim_data.get("expense_category") or claim_data.get("category")
        claim_category = normalize_category(raw_claim_category)

        # Upsert/fetch Claim row (for DB travel_dates check, avoid DB CHECK error if reversed)
        db_travel_start = travel_start
        db_travel_end = travel_end
        if travel_start and travel_end and travel_end < travel_start:
            db_travel_start = None
            db_travel_end = None

        existing_claim = session.get(Claim, claim_id)
        if existing_claim is None:
            claim_row = Claim(
                claim_id=claim_id,
                employee_id=employee_id,
                business_purpose=str(business_purpose).strip() if business_purpose is not None else None,
                is_official_business=is_official_business,
                travel_start_date=db_travel_start,
                travel_end_date=db_travel_end,
                submission_date=submission_date,
                manager_approval_evidence=(
                    str(manager_approval_evidence).strip()
                    if manager_approval_evidence is not None
                    else None
                ),
                weekend_manager_note=(
                    str(weekend_manager_note).strip()
                    if weekend_manager_note is not None
                    else None
                ),
                expense_category=claim_category,
                raw_claim_json=claim_data,
            )
            session.add(claim_row)
            session.flush()
        else:
            existing_claim.employee_id = employee_id
            if business_purpose is not None:
                existing_claim.business_purpose = str(business_purpose).strip()
            if is_official_business is not None:
                existing_claim.is_official_business = is_official_business
            if db_travel_start is not None:
                existing_claim.travel_start_date = db_travel_start
            if db_travel_end is not None:
                existing_claim.travel_end_date = db_travel_end
            if manager_approval_evidence is not None:
                existing_claim.manager_approval_evidence = str(manager_approval_evidence).strip()
            if weekend_manager_note is not None:
                existing_claim.weekend_manager_note = str(weekend_manager_note).strip()
            if claim_category is not None:
                existing_claim.expense_category = claim_category
            existing_claim.raw_claim_json = claim_data
            session.flush()

        all_findings: list[RuleFinding] = []
        has_manager_approval = bool(
            manager_approval_evidence and str(manager_approval_evidence).strip()
        )

        # R008: Official business purpose check (claim-level)
        if "R008" in rules:
            all_findings.append(
                check_official_business(rules["R008"], is_official_business, business_purpose)
            )

        if not bill_items:
            r006 = rules.get("R006")
            all_findings.append(
                RuleFinding(
                    rule_number="R006",
                    status="NEEDS_MORE_INFO",
                    priority=r006.priority if r006 else 15,
                    reason="No bill details provided for this claim under R006.",
                )
            )

        evaluated_categories: list[str] = []
        requires_approval_triggered = explicit_prior_approval_req

        for raw_bill in bill_items:
            if not isinstance(raw_bill, dict):
                r006 = rules.get("R006")
                all_findings.append(
                    RuleFinding(
                        rule_number="R006",
                        status="NEEDS_MORE_INFO",
                        priority=r006.priority if r006 else 15,
                        reason="Malformed bill entry: expected JSON object.",
                    )
                )
                continue

            bill_errors = list(claim_errors)
            vendor = (
                str(raw_bill["vendor"]).strip()
                if raw_bill.get("vendor") is not None and str(raw_bill["vendor"]).strip()
                else None
            )
            bill_number = (
                str(raw_bill["bill_number"]).strip()
                if raw_bill.get("bill_number") is not None and str(raw_bill["bill_number"]).strip()
                else None
            )
            raw_date_val = (
                raw_bill.get("expense_date")
                if raw_bill.get("expense_date") is not None
                else raw_bill.get("date")
            )
            expense_date = _parse_date(raw_date_val, "expense_date", bill_errors)
            amount = _parse_decimal(raw_bill.get("amount"), "amount", bill_errors)
            raw_cat = raw_bill.get("category") or raw_claim_category
            category = normalize_category(raw_cat)
            if category:
                evaluated_categories.append(category)

            gst_number = (
                str(raw_bill["gst_number"]).strip()
                if raw_bill.get("gst_number") is not None and str(raw_bill["gst_number"]).strip()
                else None
            )
            receipt_available = _parse_bool(raw_bill.get("receipt_available"))
            receipt_clarity = (
                str(raw_bill["receipt_clarity"]).strip()
                if raw_bill.get("receipt_clarity") is not None
                else None
            )
            cab_trip_time = _parse_time(raw_bill.get("cab_trip_time"), "cab_trip_time", bill_errors)
            is_airport_trip = _parse_bool(raw_bill.get("is_airport_trip"))
            contains_alcohol = _parse_bool(raw_bill.get("contains_alcohol"))

            hotel_nights = _parse_positive_int(
                raw_bill.get("hotel_nights"), "hotel_nights", bill_errors
            )
            if hotel_nights is None and raw_bill.get("check_in_date") and raw_bill.get("check_out_date"):
                check_in = _parse_date(raw_bill.get("check_in_date"), "check_in_date", bill_errors)
                check_out = _parse_date(raw_bill.get("check_out_date"), "check_out_date", bill_errors)
                if check_in and check_out and check_out > check_in:
                    hotel_nights = (check_out - check_in).days

            # Insert bill using a nested SAVEPOINT so database-level duplicate violation
            # (uq_bills_duplicate_identity) is caught gracefully without aborting the
            # outer transaction that records the REJECT decision + audit log.
            duplicate_detected = False
            bill_row = Bill(
                claim_id=claim_id,
                vendor=vendor,
                bill_number=bill_number,
                expense_date=expense_date,
                amount=amount,
                category=category,
                gst_number=gst_number,
                receipt_available=receipt_available,
                receipt_clarity=receipt_clarity.lower() if receipt_clarity else None,
                cab_trip_time=cab_trip_time,
                is_airport_trip=is_airport_trip,
                contains_alcohol=contains_alcohol,
                hotel_nights=hotel_nights,
                raw_bill_json=raw_bill,
            )
            try:
                with session.begin_nested():
                    session.add(bill_row)
                    session.flush()
            except IntegrityError as exc:
                if _is_unique_violation(exc):
                    duplicate_detected = True
                    logger.info("Database unique constraint flagged duplicate bill for claim %s", claim_id)
                else:
                    raise

            # R005: Duplicate Bill Check
            if "R005" in rules:
                r005 = rules["R005"]
                if duplicate_detected or (
                    check_duplicate_bill_sql(
                        session=session,
                        vendor=vendor,
                        bill_number=bill_number,
                        expense_date=expense_date,
                        amount=amount,
                        exclude_claim_id=claim_id,
                    )
                    is not None
                ):
                    all_findings.append(
                        RuleFinding(
                            rule_number="R005",
                            status="REJECT",
                            priority=r005.priority,
                            reason=(
                                f"Duplicate bill detected for vendor '{vendor}', bill_number '{bill_number}', "
                                f"date {expense_date}, amount INR {amount} under R005."
                            ),
                            details={
                                "vendor": vendor,
                                "bill_number": bill_number,
                                "expense_date": str(expense_date) if expense_date else None,
                                "amount": str(amount) if amount is not None else None,
                            },
                        )
                    )
                else:
                    all_findings.append(
                        RuleFinding(
                            rule_number="R005",
                            status="PASS",
                            priority=r005.priority,
                            reason="No duplicate bill conflict found under R005.",
                        )
                    )

            # R006: Missing / Unclear Documents
            if "R006" in rules:
                all_findings.append(
                    check_missing_documents(
                        rule=rules["R006"],
                        vendor=vendor,
                        expense_date=expense_date,
                        amount=amount,
                        category=category,
                        receipt_available=receipt_available,
                        receipt_clarity=receipt_clarity,
                        malformed_errors=bill_errors,
                    )
                )

            # R007: GST Recording (never rejects on missing GST)
            if "R007" in rules:
                all_findings.append(check_gst_record(rules["R007"], gst_number))

            # R009: Travel Dates
            if "R009" in rules:
                all_findings.append(
                    check_travel_dates(rules["R009"], travel_start, travel_end, expense_date)
                )

            # Category-specific rules (R001 - R004)
            if category == "meal" and "R001" in rules:
                meal_finding, needs_approval = check_meal_policy(
                    session=session,
                    rule=rules["R001"],
                    employee_id=employee_id,
                    claim_id=claim_id,
                    expense_date=expense_date,
                    amount=amount,
                    contains_alcohol=contains_alcohol,
                    has_manager_approval=has_manager_approval,
                )
                all_findings.append(meal_finding)
                requires_approval_triggered = requires_approval_triggered or needs_approval

            elif category == "cab" and "R002" in rules:
                all_findings.append(
                    check_cab_policy(
                        rule=rules["R002"],
                        cab_trip_time=cab_trip_time,
                        is_airport_trip=is_airport_trip,
                    )
                )

            elif category == "hotel" and "R003" in rules:
                hotel_finding, needs_approval = check_hotel_policy(
                    rule=rules["R003"],
                    amount=amount,
                    hotel_nights=hotel_nights,
                    has_manager_approval=has_manager_approval,
                )
                all_findings.append(hotel_finding)
                requires_approval_triggered = requires_approval_triggered or needs_approval

            elif category == "train" and "R004" in rules:
                all_findings.append(
                    check_train_transport_policy(
                        rule=rules["R004"],
                        receipt_available=receipt_available,
                        receipt_clarity=receipt_clarity,
                    )
                )

            # Extensible rules (e.g., R011, R012, R013) once finalized & activated in DB
            for rule_num, rule_def in rules.items():
                if rule_num in BASELINE_RULE_NUMBERS:
                    continue
                ext_finding = check_extensible_rule(
                    rule=rule_def,
                    expense_date=expense_date,
                    amount=amount,
                    category=category,
                    weekend_manager_note=weekend_manager_note,
                    manager_approval_evidence=manager_approval_evidence,
                )
                if ext_finding is not None:
                    all_findings.append(ext_finding)

        # R010: Manager approval enforcement
        if "R010" in rules:
            all_findings.append(
                check_manager_approval(
                    rule=rules["R010"],
                    requires_prior_approval=requires_approval_triggered,
                    manager_approval_evidence=manager_approval_evidence,
                )
            )

        decision_status, primary_rule, reason, violated_rules = self._resolve_decision(
            findings=all_findings,
            evaluated_categories=evaluated_categories,
            rules=rules,
        )

        # Persist Decision and AuditLog atomically within the same transaction
        decision_row = Decision(
            claim_id=claim_id,
            decision=decision_status,
            primary_rule_number=primary_rule,
            reason=reason,
            violated_rules=violated_rules,
        )
        session.add(decision_row)
        session.flush()

        if self.before_audit_insert_hook is not None:
            self.before_audit_insert_hook(session, decision_row)

        audit_row = AuditLog(
            claim_id=claim_id,
            decision_id=decision_row.decision_id,
            decision=decision_status,
            rule_number=primary_rule,
            reason=reason,
            details={
                "employee_id": employee_id,
                "categories": evaluated_categories,
                "violated_rules": violated_rules,
                "all_rule_outcomes": [f.to_dict() for f in all_findings],
            },
            actor=actor,
        )
        session.add(audit_row)
        session.flush()

        return {
            "claim_id": claim_id,
            "decision": decision_status,
            "rule_number": primary_rule,
            "reason": reason,
            "violated_rules": violated_rules,
            "decision_id": decision_row.decision_id,
            "audit_id": audit_row.audit_id,
        }

    @staticmethod
    def _resolve_decision(
        findings: list[RuleFinding],
        evaluated_categories: list[str],
        rules: dict[str, RuleDefinition],
    ) -> tuple[str, str, str, list[dict[str, Any]]]:
        """Resolve final decision status and primary rule using deterministic precedence."""
        rejects = sorted(
            [f for f in findings if f.status == "REJECT"],
            key=lambda f: (f.priority, f.rule_number),
        )
        needs_info = sorted(
            [f for f in findings if f.status == "NEEDS_MORE_INFO"],
            key=lambda f: (f.priority, f.rule_number),
        )
        violated_rules = [f.to_dict() for f in rejects + needs_info]

        if rejects:
            primary = rejects[0]
            if len(rejects) > 1:
                extra_rules = ", ".join(r.rule_number for r in rejects[1:])
                reason = f"{primary.reason} (Additional violations: {extra_rules})"
            else:
                reason = primary.reason
            return "REJECT", primary.rule_number, reason, violated_rules

        if needs_info:
            primary = needs_info[0]
            if len(needs_info) > 1:
                extra_rules = ", ".join(r.rule_number for r in needs_info[1:])
                reason = f"{primary.reason} (Additional missing details: {extra_rules})"
            else:
                reason = primary.reason
            return "NEEDS_MORE_INFO", primary.rule_number, reason, violated_rules

        # All checks passed -> APPROVE using the primary category rule when available
        category_rule_map = {
            "meal": "R001",
            "cab": "R002",
            "hotel": "R003",
            "train": "R004",
        }
        primary_rule = "R008"
        for cat in evaluated_categories:
            mapped = category_rule_map.get(cat)
            if mapped and mapped in rules:
                primary_rule = mapped
                break

        passing_primary = next(
            (f for f in findings if f.rule_number == primary_rule and f.status == "PASS"),
            None,
        )
        reason = (
            passing_primary.reason
            if passing_primary
            else f"All applicable policy rules satisfied under {primary_rule}."
        )
        return "APPROVE", primary_rule, reason, []
