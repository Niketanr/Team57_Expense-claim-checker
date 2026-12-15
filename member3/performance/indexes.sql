-- =============================================================================
-- Performance Indexes for Active Tables and Historical Benchmark Tables
-- =============================================================================
-- Covers the 4 core operational queries:
--   1. Retrieve claims by employee and date range
--   2. Detect duplicate bills
--   3. Retrieve policy rules
--   4. Calculate daily meal expenses
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Retrieve claims by employee and date range
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_claims_employee_submission_date
    ON claims (employee_id, submission_date);

CREATE INDEX IF NOT EXISTS idx_hist_claims_employee_submission_date
    ON historical_claims (employee_id, submission_date);

-- -----------------------------------------------------------------------------
-- 2. Detect duplicate bills
-- -----------------------------------------------------------------------------
-- Active bills table already enforces uniqueness via uq_bills_duplicate_identity
-- in database/schema.sql. Add FK lookup index for claim joins:
CREATE INDEX IF NOT EXISTS idx_bills_claim_id
    ON bills (claim_id);

-- Historical bills duplicate-lookup composite expression index:
CREATE INDEX IF NOT EXISTS idx_hist_bills_duplicate_lookup
    ON historical_bills (
        LOWER(TRIM(vendor)),
        LOWER(TRIM(bill_number)),
        expense_date,
        amount
    );

CREATE INDEX IF NOT EXISTS idx_hist_bills_claim_id
    ON historical_bills (claim_id);

-- -----------------------------------------------------------------------------
-- 3. Retrieve policy rules
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_rules_active_finalized_priority
    ON rules (is_active, is_finalized, priority, rule_number);

-- -----------------------------------------------------------------------------
-- 4. Calculate daily meal expenses (SQL GROUP BY / window aggregations)
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_bills_meal_date_claim
    ON bills (expense_date, claim_id)
    INCLUDE (amount)
    WHERE LOWER(TRIM(category)) IN ('meal', 'meals', 'food', 'dining')
      AND COALESCE(contains_alcohol, FALSE) = FALSE;

CREATE INDEX IF NOT EXISTS idx_hist_bills_meal_date_claim
    ON historical_bills (expense_date, claim_id)
    INCLUDE (amount)
    WHERE LOWER(TRIM(category)) IN ('meal', 'meals', 'food', 'dining')
      AND COALESCE(contains_alcohol, FALSE) = FALSE;

-- Supporting indexes for decisions and audit trails
CREATE INDEX IF NOT EXISTS idx_decisions_claim_id
    ON decisions (claim_id, evaluated_at DESC);

CREATE INDEX IF NOT EXISTS idx_audit_logs_claim_id
    ON audit_logs (claim_id, logged_at DESC);

-- Refresh planner statistics after index creation
ANALYZE claims;
ANALYZE bills;
ANALYZE rules;
ANALYZE decisions;
ANALYZE audit_logs;
ANALYZE historical_claims;
ANALYZE historical_bills;
