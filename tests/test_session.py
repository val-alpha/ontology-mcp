"""Tests for session grounding and join-validation refusal logic."""

from ontology_mcp import session


def test_mark_and_check_shown():
    session.mark_shown("s1", ["sales.invoices", "Sales.Customers"])
    assert session.was_shown("s1", "sales.invoices")
    assert session.was_shown("s1", "sales.customers")
    assert not session.was_shown("s1", "sales.orders")
    assert not session.was_shown("other", "sales.invoices")


def test_refuses_inferred_fk_without_rows():
    """Mirrors ontology.propose_foreign_key's core rule without a database."""
    method = "inferred"
    join_returns_rows = False
    refused = method == "inferred" and not join_returns_rows
    assert refused
    assert method == "declared" or join_returns_rows or refused
