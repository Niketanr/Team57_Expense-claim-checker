# Data Model & PostgreSQL Database Design

All relational schemas, constraints, triggers, and baseline seed policies are defined in [`member3/database/schema.sql`](../member3/database/schema.sql) and [`member3/database/seed_rules.sql`](../member3/database/seed_rules.sql), with SQLAlchemy 2.0 ORM mappings in [`member3/database/db_connection.py`](../member3/database/db_connection.py).

---

## 1. Entity-Relationship Diagram

```mermaid
erDiagram
    CLAIMS ||--o{ BILLS : "has"
    CLAIMS ||--o{ DECISIONS : "receives"
    CLAIMS ||--o{ AUDIT_LOGS : "tracked_in"
    RULES ||--o{ DECISIONS : "primary_rule"
    RULES ||--o{ AUDIT_LOGS : "cited_rule"
    DECISIONS ||--o{ AUDIT_LOGS : "audited_by"
    HISTORICAL_CLAIMS ||--o{ HISTORICAL_BILLS : "benchmark_bills"

    CLAIMS {
        varchar(64) claim_id PK
        varchar(64) employee_id
        text business_purpose
        boolean is_official_business
        date travel_start_date
        date travel_end_date
        date submission_date
        text manager_approval_evidence
        text weekend_manager_note
        varchar(50) expense_category
        jsonb raw_claim_json
        timestamptz created_at
        timestamptz updated_at
    }

    BILLS {
        bigserial bill_id PK
        varchar(64) claim_id FK
        varchar(255) vendor
        varchar(128) bill_number
        date expense_date
        numeric(12_2) amount
        varchar(50) category
        varchar(32) gst_number
        boolean receipt_available
        varchar(32) receipt_clarity
        time cab_trip_time
        boolean is_airport_trip
        boolean contains_alcohol
        integer hotel_nights
        jsonb raw_bill_json
        timestamptz created_at
        timestamptz updated_at
    }

    RULES {
        varchar(16) rule_number PK
        varchar(120) rule_name
        varchar(50) category
        text description
        numeric(12_2) max_amount
        time time_threshold
        boolean requires_approval_above_limit
        boolean is_active
        boolean is_finalized
        integer priority
        jsonb config
        timestamptz created_at
        timestamptz updated_at
    }

    DECISIONS {
        bigserial decision_id PK
        varchar(64) claim_id FK
        varchar(32) decision
        varchar(16) primary_rule_number FK
        text reason
        jsonb violated_rules
        timestamptz evaluated_at
        timestamptz created_at
        timestamptz updated_at
    }

    AUDIT_LOGS {
        bigserial audit_id PK
        varchar(64) claim_id FK
        bigint decision_id FK
        varchar(32) decision
        varchar(16) rule_number FK
        text reason
        jsonb details
        varchar(64) actor
        timestamptz logged_at
    }

    HISTORICAL_CLAIMS {
        varchar(64) claim_id PK
        varchar(64) employee_id
        text business_purpose
        date travel_start_date
        date travel_end_date
        date submission_date
        text manager_approval_evidence
        varchar(50) expense_category
        timestamptz created_at
    }

    HISTORICAL_BILLS {
        bigserial bill_id PK
        varchar(64) claim_id FK
        varchar(255) vendor
        varchar(128) bill_number
        date expense_date
        numeric(12_2) amount
        varchar(50) category
        varchar(32) gst_number
        boolean receipt_available
        time cab_trip_time
        boolean is_airport_trip
        boolean contains_alcohol
        integer hotel_nights
        timestamptz created_at
    }
```

---

## 2. Core Table Specifications

### 2.1 `claims`

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `claim_id` | `VARCHAR(64)` | `PRIMARY KEY`, `CHECK (LENGTH(TRIM(claim_id)) > 0)` | External claim identifier (e.g., `C001`) |
| `employee_id` | `VARCHAR(64)` | `NOT NULL`, `CHECK (LENGTH(TRIM(employee_id)) > 0)` | Employee identifier |
| `business_purpose` | `TEXT` | Nullable | Claimed trip purpose |
| `is_official_business` | `BOOLEAN` | Nullable | `TRUE` official, `FALSE` personal, `NULL` unverified |
| `travel_start_date` | `DATE` | Nullable | Declared trip start |
| `travel_end_date` | `DATE` | Nullable; `CHECK (travel_end_date >= travel_start_date)` | Declared trip end |
| `submission_date` | `DATE` | `NOT NULL DEFAULT CURRENT_DATE` | Claim submission date |
| `manager_approval_evidence` | `TEXT` | Nullable | Approval reference or manager note |
| `weekend_manager_note` | `TEXT` | Nullable | Reserved for `R011` once finalized |
| `expense_category` | `VARCHAR(50)` | Nullable | Normalized claim category |
| `raw_claim_json` | `JSONB` | Nullable | Original claim JSON snapshot |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Auto-updated via `trg_claims_updated_at` |

### 2.2 `bills`

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `bill_id` | `BIGSERIAL` | `PRIMARY KEY` | Surrogate bill ID |
| `claim_id` | `VARCHAR(64)` | `NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE` | Parent claim |
| `vendor` | `VARCHAR(255)` | Nullable | Extracted merchant/vendor |
| `bill_number` | `VARCHAR(128)` | Nullable | Invoice/ticket/folio identifier |
| `expense_date` | `DATE` | Nullable | Bill/journey date |
| `amount` | `NUMERIC(12, 2)` | Nullable; `CHECK (amount IS NULL OR amount >= 0)` | Fixed-point monetary value (never `FLOAT`) |
| `category` | `VARCHAR(50)` | Nullable | `meal`, `cab`, `hotel`, `train`, etc. |
| `gst_number` | `VARCHAR(32)` | Nullable | Recorded when available (`R007`) |
| `receipt_available` | `BOOLEAN` | Nullable | Missing receipt flag (`R006`) |
| `receipt_clarity` | `VARCHAR(32)` | `CHECK (... IN ('clear','unclear','blurry','illegible','missing'))` | Clarity status (`R006`) |
| `cab_trip_time` | `TIME` | Nullable | Pickup/trip time (`R002`) |
| `is_airport_trip` | `BOOLEAN` | Nullable | Airport transfer flag (`R002`) |
| `contains_alcohol` | `BOOLEAN` | Nullable | Alcohol indicator (`R001`) |
| `hotel_nights` | `INTEGER` | Nullable; `CHECK (hotel_nights IS NULL OR hotel_nights > 0)` | Stay nights for per-night check (`R003`) |
| `raw_bill_json` | `JSONB` | Nullable | Extracted bill JSON snapshot |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Auto-updated via `trg_bills_updated_at` |

### 2.3 `rules`

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `rule_number` | `VARCHAR(16)` | `PRIMARY KEY`, `CHECK (LENGTH(TRIM(rule_number)) > 0)` | `R001`–`R010` active; `R011`–`R013` inactive placeholders |
| `rule_name` | `VARCHAR(120)` | `NOT NULL` | Human-readable rule title |
| `category` | `VARCHAR(50)` | `NOT NULL` | `meal`, `cab`, `hotel`, `train`, or `general` |
| `description` | `TEXT` | `NOT NULL` | Full policy text |
| `max_amount` | `NUMERIC(12, 2)` | Nullable; `CHECK (max_amount IS NULL OR max_amount >= 0)` | E.g., `800.00` (`R001`), `4000.00` (`R003`) |
| `time_threshold` | `TIME` | Nullable | E.g., `21:00:00` (`R002`) |
| `requires_approval_above_limit` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Enables `R010` approval check |
| `is_active` / `is_finalized` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Both must be `TRUE` for enforcement |
| `priority` | `INTEGER` | `NOT NULL DEFAULT 100`, `CHECK (priority >= 1)` | Precedence order (lower runs/wins first) |
| `config` | `JSONB` | `NOT NULL DEFAULT '{}'::jsonb` | Rule-specific extensible metadata |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Auto-updated via `trg_rules_updated_at` |

### 2.4 `decisions` and `audit_logs`

- **`decisions`**: Stores `decision_id` (`BIGSERIAL PK`), `claim_id` (`FK -> claims`), `decision` (`CHECK (decision IN ('APPROVE', 'REJECT', 'NEEDS_MORE_INFO'))`), `primary_rule_number` (`FK -> rules`), `reason` (non-empty `CHECK`), `violated_rules` (`JSONB` array of all non-passing rule findings), `evaluated_at`, `created_at`, `updated_at`.
- **`audit_logs`**: Stores `audit_id` (`BIGSERIAL PK`), `claim_id` (`FK -> claims`), `decision_id` (`FK -> decisions ON DELETE SET NULL`), `decision`, `rule_number` (`FK -> rules`), `reason`, `details` (`JSONB` containing `employee_id`, `categories`, `violated_rules`, and `all_rule_outcomes`), `actor` (default `'decision_engine'`, or `'integrated_api'` from FastAPI), and `logged_at`.

---

## 3. Indexes & Duplicate Detection

### 3.1 Duplicate Bill Partial Unique Index (`R005`)

Defined in `member3/database/schema.sql`:

```sql
CREATE UNIQUE INDEX IF NOT EXISTS uq_bills_duplicate_identity
ON bills (
    LOWER(TRIM(vendor)),
    LOWER(TRIM(bill_number)),
    expense_date,
    amount
)
WHERE vendor IS NOT NULL
  AND LENGTH(TRIM(vendor)) > 0
  AND bill_number IS NOT NULL
  AND LENGTH(TRIM(bill_number)) > 0
  AND expense_date IS NOT NULL
  AND amount IS NOT NULL;
```

- Normalizes case and leading/trailing spaces on `vendor` and `bill_number`.
- Uses the `WHERE` predicate so bills with `NULL` or blank `bill_number` are never falsely treated as duplicates.

### 3.2 Secondary Performance Indexes (`member3/performance/indexes.sql`)

| Index | Table | Target Query |
|---|---|---|
| `idx_claims_employee_submission_date` / `idx_hist_claims_employee_submission_date` | `claims`, `historical_claims` | Retrieve claims by employee and date range |
| `idx_bills_claim_id` / `idx_hist_bills_claim_id` | `bills`, `historical_bills` | Claim-to-bill joins |
| `idx_hist_bills_duplicate_lookup` | `historical_bills` | Duplicate lookup on `(LOWER(TRIM(vendor)), LOWER(TRIM(bill_number)), expense_date, amount)` |
| `idx_rules_active_finalized_priority` | `rules` | Fetch active & finalized rules ordered by priority |
| `idx_bills_meal_date_claim` / `idx_hist_bills_meal_date_claim` | `bills`, `historical_bills` | Partial covering index (`INCLUDE (amount)`) for non-alcohol meal daily cap aggregation |
| `idx_decisions_claim_id` | `decisions` | Claim decision history lookup |
| `idx_audit_logs_claim_id` | `audit_logs` | Claim audit trail lookup |

---

## 4. SQL-Based Daily Meal Cap (`R001`)

`calculate_daily_meal_total_sql` in `member3/engine/policy_checks.py` aggregates daily meal spend inside PostgreSQL using `GROUP BY`, summing all non-alcohol meal bills for `employee_id` on `expense_date` across non-rejected claims (plus the current claim):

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
          SELECT 1
          FROM decisions d
          WHERE d.claim_id = c.claim_id
            AND d.decision = 'REJECT'
      )
  )
GROUP BY c.employee_id, b.expense_date;
```

---

## 5. Transaction Handling & Atomic Audit Logging

In `DecisionEngine.evaluate_claim`:
1. Everything executes inside a single `with session.begin():` transaction block.
2. Each `Bill` row is flushed inside `with session.begin_nested():` (a SQL `SAVEPOINT`). If `uq_bills_duplicate_identity` raises `SQLSTATE 23505`, only the savepoint rolls back while the outer transaction continues to record `REJECT` (`R005`).
3. `Decision` is added and flushed to obtain `decision_id`, then `AuditLog` is added referencing `decision_id`.
4. If either `decisions` or `audit_logs` insertion fails, SQLAlchemy rolls back the entire transaction so no un-audited decision is ever committed (verified by `test_20_transaction_rollback_when_audit_fails`).

---

## 6. Historical Benchmark Dataset

`historical_claims` and `historical_bills` store 50,000 synthetic claims and 50,000 synthetic bills generated by [`member3/performance/generate_history.py`](../member3/performance/generate_history.py) (`RANDOM_SEED = 42`, batch size `5000` via `psycopg2.extras.execute_values`). Keeping them in dedicated tables isolates synthetic benchmark records from active claim evaluation.
