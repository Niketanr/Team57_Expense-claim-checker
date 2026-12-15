# System Architecture — Expense Claim Checker (Team 57)

## 1. Overview

The **Expense Claim Checker** is a modular, three-layer AI-assisted expense validation system combining:

1. **Member 1 (`src/`)**: Synthetic dataset generation, development/sealed-test splitting, deterministic baseline rules, evaluation tooling, and the FastAPI application (`src/api.py`) + integration adapter (`src/integration.py`).
2. **Member 2 (`claimcheck/`)**: Structured bill extraction (OpenAI-compatible LLM with deterministic regex fallback), quote-grounded text analysis (alcohol, airport trip, manager approval, business purpose), and multi-query BM25/hybrid RAG policy retrieval over `policy/policy.md`.
3. **Member 3 (`member3/`)**: PostgreSQL 16 relational persistence (`claims`, `bills`, `rules`, `decisions`, `audit_logs`), database-driven policy engine (`DecisionEngine`), SQL `GROUP BY` daily meal cap calculation, database-level duplicate bill enforcement, atomic decision + audit transactions, and 50,000-record indexing benchmarks.

---

## 2. End-to-End System Workflow

```mermaid
flowchart TD
    Client["Client / Reviewer Request (POST /claims/submit)"] --> API["Member 1: FastAPI (src/api.py)"]
    API -->|"Validate ClaimInput (Pydantic)"| Adapter["Integration Adapter (src/integration.py)"]

    Adapter -->|"ClaimForm + bill_text"| Pipeline["Member 2: analyse_claim (claimcheck/pipeline.py)"]

    subgraph M2["Member 2: Extraction, RAG & Text Checks"]
        Extract["Bill Extraction (extract.py)"]
        LLM["LLMClient (llm.py)\nOpenAI-compatible API"]
        Regex["Regex Fallback (parse.py)\nTotals, GST, Dates, Nights"]
        Retrieve["BM25 / Hybrid RAG (retrieve.py)\nover policy/policy.md"]
        Judge["Text Checks (judge.py)\nAlcohol, Airport, Approval, Purpose"]

        Extract <-->|"JSON schema + appears_in() check"| LLM
        Extract -->|"Gap-fill or fallback"| Regex
        Extract --> Retrieve
        Retrieve --> Judge
        Judge <-->|"Quote-verified YesNo / Purpose"| LLM
    end

    Pipeline --> M2
    M2 -->|"ClaimAnalysis (ExtractedBill, Rules, TextFindings)"| Adapter
    Adapter -->|"Mapped claim_data + bill_data"| Engine["Member 3: DecisionEngine (member3/engine/decision_engine.py)"]

    subgraph M3["Member 3: Policy Engine & PostgreSQL 16"]
        RulesDB["Load Active & Finalized Rules\n(rules table: R001-R010)"]
        Savepoint["Nested Savepoint Bill Insert\n(uq_bills_duplicate_identity -> R005)"]
        MealSQL["SQL GROUP BY Daily Meal Cap\n(policy_checks.py -> R001)"]
        Checks["Deterministic Policy Checks\n(R002-R010 + extensible R011-R013)"]
        Tx["Single SQLAlchemy Transaction\n(decisions + audit_logs)"]

        Engine --> RulesDB
        Engine --> Savepoint
        Engine --> MealSQL
        Engine --> Checks
        RulesDB --> Tx
        Savepoint --> Tx
        MealSQL --> Tx
        Checks --> Tx
        Tx --> PG[("PostgreSQL 16\nclaims, bills, rules,\ndecisions, audit_logs")]
    end

    Tx -->|"claim_id, decision, rule_number, reason, IDs"| Adapter
    Adapter -->|"Combined JSON payload"| API
    API -->|"HTTP 200 / 422 / 500"| Client
```

---

## 3. Team Member Responsibilities

| Member | Primary Modules | Core Responsibilities |
|--------|------------------|-----------------------|
| **Member 1** | `src/data_generator.py`, `src/data_splitter.py`, `src/decision_rules.py`, `src/baseline.py`, `src/evaluation.py`, `src/api.py`, `src/integration.py`, `scripts/generate_predictions.py` | Synthetic 120-claim dataset (80 dev / 40 sealed test), deterministic baseline & evaluation metrics, FastAPI HTTP layer, and end-to-end integration adapter. |
| **Member 2** | `claimcheck/extract.py`, `claimcheck/parse.py`, `claimcheck/llm.py`, `claimcheck/retrieve.py`, `claimcheck/judge.py`, `claimcheck/pipeline.py`, `claimcheck/models.py`, `scripts/eval_member2.py` | LLM bill field extraction with exact-substring validation (`appears_in()`), regex/keyword fallbacks, BM25 & optional embedding policy retrieval, and quote-grounded text judgement. |
| **Member 3** | `member3/database/*`, `member3/engine/*`, `member3/performance/*`, `member3/tests/*` | PostgreSQL 16 schema, rule seeding, SQL daily meal cap aggregation, duplicate bill unique index, deterministic `DecisionEngine`, atomic decision + audit logging, 50k history generator, and index query-plan scripts. |

---

## 4. Component Deep Dive

### 4.1 LLM Bill Extraction, JSON Validation & Regex Fallback (`claimcheck/`)

- **Structured LLM Extraction (`extract.py`, `llm.py`)**: `LLMClient.ask` sends prompts with `response_format={"type": "json_schema", ...}` (`temperature=0`) and validates responses directly into Pydantic models (`CopiedFields`, `YesNo`, `Purpose`). Responses are cached under `.cache/llm/` and transient HTTP errors (`408`, `429`, `5xx`) use bounded exponential backoff (`MAX_WAIT_SECONDS = 65`).
- **Hallucination Guard (`appears_in`)**: Every `vendor`, `bill_number`, `date_text`, and `time_text` returned by the LLM is checked against the original bill text using whitespace-normalized whole-word matching (`appears_in`). Invented values are dropped (`None`).
- **Regex Fallback (`parse.py`, `extract_with_regex`)**: Regardless of LLM availability, deterministic parsers extract `gst_number` (`find_gst`), `amount` and ambiguity flags (`find_total` -> `unclear_total`), and hotel duration (`find_nights`). If `LLMClient.from_env()` returns `None` or raises `LLMError`, extraction falls back completely to `extract_with_regex()` and text checks fall back to `judge_with_keywords()`.

### 4.2 RAG Policy Retrieval (`claimcheck/retrieve.py`)

- Parses numbered rules dynamically from `policy/policy.md` via `load_policy()`.
- `build_queries()` generates up to four focused queries per claim (category, business purpose, approval evidence if meal/hotel/manager note, and missing/unclear `bill.issues`) so one topic does not crowd out others.
- `RuleRetriever` defaults to **BM25** (`search(..., per_query=2, method="bm25")`) and optionally supports **semantic** cosine ranking and **hybrid** Reciprocal Rank Fusion (`1 / (60 + rank)`) when `LLM_EMBED_MODEL` is configured.

### 4.3 PostgreSQL Database & Decision Engine (`member3/`)

- **Dynamic Rule Configuration**: `load_active_rules()` loads `rules WHERE is_active = TRUE AND is_finalized = TRUE ORDER BY priority ASC, rule_number ASC`. Limits (`R001` INR 800, `R002` `21:00:00`, `R003` INR 4,000/night) live in PostgreSQL rather than hardcoded constants. Pending rules `R011`–`R013` are stored with `is_active = FALSE, is_finalized = FALSE` and are ignored until confirmed.
- **Duplicate Enforcement (`R005`)**: `DecisionEngine` inserts each bill inside a SQLAlchemy `SAVEPOINT` (`session.begin_nested()`). PostgreSQL's partial unique index `uq_bills_duplicate_identity` raises `SQLSTATE 23505` on matching `(LOWER(TRIM(vendor)), LOWER(TRIM(bill_number)), expense_date, amount)`, which rolls back only the savepoint and lets the outer transaction persist `REJECT` (`R005`).
- **SQL Daily Meal Cap (`R001`)**: `calculate_daily_meal_total_sql()` runs a PostgreSQL `GROUP BY` query across all non-rejected claims for the same `employee_id` and `expense_date`.
- **Deterministic Precedence**:
  1. Confirmed `REJECT` (`R005`, `R008`, `R001` alcohol, `R009` travel dates, `R002` pre-9 PM non-airport cab)
  2. `NEEDS_MORE_INFO` (`R006` missing/unclear evidence, `R001`/`R003` over-limit without approval, `R010` missing approval evidence, finalized `R011`)
  3. `APPROVE` (all applicable mandatory checks satisfied)

### 4.4 FastAPI Integration (`src/api.py` & `src/integration.py`)

`src/integration.py` adds `member3/` to `sys.path`, reuses singleton `LLMClient`, `RuleRetriever`, and `DecisionEngine` instances (`get_components()`), maps `ClaimInput` -> Member 2 `ClaimForm` -> `analyse_claim()` -> `claim_data` + `bill_data` (serializing `amount` as a string so PostgreSQL `JSONB` receives valid JSON without `Decimal` serialization errors), and invokes `DecisionEngine.evaluate_claim(..., actor="integrated_api")`.
