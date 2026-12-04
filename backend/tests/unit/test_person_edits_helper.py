"""``vision.person_edits`` and ``vision.live_request`` without a database (SQL shape only).

The behaviour on PostgreSQL is covered by ``tests/integration/test_reread_ai.py`` and
``tests/integration/test_remerge_stored_ai.py``. Synthetic ids only.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from reconbench_app.ai import vision
from sqlalchemy.dialects import postgresql


class _Connection:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.statements: list[str] = []

    def scalar(self, statement: Any) -> Any:
        self.statements.append(
            str(statement.compile(dialect=postgresql.dialect()))  # type: ignore[no-untyped-call]
        )
        return self.answers.pop(0)


def test_person_edits_adds_manual_versions_and_person_marks() -> None:
    connection = _Connection(1, 2)
    count = vision.person_edits(connection, uuid4(), uuid4(), uuid4())  # type: ignore[arg-type]
    assert count == 3
    versions, marks = connection.statements
    assert "extraction_method" in versions and "reading_method" in versions
    for needle in ("verification =", "verified_by IS NOT NULL", "source =", "origin ="):
        assert needle in marks


def test_person_edits_treats_missing_counts_as_zero() -> None:
    assert vision.person_edits(_Connection(None, None), uuid4(), uuid4(), uuid4()) == 0  # type: ignore[arg-type]


def test_live_request_default_ignores_the_consensus_run() -> None:
    connection = _Connection(None)
    assert vision.live_request(connection, uuid4(), uuid4()) is False  # type: ignore[arg-type]
    assert "consensus_run" not in connection.statements[0]


def test_live_request_finished_runs_end_looks_at_the_consensus_run() -> None:
    connection = _Connection(True)
    assert (
        vision.live_request(connection, uuid4(), uuid4(), finished_runs_end=True)  # type: ignore[arg-type]
        is True
    )
    sql = connection.statements[0]
    assert "consensus_run" in sql and "apply_outcome" in sql
