"""FastAPI application for the integrated Expense Claim Checker."""

from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.integration import process_claim

app = FastAPI(
    title="Expense Claim Checker API",
    version="1.0.0",
)


class ClaimInput(BaseModel):
    claim_id: str = Field(min_length=1)
    employee_id: str = Field(min_length=1)

    employee_grade: str = ""
    trip_purpose: str = ""
    travel_start_date: str = ""
    travel_end_date: str = ""

    # Bill text extracted from the uploaded receipt.
    bill_text: str = ""

    # Actual manager note or approval evidence.
    manager_note: str = ""

    # Optional supporting information.
    category: str = ""
    vendor: str = ""
    bill_number: str = ""
    expense_date: str = ""
    amount: float | None = Field(default=None, ge=0)
    currency: str = "INR"

    receipt_present: bool = True
    receipt_readable: bool = True
    gst_number: str = ""

    is_alcohol: bool = False
    is_airport_trip: bool | None = None
    trip_time: str = "18:00"

    business_purpose: bool | None = None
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
    return {
        "service": "expense-claim-checker",
        "version": app.version,
        "policy_version": "1.0",
    }


@app.post("/claims/submit")
def submit_claim(claim: ClaimInput):
    try:
        result = process_claim(claim.model_dump())

        return {
            **result,
            "policy_version": "1.0",
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        }

    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=str(error),
        ) from error

    except Exception as error:
        # Log the actual error in the server terminal.
        print(f"Claim processing failed: {type(error).__name__}: {error}")

        raise HTTPException(
            status_code=500,
            detail="Claim processing failed. Check the API server logs.",
        ) from error