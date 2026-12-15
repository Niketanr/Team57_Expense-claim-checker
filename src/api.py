"""FastAPI endpoints for the Member 1 integration stub."""
from pathlib import Path
import sys
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_rules import evaluate_claim

app = FastAPI(title="Expense Claim Checker API", version="0.1.0")

class ClaimInput(BaseModel):
    claim_id: str
    employee_id: str = ""
    employee_grade: str = ""
    trip_purpose: str = ""
    travel_start_date: str = ""
    travel_end_date: str = ""
    expense_date: str = ""
    category: str
    vendor: str = ""
    bill_number: str = ""
    amount: float = Field(ge=0)
    currency: str = "INR"
    receipt_present: bool = True
    receipt_readable: bool = True
    gst_number: str = ""
    is_alcohol: bool = False
    is_airport_trip: bool = False
    trip_time: str = "18:00"
    business_purpose: bool = True
    manager_approval: bool = False
    approval_reference: str = ""
    is_personal: bool = False
    is_duplicate: bool = False
    notes: str = ""

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/version")
def version():
    return {"service": "expense-claim-checker", "version": app.version, "policy_version": "1.0"}

@app.post("/claims/submit")
def submit_claim(claim: ClaimInput):
    data = claim.model_dump()
    decision = evaluate_claim(data)
    return {
        "claim_id": claim.claim_id,
        **decision,
        "policy_version": "1.0",
        "evaluated_at": datetime.now(timezone.utc).isoformat()
    }
