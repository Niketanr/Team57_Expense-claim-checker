# Operations & Developer Runbook

Complete instructions to set up, initialize, run, test, and benchmark **Expense Claim Checker (Team 57)** from a fresh checkout.

---

## 1. Prerequisites

- **Python**: 3.10+ (verified with Python 3.11.5)
- **PostgreSQL**: 16 (via Docker Desktop + Docker Compose, or a local PostgreSQL 16 installation)
- **Git**

---

## 2. Python Environment & Dependency Setup

From the repository root (`Team57_Expense-claim-checker/`):

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install unified project dependencies (Member 1 + Member 2 + Member 3)
pip install -r requirements.txt
```

*(Note: `member3/requirements.txt` contains the minimal standalone subset for Member 3 if running `member3/` in isolation.)*

---

## 3. Environment Variable Configuration

### 3.1 Root `.env` (Optional LLM Configuration for Member 2)

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set `LLM_API_KEY` (or leave `LLM_BASE_URL` blank to run purely with deterministic regex extraction and keyword checks):

```env
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-3.5-flash-lite
LLM_API_KEY=your_api_key_here
LLM_TIMEOUT_SECONDS=120
LLM_EMBED_MODEL=
```

### 3.2 `member3/.env` (Required PostgreSQL Credentials)

```powershell
Copy-Item member3\.env.example member3\.env
```

Edit `member3/.env` with your PostgreSQL credentials (matching `member3/docker-compose.yml` defaults if using Docker):

```env
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=expense_checker
POSTGRES_USER=expense_user
POSTGRES_PASSWORD=expense_pass
DATABASE_URL=postgresql+psycopg2://expense_user:expense_pass@localhost:5432/expense_checker
TEST_DATABASE_URL=postgresql+psycopg2://expense_user:expense_pass@localhost:5432/expense_checker_test
```

---

## 4. Docker & PostgreSQL Startup

### Option A: Docker Compose (Recommended)

Ensure **Docker Desktop** is running, then start PostgreSQL 16 (automatically mounts `schema.sql` and `seed_rules.sql` on first startup):

```powershell
docker compose -f member3\docker-compose.yml --env-file member3\.env up -d
docker ps
```

### Option B: Local PostgreSQL 16

Create database `expense_checker` and run the schema + seed SQL scripts:

```powershell
psql -U postgres -c "CREATE DATABASE expense_checker;"
psql -U postgres -d expense_checker -f member3\database\schema.sql
psql -U postgres -d expense_checker -f member3\database\seed_rules.sql
```

### Verify Connection & Idempotent Initialization

```powershell
python -c "import sys; sys.path.insert(0, 'member3'); from database.db_connection import init_database, check_db_connection; init_database(); print('Connected:', check_db_connection())"
```

---

## 5. Dataset Generation & Splitting (Member 1)

Generate the 120 synthetic claims and split them into `data/development/dev_claims_labelled.csv` (80 rows) and `data/sealed_test/sealed_test_claims.csv` (40 rows):

```powershell
python -m src.data_generator
python -m src.data_splitter
```

---

## 6. Starting the Integrated FastAPI Application

From the repository root:

```powershell
uvicorn src.api:app --reload
```

- Interactive Swagger UI: `http://127.0.0.1:8000/docs`
- Health check: `GET http://127.0.0.1:8000/health`
- Version check: `GET http://127.0.0.1:8000/version`

Quick CLI check for Member 2 standalone analysis:

```powershell
python -m claimcheck path\to\bill.txt --purpose "Client visit" --note "Approved by R. Menon"
```

---

## 7. Running Tests

```powershell
# Member 2 extraction, RAG, and LLM-client tests (no DB or API key required)
python -m pytest tests -v

# Member 3 PostgreSQL schema, SQL meal cap, duplicate index, and rollback tests
# (Requires PostgreSQL running on localhost:5432; uses isolated expense_checker_test DB)
python -m pytest member3\tests -v
```

---

## 8. Running Evaluation & Generating Predictions

```powershell
# Member 1 baseline predictions & development evaluation (writes results/dev_predictions.csv & results/dev_error_analysis.csv)
python -m src.baseline
python -m src.evaluation

# Member 2 extraction, BM25 retrieval, and text-check scoring (use --no-llm for offline fallback)
python scripts\eval_member2.py --no-llm
python scripts\eval_member2.py --no-llm --claims data\member2_dev\unseen.txt

# Regenerate sealed test predictions.csv (do NOT tune against sealed ground truth)
python scripts\generate_predictions.py
```

---

## 9. Generating 50,000 Historical Claims & Query Plans (Member 3)

```powershell
# 1. Populate 50,000 synthetic historical claims & bills (seed=42)
python member3\performance\generate_history.py

# 2. Capture EXPLAIN (ANALYZE, BUFFERS) BEFORE creating secondary indexes
docker exec -i expense_claim_postgres psql -U expense_user -d expense_checker < member3\performance\before_indexing.sql

# 3. Create secondary indexes and run ANALYZE
docker exec -i expense_claim_postgres psql -U expense_user -d expense_checker < member3\performance\indexes.sql

# 4. Capture EXPLAIN (ANALYZE, BUFFERS) AFTER indexing
docker exec -i expense_claim_postgres psql -U expense_user -d expense_checker < member3\performance\after_indexing.sql
```

---

## 10. Troubleshooting Common Errors

| Symptom | Cause | Fix |
|---|---|---|
| `Connection refused` / `could not connect to server` on port `5432` | Docker Desktop or PostgreSQL service is not running | Start Docker Desktop, run `docker compose -f member3\docker-compose.yml up -d`, and confirm `member3\.env` matches |
| `RuntimeError: Database configuration is incomplete` | Missing `member3/.env` or `DATABASE_URL` | Copy `member3\.env.example` to `member3\.env` and populate credentials |
| `Object of type Decimal is not JSON serializable` | Passing Python `Decimal` inside JSONB dicts | `src/integration.py` already serializes `amount` as `str(bill.amount)`; keep monetary inputs as strings/ints/floats in JSON payloads |
| `ModuleNotFoundError: No module named 'database'` or `'engine'` | Running outside `member3/` without `member3` on `sys.path` | `src/integration.py` and `member3/tests/*` add `member3/` to `sys.path` automatically; if invoking manually from root, set `PYTHONPATH=member3` |
| `HTTP 429` or slow LLM responses | Free-tier API quota exhausted or local Ollama CPU inference | Wait for quota reset or clear `LLM_API_KEY` / `LLM_BASE_URL` to use deterministic regex + keyword fallbacks |
| `pytest` warning about `requests` / `urllib3` | Global Python package mismatch | Use the project's `.venv` created from `requirements.txt` |
