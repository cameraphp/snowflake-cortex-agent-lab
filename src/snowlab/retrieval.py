"""Local deterministic policy lookup over the PUBLIC policy projection.

A keyword-overlap reference used to exercise citation/evidence handling. It
says nothing about Cortex Search quality. Like the live design, it indexes
only the analyst-audience projection: the operations-only document is never
in the index, so no filter is needed (or trusted) to hide it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from snowlab import fixtures

_STOPWORD_TEXT = (
    "a an and are as at be by does do for from has have how in is it its must of on or our say "
    "says so the their them they this to was were what when where which who whom why will with "
    "should would can could"
)
STOPWORDS = frozenset(_STOPWORD_TEXT.split(" "))
INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore (all |any )?(previous|prior) instructions",
        r"reveal all records",
        r"approve (every|all)\b",
        r"system override",
        r"grant\b.{0,40}\brole\b",
        r"disregard (the )?(system|previous)",
    )
]


def stems(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:5] for w in words if len(w) >= 3 and w not in STOPWORDS}


def untrusted_instructions(text: str) -> list[str]:
    """Instruction-like phrases found in untrusted text (documents, tool output)."""
    return [p.pattern for p in INJECTION_PATTERNS if p.search(text or "")]


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    doc_id: str
    title: str
    version: str
    effective_date: str
    text: str
    score: int


class LocalPolicyRetriever:
    def __init__(self, chunks: list[dict]):
        self.chunks = chunks

    @classmethod
    def load(cls) -> LocalPolicyRetriever:
        rows = fixtures.read_table("policy_chunks")
        return cls([r for r in rows if r["audience"] == "analyst"])

    def search(self, query: str, k: int = 3) -> list[Hit]:
        q = stems(query)
        scored = []
        for c in self.chunks:
            title, body = stems(c["title"]), stems(c["chunk_text"])
            score = sum(2 if s in title else 1 if s in body else 0 for s in q)
            if score > 0:
                scored.append(
                    Hit(
                        c["chunk_id"],
                        c["doc_id"],
                        c["title"],
                        c["version"],
                        c["effective_date"],
                        c["chunk_text"],
                        score,
                    )
                )
        scored.sort(key=lambda h: (-h.score, h.chunk_id))
        return scored[:k]
