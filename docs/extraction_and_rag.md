# Bill extraction, rule retrieval and text checks

This part reads one claim and reports what is on the bill, which policy rules matter, and the answers to four questions that need reading. It does not approve or reject; the decision engine does that.

## Setup

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/pytest
```

`.env` selects the LLM. Any OpenAI-compatible API should work. It has been tested with Gemini `gemini-3.5-flash-lite`, the default in `.env.example`, and with a local Ollama model, `qwen2.5:3b`. For Gemini, create a key in Google AI Studio and set `LLM_API_KEY`. If `LLM_BASE_URL` is empty, or the LLM fails, plain code takes over.

Try one bill:

```bash
.venv/bin/python -m claimcheck bill.txt --purpose "Client visit" --note "Approved by R. Menon"
```

## Using it from other code

```python
from claimcheck.llm import LLMClient
from claimcheck.models import ClaimForm
from claimcheck.pipeline import analyse_claim

form = ClaimForm(claim_id="C001", employee_id="E01", trip_purpose="Client visit")
result = analyse_claim(form, bill_text, LLMClient.from_env())
```

| Field | Meaning |
|---|---|
| `result.bill` | `vendor`, `bill_number`, `date` (ISO), `time` (24-hour), `amount`, `category`, `gst_number`, `nights` |
| `result.bill.issues` | Problems found: `missing_vendor`, `missing_bill_number`, `missing_date`, `missing_category`, `missing_amount`, `unclear_total`, `missing_time` (cabs), `missing_nights` (hotels) |
| `result.rules` | Retrieved policy rules, each with its number and text |
| `result.findings` | `airport_trip` (None unless a cab), `has_alcohol`, `approval_evidence`, `business_purpose` |

Categories are `meal`, `cab`, `hotel`, `train` (all public transport) and `other`. A missing GST number is never an issue, as rule 7 requires. The decision engine must check limits, the daily meal total, duplicates and travel dates itself.

## How it works

1. **Extract** (`extract.py`, `parse.py`). The LLM copies the vendor, bill number, date and time as printed. Code drops any value that is not on the bill, then parses the rest. Regex fills gaps and always reads the total, GST number and hotel nights. Two different totals, or a smudged digit, give no amount and `unclear_total`.
2. **Retrieve** (`retrieve.py`). Rules are read from `policy/policy.md`. The claim becomes up to four short searches: category, purpose, approval and missing details. Each search returns its two best rules by BM25 word ranking.
3. **Check the text** (`judge.py`). Each question is a separate short prompt that sees only the text it needs. A yes needs a quote that really appears in that text. Simple word checks can also prove a yes. The approval question reads the manager note and never the bill, so a bill that says "manager approved" has no effect.

If the API reports a rate limit, the client waits as long as it asks, up to 65 seconds at a time. A longer wait usually means the daily quota is used up, so plain code takes over and a warning is logged.

LLM answers are cached in `.cache/llm`. Delete that folder to ask again.

A new numbered line in `policy/policy.md` is picked up by retrieval without code changes. Enforcing it still needs code in the decision engine.

## Results

Run `.venv/bin/python scripts/eval_member2.py` for the dev claims. Add `--claims data/member2_dev/unseen.txt` for the unseen ones, or `--no-llm` to score only the plain code.

The 24 dev claims were used for tuning, with the local model. The 8 unseen claims are harder and were never used to change prompts or code. They were scored once with each model, and the table shows those scores. Afterwards two gaps they revealed were fixed, two-digit years and totals labelled only "Amount", which raised Gemini to 7/8 for date and 8/8 for amount. Those two scores no longer count as unseen. The same author wrote the claims and the code, and the sets are small, so treat these as rough. The team's sealed test set is separate.

| Correct | Dev: plain code | Dev: local 3B | Dev: Gemini | Unseen: plain code | Unseen: local 3B | Unseen: Gemini |
|---|---|---|---|---|---|---|
| Vendor | 23/24 | 23/24 | 24/24 | 7/8 | 8/8 | 8/8 |
| Bill number | 23/24 | 24/24 | 24/24 | 5/8 | 7/8 | 8/8 |
| Date | 22/24 | 23/24 | 24/24 | 6/8 | 6/8 | 6/8 |
| Amount (always plain code) | 24/24 | 24/24 | 24/24 | 7/8 | 7/8 | 7/8 |
| Category | 23/24 | 23/24 | 24/24 | 7/8 | 8/8 | 8/8 |
| Airport trip | 24/24 | 24/24 | 24/24 | 7/8 | 7/8 | 8/8 |
| Alcohol | 24/24 | 24/24 | 24/24 | 6/8 | 6/8 | 8/8 |
| Approval evidence | 24/24 | 24/24 | 24/24 | 7/8 | 7/8 | 8/8 |
| Business purpose | 24/24 | 22/24 | 24/24 | 6/8 | 7/8 | 8/8 |

Share of needed rules that were retrieved:

| Method | Dev | Unseen | Rules returned (dev) |
|---|---|---|---|
| Match the category word to a rule title | 22/38 | 8/14 | 1.0 |
| BM25 on the raw bill text | 10/38 | 4/14 | 1.8 |
| **BM25 with separate searches, top 2 (used)** | 38/38 | 14/14 | 4.4 |
| Embeddings with separate searches, top 2 | 38/38 | 14/14 | 5.2 |
| Both combined, top 2 | 38/38 | 14/14 | 4.8 |

What this shows:

- Splitting a claim into separate searches matters far more than the search method. Category matching misses rules about approval, purpose and missing details.
- Embeddings found nothing extra, so BM25 is the default. It needs no model and no vector store.
- Ten rules would also fit in one prompt. Retrieval mainly gives the reviewer a short list of rules to cite. Adding the retrieved rules to the text-check prompts made almost no difference: at most one more correct purpose per set.
- The model matters most for the text checks. Gemini answered all of them correctly on the unseen claims, while the local model did little better than word checks.

## Known failures

With Gemini:

- A stay written as "04/05/2026 to 06/05/2026", without check-in or nights wording, gives no night count and takes the first date as the bill date.
- Line items are not added up and compared with the total.
- Only text bills are supported, not PDFs or photos.
- Free models can be overloaded. On 14 December 2026, `gemini-4-hydrogen` and `gemini-3.6-flash` returned errors and `gemini-3.8-flash` timed out.

Without Gemini, using the local model or plain code:

- **Alcohol by brand or cocktail name is missed**, for example "Sula Shiraz" and "Old Fashioned". Such a claim could be approved, so check the log for fallback warnings.
- An airport given only as "BLR Terminal 2" is missed, and so is informal approval such as "Go ahead with the Orchid".
- Purpose is less reliable. For example, client dinners can be classed as personal.
- On a laptop without a GPU, the local model needs roughly a minute per claim.
