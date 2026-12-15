# AI_USAGE.md

## 1. AI Tools Used by the Team

| Tool | Confirmed Scope |
|---|---|
| **ChatGPT** | Integration architecture review across Member 1–3, FastAPI/`src/integration.py` field mapping, runtime debugging, and initial integration documentation. |
| **Antigravity** | Member 3 database schema, `DecisionEngine` / `policy_checks.py`, 50k history generator & index scripts, Member 3 pytest suite, and final repository audit & `docs/` documentation suite. |
| **Member 2 Coding Assistant** | *Requires team input*: Member 2 (`claimcheck/`) used Gemini / Ollama as the runtime LLM under evaluation (`docs/extraction_and_rag.md`); please confirm if an additional coding assistant was used when authoring `claimcheck/`. |

The team remains responsible for reviewing, testing, and maintaining all code. All AI-generated artifacts were verified against `pytest`, Python evaluation scripts, and code inspection.

---

## 2. How Generated Code Was Reviewed and Tested

- **Member 2 (`claimcheck/`, `tests/`)**: Verified with 78 unit tests (`python -m pytest tests -v` — 78 passed) covering regex parsing, LLM schema validation (`FakeLLM` / `MockTransport`), hallucination filtering (`appears_in`), BM25 retrieval, and retry/caching logic, plus `scripts/eval_member2.py`.
- **Member 3 (`member3/`)**: Verified with 27 tests (`member3/tests/test_database.py` and `test_decision_engine.py`, reported passing during team integration) covering all 20 policy scenarios, SQL `GROUP BY` daily meal caps, partial unique duplicate constraints, and atomic transaction rollback on audit failure.
- **Integration (`src/api.py`, `src/integration.py`)**: Verified via live FastAPI `POST /claims/submit` -> Member 2 -> Member 3 -> PostgreSQL `APPROVE` (`R001`) check documented by Member 1.

---

## 3. Three Actual Issues Caught and Corrected

1. **Decimal serialization in PostgreSQL JSONB**
   - **Issue**: The integration adapter initially passed a Python `Decimal` inside the raw bill dictionary, which PostgreSQL `JSONB` / JSON serialization could not serialize.
   - **Detection**: The first end-to-end API request returned HTTP `500` with `Object of type Decimal is not JSON serializable` in the server log.
   - **Correction**: Updated `src/integration.py` to serialize `amount` as `str(bill.amount)` for JSONB compatibility while `member3/engine/decision_engine.py` parses it back into `Decimal`.

2. **Test isolation for the weekend-rule test (`test_19_weekend_claim_after_r011_finalized`)**
   - **Issue**: A Member 3 test intended to isolate `R011` (weekend manager note) reused an employee ID and date (`E01` on `2026-01-10`) across meal claims, causing `R001`'s SQL daily meal cap to interfere.
   - **Detection**: The test failed during integration verification because the cumulative daily meal total crossed INR 800.
   - **Correction**: Updated `C019C` in `member3/tests/test_decision_engine.py` (commit `7acfa1c`) to use a dedicated `employee_id="E03"`.

3. **Member 3 import path from the project root**
   - **Issue**: Member 3 modules import `from database...` and `from engine...` assuming `member3/` is on `sys.path`, which fails when invoked from the repository root (`src/integration.py`).
   - **Detection**: Caught during pre-integration review of `member3/` package structure against root `src/`.
   - **Correction**: `src/integration.py` inserts `PROJECT_ROOT / "member3"` into `sys.path` prior to importing `engine.decision_engine`.
