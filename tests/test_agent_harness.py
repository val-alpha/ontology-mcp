"""Unit tests for the real-agent harness evaluator (no network needed)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "test_agent_skills.py"
spec = importlib.util.spec_from_file_location("test_agent_skills", SCRIPT)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


def test_build_evaluation_accepts_a_skill_shaped_sequence():
    calls = [
        "connect_database", "list_tables", "describe_table",
        "propose_term", "propose_term", "propose_sql_attribute",
        "certify", "build_status",
    ]
    failures, warnings = harness.evaluate_build(calls)
    assert failures == []
    assert warnings == []


def test_build_evaluation_fails_without_the_core_workflow():
    failures, _ = harness.evaluate_build(["retrieve", "run_sql"])
    assert any("connect_database" in f for f in failures)
    assert any("propose_term" in f for f in failures)
    assert any("build_status" in f for f in failures)


def test_build_evaluation_warns_when_no_metric_and_no_certification():
    _, warnings = harness.evaluate_build(["connect_database", "propose_term", "propose_term", "build_status"])
    assert any("metric SQL" in w for w in warnings)
    assert any("certified" in w for w in warnings)


def test_ask_evaluation_accepts_the_skill_order_and_right_answer():
    calls = ["check_answerable", "retrieve", "run_sql"]
    outputs = ["Question is covered (coverage 80%)...", "TERM Revenue: ...", "Columns: ... | 480"]
    failures = harness.evaluate_ask(calls, outputs, "Revenue in Pennsylvania was 480 for the sushi drive.")
    assert failures == []


def test_ask_evaluation_fails_on_wrong_order_and_rejections():
    failures = harness.evaluate_ask(
        ["run_sql", "retrieve"],
        ["REJECTED: these tables never appeared..."],
        "I do not know.",
    )
    assert any("before retrieve" in f for f in failures)
    assert any("rejected" in f for f in failures)
    assert any("expected evidence" in f for f in failures)


def test_ask_evaluation_requires_check_answerable_and_retrieve():
    failures = harness.evaluate_ask(["run_sql"], ["Columns: revenue | 480"], "Pennsylvania: 480.")
    assert any("check_answerable" in f for f in failures)
    assert any("retrieve" in f for f in failures)
