"""The one function teammates call: claim form and bill text in, analysis out."""

import logging

from claimcheck.extract import extract
from claimcheck.judge import judge
from claimcheck.llm import LLMClient
from claimcheck.models import ClaimAnalysis, ClaimForm
from claimcheck.retrieve import RuleRetriever, build_queries, load_policy

log = logging.getLogger(__name__)


def analyse_claim(
    form: ClaimForm,
    bill_text: str,
    llm: LLMClient | None = None,
    retriever: RuleRetriever | None = None,
) -> ClaimAnalysis:
    """Extract the bill, retrieve its policy rules and answer the questions that need reading.

    Pass a retriever when handling many claims, so the policy is loaded only once.
    """
    retriever = retriever or RuleRetriever(load_policy())
    bill = extract(bill_text, llm)
    rules = retriever.search(build_queries(form, bill))
    findings = judge(form, bill, bill_text, rules, llm)
    log.info(
        "claim=%s extraction=%s checks=%s rules=%s issues=%s",
        form.claim_id,
        bill.method,
        findings.method,
        [r.rule_no for r in rules],
        bill.issues,
    )
    return ClaimAnalysis(
        claim_id=form.claim_id, employee_id=form.employee_id, bill=bill, rules=rules, findings=findings
    )
