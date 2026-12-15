-- =============================================================================
-- Expense Claim Checker - Seed Reimbursement Policy Rules (R001 - R010)
-- Plus extensible, inactive placeholders for R011 - R013 (pending confirmation)
-- =============================================================================

INSERT INTO rules (
    rule_number,
    rule_name,
    category,
    description,
    max_amount,
    time_threshold,
    requires_approval_above_limit,
    is_active,
    is_finalized,
    priority,
    config
)
VALUES
(
    'R001',
    'Meals Daily Cap and Alcohol Exclusion',
    'meal',
    'Maximum INR 800 per employee per day across all claims (calculated in SQL). Exceeding INR 800 requires manager approval. Alcohol expenses are strictly non-reimbursable.',
    800.00,
    NULL,
    TRUE,
    TRUE,
    TRUE,
    20,
    '{"currency": "INR", "daily_cap": 800.00, "alcohol_allowed": false}'::jsonb
),
(
    'R002',
    'Cab Trip Time and Airport Eligibility',
    'cab',
    'Cab expenses are reimbursable only for trips after 9:00 PM (21:00) or airport travel.',
    NULL,
    '21:00:00',
    FALSE,
    TRUE,
    TRUE,
    30,
    '{"after_time": "21:00:00", "airport_exempt": true}'::jsonb
),
(
    'R003',
    'Hotel Per-Night Limit',
    'hotel',
    'Maximum INR 4,000 per night. Per-night cost exceeding INR 4,000 requires prior manager approval.',
    4000.00,
    NULL,
    TRUE,
    TRUE,
    TRUE,
    30,
    '{"currency": "INR", "per_night_cap": 4000.00}'::jsonb
),
(
    'R004',
    'Train and Public Transport Reimbursement',
    'train',
    'Official business travel by train or public transport is reimbursable with valid tickets or receipts.',
    NULL,
    NULL,
    FALSE,
    TRUE,
    TRUE,
    40,
    '{"supported_categories": ["train", "public_transport", "metro", "bus"]}'::jsonb
),
(
    'R005',
    'Duplicate Bill Prevention',
    'general',
    'The same bill (vendor, bill_number, expense_date, amount) must not be submitted more than once.',
    NULL,
    NULL,
    FALSE,
    TRUE,
    TRUE,
    10,
    '{"unique_fields": ["vendor", "bill_number", "expense_date", "amount"]}'::jsonb
),
(
    'R006',
    'Missing or Unclear Essential Documents',
    'general',
    'Missing or unclear essential receipts or required bill/claim details must result in NEEDS_MORE_INFO.',
    NULL,
    NULL,
    FALSE,
    TRUE,
    TRUE,
    15,
    '{"required_bill_fields": ["vendor", "expense_date", "amount", "category"]}'::jsonb
),
(
    'R007',
    'GST Invoice Recording',
    'general',
    'Record GST details whenever available. Missing GST alone must never cause claim rejection.',
    NULL,
    NULL,
    FALSE,
    TRUE,
    TRUE,
    90,
    '{"missing_gst_causes_rejection": false}'::jsonb
),
(
    'R008',
    'Official Business Purpose Verification',
    'general',
    'All claimed expenses must be related to official business.',
    NULL,
    NULL,
    FALSE,
    TRUE,
    TRUE,
    12,
    '{"require_official_business": true}'::jsonb
),
(
    'R009',
    'Declared Travel Date Window',
    'general',
    'Expense dates must fall within the declared business travel start and end dates.',
    NULL,
    NULL,
    FALSE,
    TRUE,
    TRUE,
    25,
    '{"enforce_travel_window": true}'::jsonb
),
(
    'R010',
    'Manager Approval Evidence Requirement',
    'general',
    'Expenses requiring prior manager approval must not be automatically approved without approval evidence.',
    NULL,
    NULL,
    TRUE,
    TRUE,
    TRUE,
    35,
    '{"require_approval_evidence": true}'::jsonb
),
-- -----------------------------------------------------------------------------
-- EXTENSIBLE PLACEHOLDERS FOR ORGANIZER KICKOFF RULES (PENDING CONFIRMATION)
-- -----------------------------------------------------------------------------
-- Both is_active and is_finalized are FALSE so these are NOT enforced until
-- confirmed by the team/organizers and enabled via database configuration.
-- -----------------------------------------------------------------------------
(
    'R011',
    '[PENDING CONFIRMATION] Weekend Claim Manager Note',
    'general',
    'Pending confirmation: Expenses incurred on Saturday or Sunday require a weekend manager note.',
    NULL,
    NULL,
    TRUE,
    FALSE,
    FALSE,
    38,
    '{"pending_confirmation": true, "check_type": "weekend_manager_note", "weekend_days": [5, 6]}'::jsonb
),
(
    'R012',
    '[PENDING CONFIRMATION] Additional Organizer Policy Slot 2',
    'general',
    'Reserved extensible slot R012 for kickoff policy confirmation via database config.',
    NULL,
    NULL,
    FALSE,
    FALSE,
    FALSE,
    50,
    '{"pending_confirmation": true, "check_type": "configurable_threshold"}'::jsonb
),
(
    'R013',
    '[PENDING CONFIRMATION] Additional Organizer Policy Slot 3',
    'general',
    'Reserved extensible slot R013 for kickoff policy confirmation via database config.',
    NULL,
    NULL,
    FALSE,
    FALSE,
    FALSE,
    55,
    '{"pending_confirmation": true, "check_type": "configurable_threshold"}'::jsonb
)
ON CONFLICT (rule_number) DO UPDATE SET
    rule_name = EXCLUDED.rule_name,
    category = EXCLUDED.category,
    description = EXCLUDED.description,
    max_amount = EXCLUDED.max_amount,
    time_threshold = EXCLUDED.time_threshold,
    requires_approval_above_limit = EXCLUDED.requires_approval_above_limit,
    is_active = EXCLUDED.is_active,
    is_finalized = EXCLUDED.is_finalized,
    priority = EXCLUDED.priority,
    config = EXCLUDED.config;
