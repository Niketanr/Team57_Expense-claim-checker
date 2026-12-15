"""Integration adapter connecting Member 2 analysis to Member 3 decisions."""

import sys
from pathlib import Path
from datetime import date


# Make Member 3 modules importable from the project root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
MEMBER3_DIR = PROJECT_ROOT / "member3"

if str(MEMBER3_DIR) not in sys.path:
    sys.path.insert(0, str(MEMBER3_DIR))

from claimcheck.llm import LLMClient
from claimcheck.models import ClaimForm
from claimcheck.pipeline import analyse_claim
from claimcheck.retrieve import RuleRetriever, load_policy

from engine.decision_engine import DecisionEngine


# Initialize reusable components.
_llm = None
_retriever = None
_decision_engine = None


def get_components():
    """Initialize and reuse the LLM, retriever and decision engine."""
    global _llm, _retriever, _decision_engine

    if _retriever is None:
        _llm = LLMClient.from_env()
        _retriever = RuleRetriever(load_policy(), llm=_llm)

    if _decision_engine is None:
        _decision_engine = DecisionEngine()

    return _llm, _retriever, _decision_engine


def parse_date(value):
    """Convert an optional date string into a Python date."""
    if not value:
        return None

    if isinstance(value, date):
        return value

    return date.fromisoformat(str(value)[:10])


def process_claim(payload: dict) -> dict:
    """
    Complete claim processing:
    1. Member 2 extracts bill information and retrieves policy rules.
    2. Member 2 identifies evidence and findings.
    3. Member 3 applies deterministic rules and persists the decision.
    """

    llm, retriever, decision_engine = get_components()

    bill_text = payload.get("bill_text", "")

    # Build Member 2 claim form.
    form = ClaimForm(
        claim_id=payload["claim_id"],
        employee_id=payload["employee_id"],
        grade=payload.get("employee_grade") or None,
        trip_purpose=payload.get("trip_purpose", ""),
        travel_start=parse_date(payload.get("travel_start_date")),
        travel_end=parse_date(payload.get("travel_end_date")),
        manager_note=payload.get("manager_note", ""),
    )

    # Member 2: extraction, policy retrieval and text analysis.
    analysis = analyse_claim(
        form=form,
        bill_text=bill_text,
        llm=llm,
        retriever=retriever,
    )

    bill = analysis.bill
    findings = analysis.findings

    # Only pass approval evidence when Member 2 actually identifies it.
    manager_evidence = (
        form.manager_note
        if findings.approval_evidence and form.manager_note.strip()
        else None
    )

    # Convert Member 2's business-purpose finding into Member 3's input.
    official_business = None
    if findings.business_purpose == "official":
        official_business = True
    elif findings.business_purpose == "personal":
        official_business = False

    # Map extracted bill fields to Member 3's expected structure.
    claim_data = {
        "claim_id": form.claim_id,
        "employee_id": form.employee_id,
        "travel_start_date": (
            form.travel_start.isoformat() if form.travel_start else None
        ),
        "travel_end_date": (
            form.travel_end.isoformat() if form.travel_end else None
        ),
        "business_purpose": form.trip_purpose,
        "is_official_business": official_business,
        "manager_approval_evidence": manager_evidence,
        "weekend_manager_note": form.manager_note or None,
    }

    bill_data = {
        "vendor": bill.vendor,
        "bill_number": bill.bill_number,
        "expense_date": bill.date,
        "amount": (
            str(bill.amount) if bill.amount is not None else None
        ),
        "category": bill.category,
        "gst_number": bill.gst_number,
        "receipt_available": bool(bill_text.strip()),
        "receipt_clarity": (
            "unclear" if "unclear_total" in bill.issues else "clear"
        ) if bill_text.strip() else None,
        "cab_trip_time": bill.time,
        "is_airport_trip": findings.airport_trip,
        "contains_alcohol": findings.has_alcohol,
        "hotel_nights": bill.nights,
    }

    # Member 3: deterministic policy decision + database persistence.
    decision = decision_engine.evaluate_claim(
        claim_data=claim_data,
        bill_data=bill_data,
        actor="integrated_api",
    )

    return {
        "claim_id": analysis.claim_id,
        "employee_id": analysis.employee_id,
        "extracted_bill": bill.model_dump(mode="json"),
        "retrieved_rules": [
            {
                "rule_no": rule.rule_no,
                "title": rule.title,
                "text": rule.text,
            }
            for rule in analysis.rules
        ],
        "findings": findings.model_dump(mode="json"),
        "decision": decision,
        "pipeline": {
            "member2": "completed",
            "member3": "completed",
            "llm_enabled": llm is not None,
        },
    }