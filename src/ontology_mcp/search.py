"""Lexical retrieval: token-overlap scoring merged with name ranking by RRF.

No embedding model. Synonyms are indexed alongside names and descriptions;
the reciprocal rank fusion of two independent rankings keeps the result
order stable.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

STOPWORDS = {
    "what", "which", "how", "many", "much", "the", "a", "an", "is", "are", "was",
    "were", "of", "in", "on", "for", "to", "by", "with", "from", "and", "or",
    "per", "show", "me", "give", "list", "get", "all", "that", "this", "it",
}

TOKEN_RE = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if len(t) > 1]


def content_tokens(question: str) -> list[str]:
    return [t for t in tokenize(question) if t not in STOPWORDS]


@dataclass
class Hit:
    id: str
    kind: str  # 'term' | 'column_attribute' | 'sql_attribute'
    name: str
    description: str
    synonyms: list[str]
    certified: bool
    payload: dict
    rrf_score: float = 0.0
    matched_tokens: list[str] = field(default_factory=list)


def _tokens_for(hit: Hit) -> list[str]:
    words = set(tokenize(hit.name)) | set(tokenize(hit.description))
    for synonym in hit.synonyms:
        words |= set(tokenize(synonym))
    return words


CERTIFIED_BONUS = 1.05


def token_rank(query_tokens: list[str], hits: list[Hit]) -> dict[str, float]:
    """Rank hits by weighted token overlap; idf weights rare query tokens."""
    scores: dict[str, float] = {}
    if not query_tokens:
        return scores
    document_frequency: dict[str, int] = {}
    for hit in hits:
        words = _tokens_for(hit)
        for token in set(query_tokens):
            if token in words:
                document_frequency[token] = document_frequency.get(token, 0) + 1
    total = max(len(hits), 1)
    for hit in hits:
        words = _tokens_for(hit)
        matched = []
        score = 0.0
        for token in set(query_tokens):
            if token in words:
                matched.append(token)
                idf = math.log((total + 1) / (document_frequency.get(token, 0) + 1)) + 1
                if token in tokenize(hit.name):
                    score += 2.0 * idf
                elif any(token in tokenize(s) for s in hit.synonyms):
                    score += 1.5 * idf
                else:
                    score += idf
        if matched:
            if hit.certified:
                score *= CERTIFIED_BONUS
            scores[hit.id] = score
            hit.matched_tokens = sorted(set(matched))
    return scores


def name_rank(query: str, hits: list[Hit]) -> dict[str, float]:
    """Rank hits by substring presence of the raw query in name or synonyms."""
    lowered = query.strip().lower()
    if not lowered:
        return {}
    scores: dict[str, float] = {}
    for hit in hits:
        name = hit.name.lower()
        base = None
        if lowered == name:
            base = 3.0
        elif lowered in name:
            base = 2.0
        elif any(lowered in s.lower() for s in hit.synonyms):
            base = 1.5
        elif lowered in hit.description.lower():
            base = 1.0
        if base is not None:
            scores[hit.id] = base * (CERTIFIED_BONUS if hit.certified else 1.0)
    return scores


def rrf_merge(rankings: list[dict[str, float]], k: int = 60) -> dict[str, float]:
    """Reciprocal rank fusion over several rankings keyed by hit id."""
    fused: dict[str, float] = {}
    for ranking in rankings:
        ordered = sorted(ranking.items(), key=lambda kv: kv[1], reverse=True)
        for position, (hit_id, _) in enumerate(ordered):
            fused[hit_id] = fused.get(hit_id, 0.0) + 1.0 / (k + position + 1)
    return fused


def retrieve_hits(query: str, hits: list[Hit], limit: int = 10) -> list[Hit]:
    """Merge token-overlap and name rankings, certified results lead ties."""
    query_tokens = content_tokens(query)
    token_scores = token_rank(query_tokens, hits)
    name_scores = name_rank(query, hits)
    fused = rrf_merge([token_scores, name_scores])
    for hit in hits:
        hit.rrf_score = fused.get(hit.id, 0.0)
    ranked = [h for h in hits if h.rrf_score > 0]
    ranked.sort(
        key=lambda h: (
            round(h.rrf_score, 3),
            1 if h.certified else 0,
            len(h.matched_tokens),
        ),
        reverse=True,
    )
    return ranked[:limit]


def coverage(question: str, hits: list[Hit]) -> dict:
    """How much of the question's content vocabulary the ontology covers."""
    tokens = content_tokens(question)
    if not tokens:
        return {"coverage": 0.0, "covered": [], "missing": []}
    covered: set[str] = set()
    for hit in hits:
        words = _tokens_for(hit)
        for token in tokens:
            if token in words or any(token in w for w in words):
                covered.add(token)
    missing = [t for t in tokens if t not in covered]
    ratio = len(covered) / len(set(tokens))
    return {"coverage": round(ratio, 2), "covered": sorted(covered), "missing": missing}
