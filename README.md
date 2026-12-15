# Expense Claim Checker — Member 1 starter project

This is the Member 1 work package: synthetic claim data, deterministic labels, a simple policy baseline, development-set evaluation, and FastAPI endpoints.

## 1. Setup (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell blocks activation, use Command Prompt:
```bat
.venv\Scripts\activate.bat
```

## 2. Generate and split the dataset

From the project root:

```bash
python -m src.data_generator
python -m src.data_splitter
```

Outputs:
- `data/raw/all_claims_with_labels.csv` — working source with labels; do not share as the sealed test set.
- `data/development/dev_claims_labelled.csv` — 80 labelled development claims.
- `data/sealed_test/sealed_test_claims.csv` — 40 test inputs without labels; this is the only test file to share for blind evaluation.
- `data/sealed_test/ground_truth_PRIVATE_DO_NOT_SHARE.csv` — private test answer key. Keep it with the evaluator; do not share it with Members 2 and 3 or use it for tuning.

The first 80 rows are development and the last 40 are sealed test. The split is deterministic for repeatability.

## 3. Run baseline and evaluation

```bash
python -m src.baseline
python -m src.evaluation
```

Results are written to `results/`. The current baseline uses the same deterministic rules as the labels, so it is a pipeline smoke test, not an independent measure of model quality. Once the team's integrated decision engine is ready, compare its predictions with the development labels and analyze errors.

## 4. Run the API

```bash
uvicorn src.api:app --reload
```

Endpoints:
- `GET /health`
- `GET /version`
- `POST /claims/submit`

Interactive API documentation: `http://127.0.0.1:8000/docs`

Example request:
```json
{
  "claim_id": "CLM-DEMO-001",
  "employee_id": "EMP101",
  "category": "MEAL",
  "vendor": "Cafe Aroma",
  "bill_number": "BILL-001",
  "amount": 650,
  "expense_date": "2026-12-03",
  "travel_start_date": "2026-12-01",
  "travel_end_date": "2026-12-05",
  "receipt_present": true,
  "receipt_readable": true,
  "business_purpose": true
}
```

## 5. Important policy assumptions to confirm

The team approved the policy text, but some decision details require explicit interpretation. This starter implementation assumes:
- Meal above ₹800/day without approval => `NEEDS_MORE_INFO`.
- Hotel above ₹4,000/night without prior approval => `NEEDS_MORE_INFO`.
- If the required approval exists, the over-limit claim can be approved if other checks pass.
- Missing GST alone does not block approval.
- Confirmed duplicate, alcohol, and personal expense => `REJECT`.
- Cab before 9 PM is rejected unless it is an airport trip.

Update `src/decision_rules.py` and the dataset labels together if the team changes an interpretation. Never tune against the sealed test answer key.

## 6. Data limitations

These are synthetic demo records, not real employee or company data. The sample generator includes structured claim fields and flags to simulate receipt and policy issues. It does not generate actual receipt PDFs/images or perform OCR. Member 2's extraction component can be integrated later by mapping extracted bill fields into this claim schema.

Member 3 owns the separate 50,000-row historical dataset and database/indexing work. Do not duplicate that work here.
