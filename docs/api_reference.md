# API Reference — Expense Claim Checker

The FastAPI service is defined in [`src/api.py`](../src/api.py) and delegates claim evaluation to [`src/integration.py`](../src/integration.py).

**Base URL (Local Development)**: `http://127.0.0.1:8000`  
**Interactive OpenAPI Docs**: `http://127.0.0.1:8000/docs`

---

## 1. Endpoints Summary

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Service health check |
| `GET` | `/version` | Service metadata and policy version |
| `POST` | `/claims/submit` | Extract bill text, retrieve policy rules, evaluate claim, and persist decision + audit log in PostgreSQL |

---

## 2. Endpoint Details

### 2.1 `GET /health`

Returns service liveness status.

**Response (`200 OK`)**:

```json
{
  "status": "ok"
}
```

---

### 2.2 `GET /version`

Returns the application name, FastAPI app version, and policy version.

**Response (`200 OK`)**:

```json
{
  "service": "expense-claim-checker",
  "version": "1.0.0",
  "policy_version": "1.0"
}
```

---

### 2.3 `POST /claims/submit`

Runs the integrated Member 2 -> Member 3 pipeline for a single expense claim.

#### Request Schema (`ClaimInput`, Pydantic)

| Field | Type | Required | Default / Validation | Used by `src/integration.py`? |
|---|---|---|---|---|
| `claim_id` | `string` | Yes | `min_length=1` | Yes |
| `employee_id` | `string` | Yes | `min_length=1` | Yes |
| `employee_grade` | `string` | No | `""` | Yes (`ClaimForm.grade`) |
| `trip_purpose` | `string` | No | `""` | Yes (`ClaimForm.trip_purpose`) |
| `travel_start_date` | `string` | No | `""` (`YYYY-MM-DD`) | Yes (`ClaimForm.travel_start`) |
| `travel_end_date` | `string` | No | `""` (`YYYY-MM-DD`) | Yes (`ClaimForm.travel_end`) |
| `bill_text` | `string` | No | `""` | Yes (input to Member 2 extraction & text checks) |
| `manager_note` | `string` | No | `""` | Yes (`ClaimForm.manager_note`, `weekend_manager_note`) |
| `category`, `vendor`, `bill_number`, `expense_date`, `amount`, `currency`, `receipt_present`, `receipt_readable`, `gst_number`, `is_alcohol`, `is_airport_trip`, `trip_time`, `business_purpose`, `manager_approval`, `approval_reference`, `is_personal`, `is_duplicate`, `notes` | various | No | Schema compatibility defaults (`amount >= 0` when provided) | **No** — accepted by `ClaimInput` for schema compatibility, but `process_claim()` derives bill and evidence fields from `bill_text`, `trip_purpose`, and `manager_note` via Member 2 (`analyse_claim`). |

> [!NOTE]
> `parse_date()` in `src/integration.py` calls `date.fromisoformat(str(value)[:10])`. Invalid non-empty date strings in `travel_start_date` or `travel_end_date` raise `ValueError`, which `submit_claim()` maps to HTTP `422`.

#### Example Request

```json
{
  "claim_id": "INT-TEST-001",
  "employee_id": "TEST-EMP-001",
  "employee_grade": "G5",
  "trip_purpose": "Official client meeting",
  "travel_start_date": "2026-12-14",
  "travel_end_date": "2026-12-16",
  "bill_text": "ABC Restaurant\nGSTIN: 33ABCDE1234F1Z5\nBill No: INV20261215\nDate: 15-12-2026\nLunch Meal\nTotal Amount: Rs. 650.00",
  "manager_note": "",
  "currency": "INR"
}
```

#### Example Success Response (`200 OK`)

Actual top-level keys returned by `src/api.py` and `src/integration.py`:

```json
{
  "claim_id": "INT-TEST-001",
  "employee_id": "TEST-EMP-001",
  "extracted_bill": {
    "vendor": "ABC Restaurant",
    "bill_number": "INV20261215",
    "date": "2026-12-15",
    "time": null,
    "amount": 650.0,
    "category": "meal",
    "gst_number": "33ABCDE1234F1Z5",
    "nights": null,
    "issues": [],
    "method": "regex"
  },
  "retrieved_rules": [
    {
      "rule_no": 1,
      "title": "Meals",
      "text": "Maximum ₹800 per day. Expenses above this require manager approval. Alcohol is not reimbursable."
    },
    {
      "rule_no": 8,
      "title": "Business Purpose",
      "text": "Expenses must be related to official business."
    }
  ],
  "findings": {
    "airport_trip": null,
    "has_alcohol": false,
    "approval_evidence": false,
    "business_purpose": "official",
    "method": "keywords"
  },
  "decision": {
    "claim_id": "INT-TEST-001",
    "decision": "APPROVE",
    "rule_number": "R001",
    "reason": "Combined daily meal total (INR 650.00 across 1 bill(s)) is within the INR 800.00 limit under R001.",
    "violated_rules": [],
    "decision_id": 1,
    "audit_id": 1
  },
  "pipeline": {
    "member2": "completed",
    "member3": "completed",
    "llm_enabled": false
  },
  "policy_version": "1.0",
  "evaluated_at": "2026-12-15T09:20:00+00:00"
}
```

---

## 3. Input Validation & Error Responses

- **`422 Unprocessable Entity`**:
  - Triggered automatically by FastAPI/Pydantic when `claim_id` or `employee_id` is empty/missing or `amount < 0`.
  - Triggered explicitly by `except ValueError` in `submit_claim()` (e.g., invalid ISO date string in `travel_start_date` or `travel_end_date`), returning `{"detail": "<error message>"}`.
- **`500 Internal Server Error`**:
  - Triggered by `except Exception` in `submit_claim()` (for example, if PostgreSQL is unreachable or uninitialized), logging the exception server-side and returning:

```json
{
  "detail": "Claim processing failed. Check the API server logs."
}
```
