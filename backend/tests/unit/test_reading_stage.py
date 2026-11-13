"""The one stage the web shows for a document's reading, and for a file's documents."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from reconbench_app.reading_state import DocumentStage, file_stage, stage_of

EARLY = datetime(2026, 11, 13, 9, 0, tzinfo=UTC)
LATE = datetime(2026, 11, 13, 9, 5, tzinfo=UTC)


@pytest.mark.parametrize(
    ("state", "needs_verification", "sent", "expected"),
    [
        ("waiting", False, False, "waiting_for_ai"),
        ("waiting", True, False, "waiting_for_ai"),
        ("waiting", False, True, "reading_with_ai"),
        ("waiting", True, True, "reading_with_ai"),
        ("failed", False, True, "ai_failed"),
        ("failed", True, False, "ai_failed"),
        ("ready", True, True, "needs_review"),
        ("ready", False, False, "ready"),
    ],
)
def test_stage_of(state: str, needs_verification: bool, sent: bool, expected: str) -> None:
    assert stage_of(state, needs_verification=needs_verification, sent=sent) == expected


def test_a_waiting_document_is_never_ready_whatever_the_rules_reading_says() -> None:
    for needs_verification in (True, False):
        for sent in (True, False):
            stage = stage_of("waiting", needs_verification=needs_verification, sent=sent)
            assert stage not in {"ready", "needs_review"}


def _stage(stage: str, since: datetime | None = None) -> DocumentStage:
    return DocumentStage(uuid4(), uuid4(), stage, since)


def test_a_file_shows_the_reading_still_in_progress_first() -> None:
    assert file_stage([]) is None
    assert file_stage([_stage("ready"), _stage("needs_review")]) == ("needs_review", None)
    assert file_stage([_stage("ready"), _stage("ai_failed")]) == ("ai_failed", None)
    assert file_stage(
        [_stage("ai_failed"), _stage("waiting_for_ai", LATE), _stage("waiting_for_ai", EARLY)]
    ) == ("waiting_for_ai", EARLY)
    assert file_stage([_stage("waiting_for_ai", EARLY), _stage("reading_with_ai", LATE)]) == (
        "reading_with_ai",
        LATE,
    )
