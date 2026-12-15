# Expense Claim Checker — AI/ML Integrated System (Team 57)

An end-to-end AI-assisted expense claim validation platform combining structured bill extraction, policy retrieval (RAG), deterministic rule enforcement, PostgreSQL 16 persistence, and atomic audit logging.

---

## 1. Problem Statement

Manual expense claim auditing is slow, error-prone, and inconsistent across reviewers—especially when checking cumulative daily meal limits across multiple receipts, catching duplicate invoices, verifying late-night or airport cab eligibility, and validating manager approval evidence.

## 2. Project Objectives

1. **Automate Bill Extraction**: Extract vendor, bill number, date, time, amount, category, GSTIN, and hotel nights from raw bill text using an LLM with deterministic regex fallbacks.
2. **Ground Policy Context via RAG**: Retrieve relevant reimbursement rules from `policy/policy.md` for reviewer transparency and text-check context.
3. **Enforce Deterministic Decisions**: Evaluate rules `R001`–`R010` cleanly using PostgreSQL-backed aggregations (`GROUP BY`), database-level duplicate detection, and configurable rule limits.
4. **Guarantee Auditability & Performance**: Persist every decision with its audit log in a single ACID transaction and optimize core PostgreSQL queries across 50,000 synthetic historical claims.

---

## 3. Technology Stack

| Layer | Technologies |
|---|---|
| Language | Python 3.10+ (verified on Python 3.11.5) |
| API & Validation | FastAPI, Uvicorn, Pydantic v2 |
| Extraction & RAG | OpenAI-compatible LLM (`httpx`), Python Regex, BM25 + Optional Embeddings (`NumPy`) |
| Data & Evaluation | Pandas, NumPy, Scikit-learn |
| Database & ORM | PostgreSQL 16 (Docker Compose), SQLAlchemy 2.0.36, `psycopg2-binary` 2.9.10 |
| Config & Testing | `python-dotenv`, `pytest`, `ruff` |

---

## 4. Overall Architecture & How the System Works

```text
  Employee Claim + bill_text
              │
              ▼
  Member 1: FastAPI (src/api.py)
              │  POST /claims/submit (Pydantic ClaimInput)
              ▼
  Integration Adapter (src/integration.py)
              │
              ├──▶ Member 2: claimcheck/pipeline.py
              │      ├── extract.py + parse.py (LLM with appears_in() guard + Regex fallback)
              │      ├── retrieve.py (Multi-query BM25 / Hybrid RAG over policy/policy.md)
              │      └── judge.py (Quote-verified Alcohol, Airport, Approval, Purpose checks)
              │
              └──▶ Member 3: member3/engine/decision_engine.py
                     ├── Load active & finalized rules from PostgreSQL (R001-R010)
                     ├── Savepoint bill insert (uq_bills_duplicate_identity -> R005)
                     ├── SQL GROUP BY daily meal cap (R001)
                     └── Single ACID transaction -> decisions + audit_logs
```

For the full Mermaid system diagram and module contracts, see [`docs/architecture.md`](docs/architecture.md).

---

## 5. Decision Outcomes (`APPROVE`, `REJECT`, `NEEDS_MORE_INFO`)

- **`APPROVE`**: All applicable mandatory policy rules (`R001`–`R010` and any active finalized rules) are satisfied.
- **`REJECT`**: A confirmed policy violation makes the claim ineligible—such as duplicate bill (`R005`), non-business/personal purpose (`R008`), alcohol (`R001`), pre-9 PM non-airport cab (`R002`), or expense outside declared travel dates (`R009` in Member 3).
- **`NEEDS_MORE_INFO`**: Essential receipt details (`R006`) or required manager approval evidence (`R001` > INR 800, `R003` > INR 4,000/night, `R010`) are missing or unclear. Missing evidence is never treated as a confirmed rejection.

---

## 6. Team Member Responsibilities

| Member | Directory / Files | Responsibilities |
|---|---|---|
| **Member 1** | `src/`, `scripts/generate_predictions.py` | Synthetic dataset generator & 80/40 splitter, deterministic baseline & dev evaluation, FastAPI endpoints (`/health`, `/version`, `/claims/submit`), and Member 2–3 integration adapter. |
| **Member 2** | `claimcheck/`, `policy/policy.md`, `scripts/eval_member2.py`, `tests/` | LLM + regex bill extraction, hallucination/quote verification, BM25 & optional embedding policy retrieval, text checks, and 78 unit tests. |
| **Member 3** | `member3/` | PostgreSQL 16 schema, seeded/extensible rules (`R001`–`R013`), SQL `GROUP BY` daily meal cap, duplicate partial unique index, `DecisionEngine` with atomic audit logging, 50k history generator, index scripts, and 27 DB/engine tests. |

---

## 7. Installation and Running the Project

```powershell
git clone https://github.com/Niketanr/Team57_Expense-claim-checker.git
cd Team57_Expense-claim-checker

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Optional LLM settings (leave LLM_API_KEY empty for offline regex/keyword fallback)
Copy-Item .env.example .env

# Required PostgreSQL settings
Copy-Item member3\.env.example member3\.env
```

Start the FastAPI application:

```powershell
uvicorn src.api:app --reload
```

Interactive Swagger UI: `http://127.0.0.1:8000/docs`

---

## 8. Database Setup, Schema & Index Rationale

Start PostgreSQL 16 with Docker Compose (mounts `schema.sql` and `seed_rules.sql` automatically):

```powershell
docker compose -f member3\docker-compose.yml --env-file member3\.env up -d
```

Or initialize manually against an existing PostgreSQL 16 database:

```powershell
psql -U postgres -c "CREATE DATABASE expense_checker;"
psql -U postgres -d expense_checker -f member3\database\schema.sql
psql -U postgres -d expense_checker -f member3\database\seed_rules.sql
```

**Schema & Index Rationale**:
- Five core tables (`claims`, `bills`, `rules`, `decisions`, `audit_logs`) using `NUMERIC(12, 2)` for currency and `TIMESTAMPTZ` triggers, plus logically separate `historical_claims` / `historical_bills` tables for benchmarking.
- **Duplicate Prevention (`R005`)**: Partial unique expression index `uq_bills_duplicate_identity` on `(LOWER(TRIM(vendor)), LOWER(TRIM(bill_number)), expense_date, amount)` excludes `NULL`/blank `bill_number` rows so unrelated bills without invoice numbers do not collide.
- **Performance Indexes (`member3/performance/indexes.sql`)**: Composite B-tree index on `(employee_id, submission_date)`, partial covering index (`INCLUDE (amount)`) on non-alcohol meals by `(expense_date, claim_id)`, duplicate expression index on `historical_bills`, and priority index on `rules`.

See [`docs/data_model.md`](docs/data_model.md) for the full ER diagram and table definitions.

---

## 9. Dataset Generation & Query-Plan Evidence

### Dataset Generation (Member 1 & Member 3)

```powershell
# Member 1: 120 synthetic claims split into 80 dev / 40 sealed test (seed=42)
python -m src.data_generator
python -m src.data_splitter

# Member 3: 50,000 synthetic historical claims & bills (seed=42)
python member3\performance\generate_history.py
```

### Query-Plan Evidence

Before/after `EXPLAIN (ANALYZE, BUFFERS)` scripts for the 4 core queries (employee+date lookup, duplicate detection, policy rule lookup, and daily meal aggregation) are located in:
- [`member3/performance/before_indexing.sql`](member3/performance/before_indexing.sql)
- [`member3/performance/indexes.sql`](member3/performance/indexes.sql)
- [`member3/performance/after_indexing.sql`](member3/performance/after_indexing.sql)
- [`member3/performance/query_plans.sql`](member3/performance/query_plans.sql)

> [!NOTE]
> Live `EXPLAIN ANALYZE` execution times have **not yet been captured** into `member3/performance/query_plans.sql` because PostgreSQL / Docker Desktop was stopped during the final audit environment check. Run the scripts in [`docs/runbook.md`](docs/runbook.md#9-generating-50000-historical-claims--query-plans-member-3) against a running PostgreSQL instance to record exact timings.

---

## 10. Evaluation Methodology & Actual Development-Set Results

```powershell
python -m pytest tests -v
python -m src.evaluation
python scripts\eval_member2.py --no-llm
python scripts\eval_member2.py --no-llm --claims data\member2_dev\unseen.txt
```

**Observed Results (Verified in This Audit)**:
- **Member 2 Unit Tests (`tests/`)**: **78 passed in 1.59s**.
- **Member 1 Development Set (`data/development/dev_claims_labelled.csv`, 80 rows)**: Decision accuracy **1.000**, Rule accuracy **1.000** (`APPROVE=40`, `REJECT=21`, `NEEDS_MORE_INFO=19`, `0` errors in `results/dev_error_analysis.csv` — note that labels and baseline share `src/decision_rules.py`).
- **Member 2 Extraction & RAG (`--no-llm`, 24 dev / 8 unseen)**:
  - BM25 multi-query retrieval (top 2): **38/38** recall on `claims.txt` and **14/14** on `unseen.txt`.
  - Regex/keyword fallback achieved `24/24` on text checks in `claims.txt` and `6/8`–`7/8` in `unseen.txt`. (Live LLM numbers with Gemini are documented in [`docs/extraction_and_rag.md`](docs/extraction_and_rag.md).)
- **Member 3 Tests (`member3/tests/`)**: `27 passed` recorded during team integration in [`AI_USAGE.md`](AI_USAGE.md); not re-run in this audit because PostgreSQL was stopped locally.
- **Sealed Test Predictions (`predictions.csv`)**: 40 rows (`CLM0081`–`CLM0120`), 0 nulls (`APPROVE: 19`, `NEEDS_MORE_INFO: 11`, `REJECT: 10`). Sealed ground truth is excluded from Git and not accessed.

---

## 11. API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Returns `{"status": "ok"}` |
| `GET` | `/version` | Service and policy version (`1.0.0` / `1.0`) |
| `POST` | `/claims/submit` | Runs Member 2 extraction/RAG + Member 3 DB decision & audit persistence |

Full schemas and examples: [`docs/api_reference.md`](docs/api_reference.md).

---

## 12. Known Limitations

- `POST /claims/submit` processes `bill_text` only (no PDF/image OCR upload) and ignores unused structured fallback fields on `ClaimInput`.
- Regex/keyword fallbacks miss brand-name alcohol and informal approvals when no LLM key is configured.
- `R009` (out-of-travel-dates) returns `NEEDS_MORE_INFO` in Member 1's baseline vs `REJECT` in Member 3's engine; `R011`–`R013` remain inactive pending confirmation.
- `tests/` contains no dedicated pytest coverage for `src/api.py`, `src/integration.py`, or `src/decision_rules.py`.

See [`docs/known_limitations.md`](docs/known_limitations.md) for details.

---

## 13. Documentation Links

- [System Architecture](docs/architecture.md)
- [Data Model & PostgreSQL Schema](docs/data_model.md)
- [API Reference](docs/api_reference.md)
- [Evaluation & Error Analysis](docs/evaluation_and_error_analysis.md)
- [Operations & Setup Runbook](docs/runbook.md)
- [Known Limitations](docs/known_limitations.md)
- [Member 2 Extraction & RAG Notes](docs/extraction_and_rag.md)
- [Dataset Documentation](DATA.md)
- [AI Usage & Verification Log](AI_USAGE.md)
- [Submission Audit Report](docs/submission_audit.md)

---

## 14. Repository & Deployment Status

- **GitHub Repository**: https://github.com/Niketanr/Team57_Expense-claim-checker.git
- **Deployed URL**: Not deployed (local FastAPI + Docker PostgreSQL setup only).
