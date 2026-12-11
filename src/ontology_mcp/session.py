"""Per-session state: which catalog tables the agent has been shown.

`run_sql` refuses tables that never surfaced through retrieve or
describe_table in the same session, so the agent cannot query tables it
invented.
"""

from __future__ import annotations

DEFAULT_SESSION = "default"

_shown: dict[str, set[str]] = {}


def mark_shown(session_id: str, table_keys: list[str]) -> None:
    session = _shown.setdefault(session_id, set())
    for key in table_keys:
        session.add(key.lower())


def was_shown(session_id: str, table_key: str) -> bool:
    return table_key.lower() in _shown.get(session_id, set())


def shown_tables(session_id: str) -> set[str]:
    return set(_shown.get(session_id, set()))


def mark_shown_tables(session_id: str, table_keys: list[str]) -> None:
    """Ground tables under both their qualified and bare name.

    The gate compares the names as they appear in the agent's SQL, so a
    table surfaced once (by describe_table, retrieve, or find_join_path)
    must be queryable with or without its schema prefix.
    """
    expanded: list[str] = []
    for key in table_keys:
        expanded.append(key)
        bare = key.rsplit(".", 1)[-1]
        if bare != key:
            expanded.append(bare)
    mark_shown(session_id, expanded)
