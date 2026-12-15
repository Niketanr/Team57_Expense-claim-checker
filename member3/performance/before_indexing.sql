-- =============================================================================
-- Query Execution Plans BEFORE Secondary Indexing (50,000 Historical Records)
-- =============================================================================
-- Run this script after generating 50,000 rows in historical_claims and
-- historical_bills, and BEFORE executing performance/indexes.sql.
-- =============================================================================

-- Query 1: Retrieve claims by employee and date range
EXPLAIN (ANALYZE, BUFFERS)
SELECT claim_id, employee_id, submission_date, travel_start_date, travel_end_date, expense_category
FROM historical_claims
WHERE employee_id = 'HIST_E0042'
  AND submission_date BETWEEN DATE '2025-06-01' AND DATE '2026-06-30'
ORDER BY submission_date DESC;

-- Query 2: Detect duplicate bills (vendor, bill_number, expense_date, amount)
EXPLAIN (ANALYZE, BUFFERS)
SELECT bill_id, claim_id
FROM historical_bills
WHERE LOWER(TRIM(vendor)) = LOWER(TRIM('Hotel Sunrise'))
  AND LOWER(TRIM(bill_number)) = LOWER(TRIM('HB-025000'))
  AND expense_date = DATE '2025-08-15'
  AND amount = 3500.00;

-- Query 3: Retrieve active finalized policy rules ordered by priority
EXPLAIN (ANALYZE, BUFFERS)
SELECT rule_number, rule_name, category, max_amount, time_threshold, priority
FROM rules
WHERE is_active = TRUE
  AND is_finalized = TRUE
ORDER BY priority ASC, rule_number ASC;

-- Query 4: Calculate daily meal expenses for an employee on a specific date
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    hc.employee_id,
    hb.expense_date,
    COALESCE(SUM(hb.amount), 0) AS total_daily_meal_amount,
    COUNT(hb.bill_id) AS meal_bill_count
FROM historical_bills hb
JOIN historical_claims hc ON hc.claim_id = hb.claim_id
WHERE hc.employee_id = 'HIST_E0042'
  AND hb.expense_date = DATE '2025-09-10'
  AND LOWER(TRIM(hb.category)) IN ('meal', 'meals', 'food', 'dining')
  AND COALESCE(hb.contains_alcohol, FALSE) = FALSE
GROUP BY hc.employee_id, hb.expense_date;
