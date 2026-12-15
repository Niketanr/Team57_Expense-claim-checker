-- =============================================================================
-- Expense Claim Checker - Member 3 PostgreSQL 16 Schema
-- =============================================================================
-- Core active tables:
--   1. claims
--   2. bills
--   3. rules
--   4. decisions
--   5. audit_logs
--
-- Logically separate performance benchmarking tables:
--   - historical_claims
--   - historical_bills
-- =============================================================================

-- Trigger function to automatically maintain updated_at timestamps
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 1. CLAIMS TABLE
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS claims (
    claim_id                  VARCHAR(64) PRIMARY KEY,
    employee_id               VARCHAR(64) NOT NULL,
    business_purpose          TEXT,
    is_official_business      BOOLEAN,
    travel_start_date         DATE,
    travel_end_date           DATE,
    submission_date           DATE NOT NULL DEFAULT CURRENT_DATE,
    manager_approval_evidence TEXT,
    weekend_manager_note      TEXT,
    expense_category          VARCHAR(50),
    raw_claim_json            JSONB,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_claims_claim_id_nonempty
        CHECK (LENGTH(TRIM(claim_id)) > 0),
    CONSTRAINT chk_claims_employee_id_nonempty
        CHECK (LENGTH(TRIM(employee_id)) > 0),
    CONSTRAINT chk_claims_travel_dates
        CHECK (
            travel_start_date IS NULL
            OR travel_end_date IS NULL
            OR travel_end_date >= travel_start_date
        )
);

DROP TRIGGER IF EXISTS trg_claims_updated_at ON claims;
CREATE TRIGGER trg_claims_updated_at
    BEFORE UPDATE ON claims
    FOR EACH ROW
    EXECUTE FUNCTION set_updated_at();

-- -----------------------------------------------------------------------------
-- 2. BILLS TABLE
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bills (
    bill_id           BIGSERIAL PRIMARY KEY,
    claim_id          VARCHAR(64) NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    vendor            VARCHAR(255),
    bill_number       VARCHAR(128),
    expense_date      DATE,
    amount            NUMERIC(12, 2),
    category          VARCHAR(50),
    gst_number        VARCHAR(32),
    receipt_available BOOLEAN,
    receipt_clarity   VARCHAR(32),
    cab_trip_time     TIME,
    is_airport_trip   BOOLEAN,
    contains_alcohol  BOOLEAN,
    hotel_nights      INTEGER,
    raw_bill_json     JSONB,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_bills_amount_non_negative
        CHECK (amount IS NULL OR amount >= 0),
    CONSTRAINT chk_bills_hotel_nights_positive
        CHECK (hotel_nights IS NULL OR hotel_nights > 0),
    CONSTRAINT chk_bills_receipt_clarity_valid
        CHECK (
            receipt_clarity IS NULL
            OR LOWER(receipt_clarity) IN ('clear', 'unclear', 'blurry', 'illegible', 'missing')
        )
);

-- R005: Database-level duplicate bill detection.
-- Composite partial unique index across (vendor, bill_number, expense_date, amount).
-- Excludes records where any key component (especially bill_number) is NULL or blank
-- so unrelated bills missing bill numbers are never falsely flagged as duplicates.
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

DROP TRIGGER IF EXISTS trg_bills_updated_at ON bills;
CREATE TRIGGER trg_bills_updated_at
    BEFORE UPDATE ON bills
    FOR EACH ROW
    EXECUTE FUNCTION set_updated_at();

-- -----------------------------------------------------------------------------
-- 3. RULES TABLE
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rules (
    rule_number                 VARCHAR(16) PRIMARY KEY,
    rule_name                   VARCHAR(120) NOT NULL,
    category                    VARCHAR(50) NOT NULL,
    description                 TEXT NOT NULL,
    max_amount                  NUMERIC(12, 2),
    time_threshold              TIME,
    requires_approval_above_limit BOOLEAN NOT NULL DEFAULT FALSE,
    is_active                   BOOLEAN NOT NULL DEFAULT TRUE,
    is_finalized                BOOLEAN NOT NULL DEFAULT TRUE,
    priority                    INTEGER NOT NULL DEFAULT 100,
    config                      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_rules_rule_number_format
        CHECK (LENGTH(TRIM(rule_number)) > 0),
    CONSTRAINT chk_rules_max_amount_non_negative
        CHECK (max_amount IS NULL OR max_amount >= 0),
    CONSTRAINT chk_rules_priority_positive
        CHECK (priority >= 1)
);

DROP TRIGGER IF EXISTS trg_rules_updated_at ON rules;
CREATE TRIGGER trg_rules_updated_at
    BEFORE UPDATE ON rules
    FOR EACH ROW
    EXECUTE FUNCTION set_updated_at();

-- -----------------------------------------------------------------------------
-- 4. DECISIONS TABLE
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS decisions (
    decision_id         BIGSERIAL PRIMARY KEY,
    claim_id            VARCHAR(64) NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    decision            VARCHAR(32) NOT NULL,
    primary_rule_number VARCHAR(16) NOT NULL REFERENCES rules(rule_number),
    reason              TEXT NOT NULL,
    violated_rules      JSONB NOT NULL DEFAULT '[]'::jsonb,
    evaluated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_decisions_status_valid
        CHECK (decision IN ('APPROVE', 'REJECT', 'NEEDS_MORE_INFO')),
    CONSTRAINT chk_decisions_reason_nonempty
        CHECK (LENGTH(TRIM(reason)) > 0)
);

DROP TRIGGER IF EXISTS trg_decisions_updated_at ON decisions;
CREATE TRIGGER trg_decisions_updated_at
    BEFORE UPDATE ON decisions
    FOR EACH ROW
    EXECUTE FUNCTION set_updated_at();

-- -----------------------------------------------------------------------------
-- 5. AUDIT_LOGS TABLE
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id    BIGSERIAL PRIMARY KEY,
    claim_id    VARCHAR(64) NOT NULL REFERENCES claims(claim_id) ON DELETE CASCADE,
    decision_id BIGINT REFERENCES decisions(decision_id) ON DELETE SET NULL,
    decision    VARCHAR(32) NOT NULL,
    rule_number VARCHAR(16) NOT NULL REFERENCES rules(rule_number),
    reason      TEXT NOT NULL,
    details     JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor       VARCHAR(64) NOT NULL DEFAULT 'decision_engine',
    logged_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_audit_decision_valid
        CHECK (decision IN ('APPROVE', 'REJECT', 'NEEDS_MORE_INFO')),
    CONSTRAINT chk_audit_reason_nonempty
        CHECK (LENGTH(TRIM(reason)) > 0)
);

-- =============================================================================
-- LOGICALLY SEPARATE HISTORICAL PERFORMANCE TABLES (50,000+ SYNTHETIC RECORDS)
-- =============================================================================
-- Kept separate from active claims/bills so synthetic benchmark data never
-- pollutes live daily meal cap calculations, duplicate checks, or audit trails.
-- Secondary indexes are intentionally omitted here and added in
-- performance/indexes.sql so EXPLAIN ANALYZE before/after comparisons are genuine.
-- =============================================================================

CREATE TABLE IF NOT EXISTS historical_claims (
    claim_id                  VARCHAR(64) PRIMARY KEY,
    employee_id               VARCHAR(64) NOT NULL,
    business_purpose          TEXT NOT NULL,
    travel_start_date         DATE NOT NULL,
    travel_end_date           DATE NOT NULL,
    submission_date           DATE NOT NULL,
    manager_approval_evidence TEXT,
    expense_category          VARCHAR(50) NOT NULL,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_hist_claims_dates
        CHECK (travel_end_date >= travel_start_date)
);

CREATE TABLE IF NOT EXISTS historical_bills (
    bill_id           BIGSERIAL PRIMARY KEY,
    claim_id          VARCHAR(64) NOT NULL REFERENCES historical_claims(claim_id) ON DELETE CASCADE,
    vendor            VARCHAR(255) NOT NULL,
    bill_number       VARCHAR(128) NOT NULL,
    expense_date      DATE NOT NULL,
    amount            NUMERIC(12, 2) NOT NULL CHECK (amount >= 0),
    category          VARCHAR(50) NOT NULL,
    gst_number        VARCHAR(32),
    receipt_available BOOLEAN NOT NULL DEFAULT TRUE,
    cab_trip_time     TIME,
    is_airport_trip   BOOLEAN,
    contains_alcohol  BOOLEAN NOT NULL DEFAULT FALSE,
    hotel_nights      INTEGER CHECK (hotel_nights IS NULL OR hotel_nights > 0),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
