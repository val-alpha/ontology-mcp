"""Tests for lexical retrieval, RRF merge, and coverage."""

from ontology_mcp.search import Hit, content_tokens, coverage, retrieve_hits, rrf_merge


def hit(id: str, name: str, description: str = "", synonyms: list[str] | None = None,
        certified: bool = False, kind: str = "term") -> Hit:
    return Hit(
        id=id, kind=kind, name=name, description=description,
        synonyms=synonyms or [], certified=certified, payload={},
    )


def test_tokenize_filters_stopwords():
    tokens = content_tokens("What was revenue per region in June?")
    assert "revenue" in tokens and "june" in tokens
    assert "what" not in tokens and "in" not in tokens


def test_exact_name_ranks_first():
    hits = [
        hit("t1", "Revenue", "money collected"),
        hit("t2", "Invoice", "billing document"),
    ]
    ranked = retrieve_hits("revenue", hits)
    assert ranked[0].id == "t1"


def test_synonym_match_finds_term():
    hits = [hit("t1", "Revenue", "money collected", synonyms=["omzet", "pendapatan"])]
    ranked = retrieve_hits("omzet bulan juni", hits)
    assert ranked and ranked[0].id == "t1"


def test_description_match_finds_term():
    hits = [hit("t1", "Invoice Line", "a single billed item with extendedprice")]
    ranked = retrieve_hits("billed item", hits)
    assert ranked and ranked[0].id == "t1"


def test_certified_leads_on_ties():
    hits = [
        hit("a", "Revenue", "total sales"),
        hit("b", "Revenue", "total sales", certified=True),
    ]
    ranked = retrieve_hits("revenue", hits)
    assert ranked[0].id == "b"


def test_rrf_merges_rankings():
    fused = rrf_merge([{"a": 3.0, "b": 1.0}, {"b": 2.0}])
    assert fused["b"] > fused["a"]


def test_coverage_reports_missing_words():
    hits = [hit("t1", "Revenue", "total sales", synonyms=["omzet"])]
    report = coverage("omzet per wilayah juni", hits)
    assert "omzet" in report["covered"]
    assert "wilayah" in report["missing"]
    assert 0 < report["coverage"] < 1


def test_empty_query_returns_nothing():
    assert retrieve_hits("", [hit("t1", "Revenue")]) == []
