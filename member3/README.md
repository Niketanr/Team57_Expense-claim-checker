# Expense Claim Checker — Member 3 (Database & Decision Engine)

## 1. Project Overview

The **AI-based Expense Claim Checker** automates reimbursement validation for employee expense claims. The system splits responsibilities across three modules:

- **Member 1**: Ingestion / UI / document input handling.
- **Member 2**: LLM/OCR bill extraction producing structured JSON.
- **Member 3 (This Module)**: PostgreSQL 16 database design, SQL policy aggregations, duplicate bill enforcement, deterministic Python Decision Engine, atomic audit logging, 50,000-record synthetic dataset benchmarking, and query-plan optimization.

---

## 2. Member 3 Responsibilities

- Design a normalized PostgreSQL 16 schema (`claims`, `bills`, `rules`, `decisions`, `audit_logs`) using `NUMERIC` for monetary values and strict `CHECK`/`UNIQUE`/`FOREIGN KEY` constraints.
- Seed baseline reimbursement policies (`R001`–`R010`) and keep `R011`–`R013` extensible via database configuration without enforcing unapproved draft rules.
- Implement a modular Decision Engine (`engine/decision_engine.py` + `engine/policy_checks.py`) independent of Member 1 & Member 2 internals.
- Calculate daily meal caps in PostgreSQL using SQL `GROUP BY` across all bills and claims for an employee on a given date.
- Enforce database-level duplicate bill detection via a composite partial unique index (`uq_bills_duplicate_identity`).
- Persist decisions and audit logs atomically inside a single SQLAlchemy transaction.
- Benchmark database indexing using 50,000 reproducible synthetic historical records and `EXPLAIN ANALYZE`.
- Verify all 20+ policy, database, and transaction scenarios with `pytest`.

---

## 3. Architecture Explanation

```
  Member 2 Extracted JSON / Claim Form JSON
                     │
                     ▼
        ┌─────────────────────────┐
        │   DecisionEngine        │  (engine/decision_engine.py)
        │   - Input sanitization  │
        │   - Single SQLAlchemy   │
        │     transaction         │
        └────────────┬────────────┘
                     │
       ┌─────────────┼─────────────┐
       ▼             ▼             ▼
  Savepoint     Policy Checks   Load Active &
  Bill Insert   (policy_checks) Finalized Rules
  (R005 Index)  (R001 SQL Cap)  (PostgreSQL rules)
       │             │             │
       └─────────────┼─────────────┘
                     ▼
        ┌─────────────────────────┐
        │ Atomic Commit / Rollback│
        │  - decisions table      │
        │  - audit_logs table     │
        └─────────────────────────┘
```

---

## 4. Database Schema and Relationships

Implemented in [`database/schema.sql`](database/schema.sql):

1. **`claims`** (`claim_id` PK): Employee ID, business purpose, `is_official_business`, `travel_start_date`, `travel_end_date`, `submission_date`, `manager_approval_evidence`, `weekend_manager_note`, `expense_category`, `raw_claim_json`, `created_at`, `updated_at`.
2. **`bills`** (`bill_id` PK, `claim_id` FK -> `claims.claim_id`): Vendor, `bill_number`, `expense_date`, `amount` (`NUMERIC(12,2)`), `category`, `gst_number`, `receipt_available`, `receipt_clarity`, `cab_trip_time`, `is_airport_trip`, `contains_alcohol`, `hotel_nights`, `raw_bill_json`, `created_at`, `updated_at`.
3. **`rules`** (`rule_number` PK): Policy name, category, description, `max_amount` (`NUMERIC(12,2)`), `time_threshold` (`TIME`), `requires_approval_above_limit`, `is_active`, `is_finalized`, `priority`, `config` (`JSONB`).
4. **`decisions`** (`decision_id` PK, `claim_id` FK -> `claims.claim_id`, `primary_rule_number` FK -> `rules.rule_number`): `decision` (`APPROVE` | `REJECT` | `NEEDS_MORE_INFO`), `reason`, `violated_rules` (`JSONB`), `evaluated_at`.
5. **`audit_logs`** (`audit_id` PK, `claim_id` FK -> `claims.claim_id`, `decision_id` FK -> `decisions.decision_id`, `rule_number` FK -> `rules.rule_number`): Full immutable audit trail (`decision`, `reason`, `details` JSONB, `actor`, `logged_at`).

**Logically Separate Performance Tables**: `historical_claims` and `historical_bills` store the 50,000 synthetic records separately so benchmark data never contaminates active daily meal cap calculations or live duplicate checks.

---

## 5. Explanation of All Policy Rules

Seeded in [`database/seed_rules.sql`](database/seed_rules.sql):

| Rule | Policy | Key Logic & Configurable DB Fields |
|------|--------|------------------------------------|
| **R001** | Meals | `max_amount = 800.00` INR/employee/day across all non-rejected claims (calculated via SQL `GROUP BY`). Above cap requires manager approval (`NEEDS_MORE_INFO` if missing). Alcohol (`contains_alcohol=true`) is always `REJECT`. |
| **R002** | Cabs | `time_threshold = 21:00:00`. Approved if `cab_trip_time >= 21:00` OR `is_airport_trip = true`. Rejected if before 9 PM without airport travel. `NEEDS_MORE_INFO` if time/airport info is missing. |
| **R003** | Hotels | `max_amount = 4000.00` INR/night (`amount / hotel_nights`). Exceeding cap requires prior manager approval (`NEEDS_MORE_INFO` if missing). |
| **R004** | Train / Public Transport | Official business travel by train, metro, bus, or public transport is `APPROVE` when supported by a valid ticket/receipt. |
| **R005** | Duplicate Bills | Enforced via PostgreSQL composite partial unique index `uq_bills_duplicate_identity` on `(LOWER(TRIM(vendor)), LOWER(TRIM(bill_number)), expense_date, amount)`. Missing `bill_number` rows are excluded from uniqueness so unrelated receipts are never falsely flagged. |
| **R006** | Missing Documents | Missing receipt (`receipt_available=false`), unclear/blurry receipt (`receipt_clarity`), or missing/malformed required bill fields -> `NEEDS_MORE_INFO`. |
| **R007** | GST / Invoice | Records `gst_number` when available; missing GST (`null`) never causes rejection. |
| **R008** | Business Purpose | Expenses must be official business. `is_official_business=false` -> `REJECT`; missing purpose -> `NEEDS_MORE_INFO`. |
| **R009** | Travel Dates | `expense_date` must fall between `travel_start_date` and `travel_end_date`; out-of-window -> `REJECT`. |
| **R010** | Manager Approval | Any rule/claim requiring prior approval cannot be approved without `manager_approval_evidence` -> `NEEDS_MORE_INFO`. |
| **R011–R013** | Extensible Organizer Slots *(Pending Confirmation)* | Seeded with `is_active = FALSE` and `is_finalized = FALSE`. **Not enforced** until confirmed by the team/organizers and enabled in the `rules` table (e.g., `R011` weekend manager note check). |

---

## 6. Decision Engine Workflow & Rule Precedence

1. **Input Parsing**: Accepts either `(claim_data, bill_data)` or a unified common JSON payload. Safely validates dates, times, and `Decimal` amounts without floating-point rounding.
2. **Dynamic Rule Loading**: Queries `rules WHERE is_active = TRUE AND is_finalized = TRUE ORDER BY priority ASC`.
3. **Deterministic Precedence**:
   - **Priority 1 — Confirmed `REJECT`** (ordered by `priority`): `R005` (10) -> `R008` (12) -> `R001` alcohol (20) -> `R009` travel dates (25) -> `R002` pre-9 PM non-airport cab (30). Confirmed disqualifiers are never masked as `NEEDS_MORE_INFO`.
   - **Priority 2 — `NEEDS_MORE_INFO`** (ordered by `priority`): `R006` missing/unclear evidence (15) -> `R001`/`R003` limit exceeded without approval (20/30) -> `R010` missing approval evidence (35) -> finalized `R011` (38). Missing evidence is never mistaken for a confirmed rejection.
   - **Priority 3 — `APPROVE`**: Returned when zero violations or missing-evidence findings exist.
4. **Multi-Violation Recording**: Every triggered rule is stored in `decisions.violated_rules` and `audit_logs.details`, while `rule_number` reports the highest-precedence primary rule.

### Example Input JSON (Common Format + Claim Metadata)

```json
{
  "claim_id": "C001",
  "employee_id": "E01",
  "business_purpose": "Client workshop in Bengaluru",
  "is_official_business": true,
  "travel_start_date": "2026-01-09",
  "travel_end_date": "2026-01-11",
  "vendor": "Hotel Sunrise",
  "bill_number": "B123",
  "date": "2026-01-10",
  "amount": 3500,
  "category": "hotel",
  "gst_number": null
}
```

### Example Output JSON

```json
{
  "claim_id": "C001",
  "decision": "APPROVE",
  "rule_number": "R003",
  "reason": "Hotel rate of INR 3500.00/night (1 night(s)) is within the INR 4000.00/night limit under R003.",
  "violated_rules": [],
  "decision_id": 1,
  "audit_id": 1
}
```

---

## 7. SQL-Based Daily Meal Cap

In [`engine/policy_checks.py`](engine/policy_checks.py), `calculate_daily_meal_total_sql` computes the cumulative daily meal expenditure directly inside PostgreSQL using `GROUP BY`:

```sql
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
          SELECT 1 FROM decisions d
          WHERE d.claim_id = c.claim_id AND d.decision = 'REJECT'
      )
  )
GROUP BY c.employee_id, b.expense_date;
```

This accurately aggregates multiple meal bills across multiple claims on the same date while excluding previously rejected claims.

---

## 8. Duplicate Bill Handling

`uq_bills_duplicate_identity` enforces composite uniqueness on `(LOWER(TRIM(vendor)), LOWER(TRIM(bill_number)), expense_date, amount)` only when all four fields are non-null and non-empty. Inside `DecisionEngine`, the `bills` insert executes inside a `SAVEPOINT` (`session.begin_nested()`). When PostgreSQL raises `UniqueViolation` (`SQLSTATE 23505`), only the savepoint rolls back, allowing the engine to record `REJECT` (`R005`) in `decisions` and `audit_logs` within the same outer transaction.

---

## 9. Audit Transaction Explanation

`DecisionEngine.evaluate_claim` wraps claim persistence, bill insertion, `Decision` creation, and `AuditLog` creation inside a single `with session.begin():` transaction. If inserting into `audit_logs` fails for any reason, SQLAlchemy rolls back the entire transaction so no orphaned `decisions` row is ever committed without its audit trail.

---

## 10. 50,000-Record Generation Instructions

Run from `member3/`:

```powershell
python performance/generate_history.py
```

Uses `RANDOM_SEED = 42` and `psycopg2.extras.execute_values` (batch size 5,000) to deterministically populate `historical_claims` (50,000 rows) and `historical_bills` (50,000 rows).

---

## 11. Indexing and Query-Plan Comparison

Scripts in `performance/`:
- [`performance/before_indexing.sql`](performance/before_indexing.sql)
- [`performance/indexes.sql`](performance/indexes.sql)
- [`performance/after_indexing.sql`](performance/after_indexing.sql)
- [`performance/query_plans.sql`](performance/query_plans.sql)

*(Measured `EXPLAIN ANALYZE` results will be recorded here once executed against PostgreSQL 16.)*

---

## 12. Testing Instructions

```powershell
cd member3
.\.venv\Scripts\Activate.ps1
pytest -v
```

Tests automatically provision and reset an isolated `expense_checker_test` database so live/production data in `expense_checker` is never modified.

---

## 13. Setup and Execution Commands

```powershell
cd member3
Copy-Item .env.example .env
# Edit .env with your local PostgreSQL credentials

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

docker compose up -d
python -c "from database.db_connection import init_database; init_database()"
pytest -v
```

---

## 14. Known Limitations & Unresolved Policy Decisions

- **R011–R013 Pending Team Confirmation**: `R011` (Weekend Manager Note) and slots `R012`–`R013` are stored in `rules` with `is_active = FALSE, is_finalized = FALSE` and are not enforced until finalized by the hackathon organizers.
- **Same-Day Multi-Claim Evaluation Order**: Claims are evaluated sequentially in arrival order; an earlier approved claim on the same day remains approved while the subsequent claim that pushes the cumulative daily meal total above INR 800 triggers `NEEDS_MORE_INFO` unless manager approval evidence is provided.
- **Hotel Duration Fallback**: If neither `hotel_nights` nor `check_in_date`/`check_out_date` is provided in extracted bill JSON, the engine conservatively assumes `1` night.

---

## 15. Future Integration with Member 1 & Member 2

Member 2's OCR/LLM pipeline only needs to pass extracted bill JSON (alongside Member 1's claim-form metadata) to:

```python
from engine.decision_engine import DecisionEngine

engine = DecisionEngine()
result = engine.evaluate_claim(claim_json, bill_json)
```

No schema or engine changes are required when connecting upstream extraction or UI layers.
