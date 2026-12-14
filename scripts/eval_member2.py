"""Score extraction, retrieval and text checks on the hand-written dev claims."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from claimcheck.extract import extract  # noqa: E402
from claimcheck.judge import judge  # noqa: E402
from claimcheck.llm import LLMClient  # noqa: E402
from claimcheck.models import ClaimForm  # noqa: E402
from claimcheck.retrieve import RuleRetriever, build_queries, load_policy, words  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data" / "member2_dev" / "claims.txt"
BILL_FIELDS = ["vendor", "bill_number", "date", "time", "amount", "category", "gst_number", "nights"]
FINDINGS = ["airport_trip", "has_alcohol", "approval_evidence", "business_purpose"]


def load_claims(path: Path = DATA) -> list[tuple[ClaimForm, str, dict]]:
    claims = []
    for block in path.read_text().split("\n=== ")[1:]:
        head, rest = block.split("--- bill\n")
        bill, expect = rest.split("--- expect\n")
        claim_id, purpose, note = head.strip("\n").split("\n")
        form = ClaimForm(
            claim_id=claim_id,
            employee_id="DEV",
            trip_purpose=purpose.removeprefix("purpose:").strip(),
            manager_note=note.removeprefix("note:").strip(),
        )
        claims.append((form, bill, json.loads(expect)))
    return claims


def same(got, want) -> bool:
    if isinstance(got, str) and isinstance(want, str):
        return got.casefold() == want.casefold()
    return got == want


def score(label: str, results: list[dict], claims: list, fields: list[str]) -> None:
    print(f"\n{label}")
    for field in fields:
        wrong = [
            f"{form.claim_id} got {got[field]!r} want {want[field]!r}"
            for got, (form, _, want) in zip(results, claims, strict=True)
            if not same(got[field], want[field])
        ]
        print(f"  {field:18} {len(claims) - len(wrong)}/{len(claims)}")
        for line in wrong:
            print(f"      {line}")


def score_retrieval(label: str, found: list[set[int]], claims: list) -> None:
    needed = [set(want["rules"]) for _, _, want in claims]
    hit = sum(len(f & n) for f, n in zip(found, needed, strict=True))
    misses = [
        f"{c[0].claim_id}:{sorted(n - f)}" for f, n, c in zip(found, needed, claims, strict=True) if n - f
    ]
    average = sum(map(len, found)) / len(found)
    print(f"  {label:24} recall {hit}/{sum(map(len, needed))}  rules returned {average:.1f}  missed {misses}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-llm", action="store_true", help="score only the fallback code")
    parser.add_argument("--claims", type=Path, default=DATA, help="claims file to score")
    args = parser.parse_args()
    claims, rules = load_claims(args.claims), load_policy()
    llm = None if args.no_llm else LLMClient.from_env()
    print(f"{len(claims)} claims from {args.claims.name}. LLM: {llm.model if llm else 'none'}")

    bills = [extract(text) for _, text, _ in claims]
    score("Extraction, regex only", [b.model_dump() for b in bills], claims, BILL_FIELDS)
    if llm:
        bills = [extract(text, llm) for _, text, _ in claims]
        print("\nAnswered by LLM:", sum(b.method == "llm" for b in bills), "of", len(bills))
        score("Extraction, LLM with checks", [b.model_dump() for b in bills], claims, BILL_FIELDS)

    print("\nRule retrieval")
    retriever = RuleRetriever(rules, llm)
    queries = [build_queries(form, bill) for (form, _, _), bill in zip(claims, bills, strict=True)]
    keyword = [
        {r.rule_no for r in rules if set(words(b.category or "")) & set(words(r.title))} for b in bills
    ]
    score_retrieval("keyword lookup", keyword, claims)
    raw = [{r.rule_no for r in retriever.search([text], 4)} for _, text, _ in claims]
    score_retrieval("bm25 on raw bill, top 4", raw, claims)
    for method in ["bm25"] + (["semantic", "hybrid"] if retriever.vectors is not None else []):
        for k in (1, 2):
            found = [{r.rule_no for r in retriever.search(q, k, method)} for q in queries]
            score_retrieval(f"{method}, top {k} each", found, claims)
    score_retrieval("all rules in prompt", [{r.rule_no for r in rules}] * len(claims), claims)

    runs = [("keywords", None, True)]
    if llm:
        runs += [("LLM without policy rules", llm, False), ("LLM with retrieved rules", llm, True)]
    for label, model, use_rules in runs:
        results = [
            judge(form, bill, text, retriever.search(q) if use_rules else [], model).model_dump()
            for (form, text, _), bill, q in zip(claims, bills, queries, strict=True)
        ]
        score(f"Text checks, {label}", results, claims, FINDINGS)


if __name__ == "__main__":
    main()
