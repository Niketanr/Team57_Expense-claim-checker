# AI_USAGE.md

## AI tools used
The team used ChatGPT as a development assistant during the Expense Claim Checker hackathon.

Uses included:
- Reviewing the integration architecture across the three member work packages.
- Assisting with Python/FastAPI integration and field mapping between extraction and decision-engine components.
- Troubleshooting runtime errors and interpreting test output.
- Drafting and reviewing project documentation.

The team is responsible for understanding, validating, and maintaining all submitted code. AI-generated suggestions were checked against the implementation and test results.

## Three examples of issues caught and corrected

1. **Decimal serialization in PostgreSQL JSONB**
   - Issue: The integration adapter initially passed a Python `Decimal` inside the raw bill dictionary. The JSON serializer could not serialize it.
   - Detection: The first end-to-end API request returned HTTP 500. The server log reported `Object of type Decimal is not JSON serializable`.
   - Correction: The adapter passes the amount as a string for JSON serialization. Member 3's decision engine parses it for monetary rule evaluation.

2. **Test isolation for the weekend-rule test**
   - Issue: A Member 3 test intended to exercise the weekend manager-note rule also shared an employee/day with other meal claims, so the daily meal-cap rule affected the result.
   - Detection: The targeted test failed because the combined meal total triggered the daily cap.
   - Correction: The test claim was assigned a separate employee ID to isolate the intended weekend-rule behaviour.

3. **Member 3 import path from the project root**
   - Issue: Member 3 modules use imports such as `from database...` and `from engine...`, which require the Member 3 directory to be on Python's import path.
   - Detection: The integration adapter's package layout and imports were reviewed before integration.
   - Correction: The adapter adds the `member3` directory to `sys.path` before importing the decision engine.

## Verification performed
- Member 1 test suite: 78 passed.
- Member 3 test suite: 27 passed.
- One integrated API claim was processed successfully. Member 2 extracted bill fields and retrieved policy rules; Member 3 returned `APPROVE` under rule `R001`. The response included decision and audit IDs, and the decision was queried from PostgreSQL.
- The integrated API's `REJECT` and `NEEDS_MORE_INFO` scenarios were not independently confirmed end to end during this session.
