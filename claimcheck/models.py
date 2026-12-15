"""Data shapes shared between extraction, retrieval and the decision engine."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["meal", "cab", "hotel", "train", "other"]


class ClaimForm(BaseModel):
    """What the employee typed in, as opposed to what the bill says."""

    claim_id: str = Field(min_length=1)
    employee_id: str = Field(min_length=1)
    grade: str | None = None
    trip_purpose: str = ""
    travel_start: date | None = None
    travel_end: date | None = None
    manager_note: str = ""


class ExtractedBill(BaseModel):
    """One bill. A field that is missing or unreadable is None, never a guess."""

    vendor: str | None = None
    bill_number: str | None = None
    date: str | None = None  # ISO, YYYY-MM-DD
    time: str | None = None  # 24-hour HH:MM, needed for the 9 PM cab rule
    amount: float | None = None
    category: Category | None = None
    gst_number: str | None = None
    nights: int | None = None  # hotels only, needed for the per-night limit
    issues: list[str] = []  # for example "missing_bill_number", "unclear_total"
    method: Literal["llm", "regex"] = "regex"


class Rule(BaseModel):
    rule_no: int
    title: str
    text: str


class TextFindings(BaseModel):
    """Answers that need reading. None means it does not apply or is unclear."""

    airport_trip: bool | None = None
    has_alcohol: bool = False
    approval_evidence: bool = False
    business_purpose: Literal["official", "personal", "unclear"] = "unclear"
    method: Literal["llm", "keywords"] = "keywords"


class ClaimAnalysis(BaseModel):
    """Everything the decision engine needs from this part of the system."""

    claim_id: str
    employee_id: str
    bill: ExtractedBill
    rules: list[Rule]
    findings: TextFindings
