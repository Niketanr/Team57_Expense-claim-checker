"""Find the policy rules that matter for a claim.

Each claim becomes a few short questions (its category, its purpose, its problems). Each question
is searched separately and the results are joined, so one topic cannot crowd out another.
"""

import logging
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np

from claimcheck.llm import LLMClient, LLMError
from claimcheck.models import ClaimForm, ExtractedBill, Rule

log = logging.getLogger(__name__)
POLICY_PATH = Path(__file__).resolve().parent.parent / "policy" / "policy.md"
STOP_WORDS = set(
    "a an and are as at be by for from if in is it of on or per than that the this to with".split()
)
CATEGORY_QUERY = {
    "meal": "meals food expense",
    "cab": "cabs taxi trip",
    "hotel": "hotels room per night",
    "train": "train public transport ticket",
}


def load_policy(path: Path = POLICY_PATH) -> list[Rule]:
    """Read lines such as '3. Hotels: Maximum ...'. New rules need no code change here."""
    rules = [
        Rule(rule_no=int(no), title=title.strip(), text=text.strip())
        for no, title, text in re.findall(r"^(\d+)\.\s+([^:\n]+):\s*(.+)$", path.read_text(), re.M)
    ]
    if not rules:
        raise ValueError(f"No numbered rules found in {path}")
    if len({rule.rule_no for rule in rules}) != len(rules):
        raise ValueError(f"Duplicate rule numbers in {path}")
    return rules


def words(text: str) -> list[str]:
    """Lower-case words without common ones, and with a plural 's' removed."""
    found = re.findall(r"[a-z]+|\d+", text.lower().replace(",", ""))
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found if w not in STOP_WORDS]


def build_queries(form: ClaimForm, bill: ExtractedBill) -> list[str]:
    queries = [CATEGORY_QUERY.get(bill.category or "", "expense")]
    queries.append(f"business purpose official {form.trip_purpose}")
    if bill.category in ("meal", "hotel") or form.manager_note.strip():
        queries.append("manager prior approval evidence")
    if bill.issues:
        problems = " ".join(issue.replace("_", " ") for issue in bill.issues)
        queries.append(f"missing unclear details {problems}")
    return queries


class RuleRetriever:
    """BM25 word search, optionally combined with embedding search."""

    def __init__(self, rules: list[Rule], llm: LLMClient | None = None):
        self.rules = rules
        self.docs = [Counter(words(f"{rule.title} {rule.text}")) for rule in rules]
        self.avg_len = sum(sum(doc.values()) for doc in self.docs) / len(self.docs)
        self.llm = llm
        self.vectors: np.ndarray | None = None
        if llm and llm.embed_model:
            try:
                texts = [f"search_document: {rule.title}: {rule.text}" for rule in rules]
                self.vectors = self._unit(llm.embed(texts))
            except LLMError as err:
                log.warning("Embeddings unavailable, using word search only: %s", err)

    @staticmethod
    def _unit(vectors: list[list[float]]) -> np.ndarray:
        array = np.array(vectors, dtype=float)
        return array / np.linalg.norm(array, axis=1, keepdims=True)

    def bm25(self, query: str) -> list[int]:
        """Rule positions with at least one matching word, best first."""
        scores = [0.0] * len(self.rules)
        for word in set(words(query)):
            containing = sum(word in doc for doc in self.docs)
            if not containing:
                continue
            rarity = math.log(1 + (len(self.docs) - containing + 0.5) / (containing + 0.5))
            for i, doc in enumerate(self.docs):
                length = 0.25 + 0.75 * sum(doc.values()) / self.avg_len
                scores[i] += rarity * doc[word] * 2.5 / (doc[word] + 1.5 * length)
        return [i for i in np.argsort(scores)[::-1].tolist() if scores[i] > 0]

    def semantic(self, query: str) -> list[int]:
        if self.vectors is None or self.llm is None:
            return []
        try:
            query_vector = self._unit(self.llm.embed([f"search_query: {query}"]))[0]
        except LLMError as err:
            log.warning("Query embedding failed, using word search only: %s", err)
            return []
        return np.argsort(self.vectors @ query_vector)[::-1].tolist()

    def hybrid(self, query: str) -> list[int]:
        """Join both rankings with reciprocal rank fusion."""
        scores: Counter[int] = Counter()
        for ranking in (self.bm25(query), self.semantic(query)):
            for rank, i in enumerate(ranking):
                scores[i] += 1 / (60 + rank)
        return [i for i, _ in scores.most_common()]

    def search(self, queries: list[str], per_query: int = 2, method: str = "bm25") -> list[Rule]:
        rank = {"bm25": self.bm25, "semantic": self.semantic, "hybrid": self.hybrid}[method]
        found = {i for query in queries for i in rank(query)[:per_query]}
        return sorted((self.rules[i] for i in found), key=lambda rule: rule.rule_no)
