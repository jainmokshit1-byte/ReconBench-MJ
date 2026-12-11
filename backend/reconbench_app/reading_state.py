"""Waiting for reading (accuracy plan PD-2f, D103 Q3): which documents may be used.

A scanned invoice read with the switch on AI waits until its AI version is current
(``waiting``). When the AI reading fails, the failure is recorded (``failed`` with the
stated reason) and, in the same transaction, the document falls back to its rules reading
(``ready``, the reason kept): D-017 (owner, 16 Nov 2026) replaced D-011's "a person picks
Retry or Read with rules". The rules reading keeps its own review flags, so nothing it
read counts without the usual checks. Mapping, vendor resolution and reconciliation use
``ready`` documents only, so a run never blocks on a reading.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from reconbench_app.ai.task_contracts import RUN_CONSENSUS
from reconbench_app.db.metadata import metadata

READY: Final = "ready"
WAITING: Final = "waiting"
FAILED: Final = "failed"

# Stated reasons, shown in plain words on the document page.
NOT_QUEUED: Final = "AI_READING_NOT_QUEUED"
"""The reading could not be queued (call cap for one upload, or a queue error)."""
NOT_ELIGIBLE: Final = "AI_READING_NOT_ELIGIBLE"
"""The AI reader can't take this file (too many pages or too large)."""
PAGES_FAILED: Final = "AI_READING_PAGES_FAILED"
"""The page images for the reader could not be prepared."""
ANSWER_INVALID: Final = "AI_READING_ANSWER_INVALID"
"""The provider's answer did not pass the checks."""
MERGE_FAILED: Final = "AI_READING_MERGE_FAILED"
"""The checked answer could not be turned into a version."""

_DOCUMENTS = metadata.tables["document"]
_LOGGER = logging.getLogger(__name__)

RULES_FALLBACK = True
"""D-017: a failed AI reading falls back to rules at once. ``False`` keeps the D-011 flow
(``failed`` until a person picks Retry or Read with rules); tests of that flow use it."""

FallbackHook = Callable[[Connection, UUID, UUID], None]
"""``(connection, workspace_id, document_id)``: queue what a person's "Read with rules" queued
(vendor and link matching, the PO ledger, the invoice's reconciliation scope)."""
_fallback_hook: FallbackHook | None = None


def set_fallback_hook(hook: FallbackHook | None) -> None:
    """Each worker process registers how it queues the follow-up of a fallback (D-017)."""

    global _fallback_hook
    _fallback_hook = hook


def fall_back_failed(
    connection: Connection, documents: Iterable[tuple[UUID, UUID]] | None = None
) -> int:
    """Failed AI readings fall back to the rules reading (D-017): ``failed`` -> ``ready``.

    ``documents`` are ``(workspace_id, document_id)`` pairs; ``None`` takes every failed
    document (the sweep, for readings that failed before this rule). A ``ready`` document
    carries no failure code (``document_reading_state_ck``), so the reason is logged as the
    record of why. The follow-up is queued in the caller's transaction.
    """

    if not RULES_FALLBACK:
        return 0
    failed = sa.and_(_DOCUMENTS.c.reading_state == FAILED, _DOCUMENTS.c.withdrawn_at.is_(None))
    if documents is not None:
        pairs = list(documents)
        if not pairs:
            return 0
        failed = sa.and_(failed, sa.tuple_(_DOCUMENTS.c.workspace_id, _DOCUMENTS.c.id).in_(pairs))
    rows = connection.execute(
        sa.select(
            _DOCUMENTS.c.workspace_id, _DOCUMENTS.c.id, _DOCUMENTS.c.reading_failure_code
        ).where(failed)
    ).all()
    if not rows:
        return 0
    codes = {row[1]: row[2] for row in rows}
    # Only the documents this update changed (a person's Retry may have won the race).
    changed = connection.execute(
        sa.update(_DOCUMENTS)
        .where(failed, _DOCUMENTS.c.id.in_(list(codes)))
        .values(reading_state=READY, reading_failure_code=None, updated_at=sa.func.now())
        .returning(_DOCUMENTS.c.workspace_id, _DOCUMENTS.c.id)
    ).all()
    for workspace_id, document_id in changed:
        _LOGGER.info(
            "reading_rules_fallback workspace=%s document=%s failure=%s",
            workspace_id,
            document_id,
            codes.get(document_id),
        )
        if _fallback_hook is None:
            continue
        try:
            # A savepoint: a follow-up that can't be queued (already queued, queue down)
            # never undoes the caller's own work; the sweep and later runs catch up.
            with connection.begin_nested():
                _fallback_hook(connection, workspace_id, document_id)
        except Exception:  # noqa: BLE001 - logged; the state change stands
            _LOGGER.warning(
                "reading_rules_fallback_followup_not_queued document=%s", document_id, exc_info=True
            )
    return len(changed)


POSSIBLE_DUPLICATE: Final = "POSSIBLE_DUPLICATE"
"""Warning code of a PO/GRN held back as a possible second copy of an active document."""


def ready_clause(document: sa.Table = _DOCUMENTS) -> sa.ColumnElement[bool]:
    """The filter every mapping, vendor and reconciliation load applies.

    A PO/GRN with an open ``POSSIBLE_DUPLICATE`` warning is held out of linking and the
    PO ledger until a person removes one of the copies.
    """

    warning = metadata.tables["document_warning"]
    held = (
        sa.select(sa.literal(1))
        .where(
            warning.c.workspace_id == document.c.workspace_id,
            warning.c.document_id == document.c.id,
            warning.c.code == POSSIBLE_DUPLICATE,
            warning.c.resolved_at.is_(None),
        )
        .exists()
    )
    return sa.and_(document.c.reading_state == READY, ~held)


def _set(
    connection: Connection,
    workspace_id: UUID,
    document_id: UUID,
    *,
    state: str,
    failure_code: str | None,
    only_from: tuple[str, ...],
    bump_version: bool = False,
) -> bool:
    # ``only_from`` is the guard against a race; a worker's change never makes a
    # person's open screen stale, a person's action does (``bump_version``).
    values: dict[str, object] = {
        "reading_state": state,
        "reading_failure_code": failure_code,
        "updated_at": sa.func.now(),
    }
    if bump_version:
        values["version"] = _DOCUMENTS.c.version + 1
    result = connection.execute(
        sa.update(_DOCUMENTS)
        .where(
            _DOCUMENTS.c.workspace_id == workspace_id,
            _DOCUMENTS.c.id == document_id,
            _DOCUMENTS.c.reading_state.in_(only_from),
        )
        .values(**values)
    )
    return bool(result.rowcount)


def mark_waiting(
    connection: Connection,
    workspace_id: UUID,
    document_id: UUID,
    *,
    retry: bool = False,
    reread: bool = False,
) -> bool:
    """A new reading starts: from a fresh parse (any state), a person's Retry (``failed``)
    or a person's "Read again with AI" of a ``ready`` document (``reread``)."""

    only_from = (READY,) if reread else (FAILED,) if retry else (READY, WAITING, FAILED)
    return _set(
        connection,
        workspace_id,
        document_id,
        state=WAITING,
        failure_code=None,
        only_from=only_from,
        bump_version=retry or reread,
    )


def mark_failed(
    connection: Connection, workspace_id: UUID, document_id: UUID, failure_code: str
) -> bool:
    """The AI reading of a waiting document failed: recorded, then the rules reading is used
    (D-017)."""

    failed = _set(
        connection,
        workspace_id,
        document_id,
        state=FAILED,
        failure_code=failure_code[:80],
        only_from=(WAITING,),
    )
    if failed:
        fall_back_failed(connection, [(workspace_id, document_id)])
    return failed


def mark_ready(
    connection: Connection,
    workspace_id: UUID,
    document_id: UUID,
    *,
    by_person: bool = False,
    new_version: bool = False,
) -> bool:
    """The AI version is current (from ``waiting``), a person chose "Read with rules", or
    a fresh version read by rules only replaced the one that waited (``new_version``)."""

    return _set(
        connection,
        workspace_id,
        document_id,
        state=READY,
        failure_code=None,
        only_from=(WAITING, FAILED) if by_person or new_version else (WAITING,),
        bump_version=by_person,
    )


def mark_version_failed(
    connection: Connection, workspace_id: UUID, document_version_id: UUID, failure_code: str
) -> bool:
    """``mark_failed`` for the document whose *current* version is this one.

    A reading of an older version never changes the state of the document.
    """

    document_id = connection.scalar(
        sa.select(_DOCUMENTS.c.id).where(
            _DOCUMENTS.c.workspace_id == workspace_id,
            _DOCUMENTS.c.current_version_id == document_version_id,
            _DOCUMENTS.c.withdrawn_at.is_(None),
        )
    )
    if document_id is None:
        return False
    return mark_failed(connection, workspace_id, document_id, failure_code)


_FAIL_FINISHED = """UPDATE document AS d
SET reading_state = 'failed',
    reading_failure_code = left(
      CASE
        WHEN r.request_state = 'succeeded' THEN 'AI_READING_ANSWER_INVALID'
        ELSE coalesce(r.skip_code, r.error_code, 'AI_READING_FAILED')
      END,
      80
    ),
    updated_at = now()
FROM ai_request AS r
WHERE d.workspace_id = r.workspace_id
  AND d.current_version_id = r.subject_id
  AND d.withdrawn_at IS NULL
  AND d.reading_state = 'waiting'
  AND r.hook = 'h6_vision'
  AND NOT r.shadow
  AND (
    r.request_state IN ('skipped', 'released', 'failed', 'uncertain')
    -- An answer that did not pass the checks, or arrived after consent was revoked.
    OR (
      r.request_state = 'succeeded'
      AND r.apply_outcome IN ('discarded_invalid', 'discarded_revoked', 'not_applicable')
    )
  )
  AND NOT EXISTS (
    SELECT 1 FROM ai_request AS n
    WHERE n.workspace_id = r.workspace_id
      AND n.subject_id = r.subject_id
      AND n.hook = 'h6_vision'
      AND NOT n.shadow
      AND (n.created_at, n.id) > (r.created_at, r.id)
  )"""


def fail_finished_readings(connection: Connection, *, request_id: UUID) -> int:
    """Waiting documents whose latest AI reading ended without an answer become ``failed``.

    Called by every writer of a final request state (skip, release, finish, the lease
    sweep), in its transaction; the provider's own retries are over by then. An older
    request never fails a document a person retried, including in the gap before the
    page job creates the new request (KI-009), and a stale one (the version is no
    longer current) never touches it. Idempotent.
    """

    statement = _FAIL_FINISHED + " AND r.id = :request_id RETURNING d.workspace_id, d.id"
    rows = connection.execute(sa.text(statement), {"request_id": request_id}).all()
    fall_back_failed(connection, [(row[0], row[1]) for row in rows])
    return len(rows)


STALLED: Final = "AI_READING_STALLED"
"""Nothing is reading the document any more (a job gave up); a person picks next."""

_FAIL_STALLED = """UPDATE document AS d
SET reading_state = 'failed', reading_failure_code = :code, updated_at = now()
WHERE d.reading_state = 'waiting'
  AND d.withdrawn_at IS NULL
  AND d.updated_at < :cutoff
  AND NOT EXISTS (
    SELECT 1 FROM ai_request AS r
    WHERE r.workspace_id = d.workspace_id
      AND r.subject_id = d.current_version_id
      AND r.hook = 'h6_vision'
      AND NOT r.shadow
      AND r.request_state IN ('queued', 'reserved', 'sending')
  )
  AND NOT EXISTS (
    SELECT 1 FROM consensus_run AS c
    WHERE c.workspace_id = d.workspace_id
      AND c.document_version_id = d.current_version_id
      AND c.status = 'queued'
      AND (
        c.created_at >= :cutoff
        OR EXISTS (
          SELECT 1 FROM procrastinate_jobs AS j
          WHERE j.task_name = :merge_task
            AND j.args->>'consensus_run_id' = c.id::text
            AND (
              j.status = 'todo'
              OR (
                j.status = 'doing'
                AND EXISTS (
                  SELECT 1 FROM procrastinate_workers AS w
                  WHERE w.id = j.worker_id AND w.last_heartbeat >= :cutoff
                )
              )
            )
        )
      )
  )"""


def fail_stalled_readings(connection: Connection, *, cutoff: datetime) -> int:
    """Safety net for the AI sweep: a document still waiting since before ``cutoff`` with
    no live request and no live merge fails as ``AI_READING_STALLED``.

    A merge run counts as live while it is recent, or while its job still waits in the
    queue or runs on a worker with a recent heartbeat (KI-017: a busy general worker
    kept merge jobs waiting past the cutoff, and a restart then threw away AI answers
    that were already paid for). A job left running by a worker that is gone does not
    count, so the safety net still catches a lost merge.
    """

    rows = connection.execute(
        sa.text(_FAIL_STALLED + " RETURNING d.workspace_id, d.id"),
        {"code": STALLED, "cutoff": cutoff, "merge_task": RUN_CONSENSUS},
    ).all()
    fall_back_failed(connection, [(row[0], row[1]) for row in rows])
    return len(rows)


# One server-derived answer to "where is this document's reading?"; the web renders it
# and never guesses from several flags.
WAITING_FOR_AI: Final = "waiting_for_ai"
"""Waiting, and the provider has not been sent this reading yet (queue or budget)."""
READING_WITH_AI: Final = "reading_with_ai"
"""Waiting, and the reading was sent (the answer or its merge is still to come)."""
AI_FAILED: Final = "ai_failed"
NEEDS_REVIEW: Final = "needs_review"
STAGE_READY: Final = "ready"

# The stage a file shows for its documents: one still being read comes first.
_FILE_STAGE_ORDER: Final = (READING_WITH_AI, WAITING_FOR_AI, AI_FAILED, NEEDS_REVIEW, STAGE_READY)
PENDING_STAGES: Final = frozenset({READING_WITH_AI, WAITING_FOR_AI, AI_FAILED})
"""Stages in which the rules reading is preliminary: nothing counts until they end."""


def stage_of(state: str, *, needs_verification: bool, sent: bool) -> str:
    """The stage of one document; ``sent`` = its latest AI reading reached the provider."""

    if state == WAITING:
        return READING_WITH_AI if sent else WAITING_FOR_AI
    if state == FAILED:
        return AI_FAILED
    return NEEDS_REVIEW if needs_verification else STAGE_READY


@dataclass(frozen=True, slots=True)
class DocumentStage:
    document_id: UUID
    source_file_id: UUID | None
    stage: str
    since: datetime | None
    """When a waiting stage began (for elapsed time); ``None`` for a final stage."""
    proved: bool = False
    """Flagged for review, yet the current reconciliation case Matched this very version."""


# One row per invoice: its current case and whether the inputs changed since that run
# (migration 0013). A view, so it is not part of ``metadata``.
_CASE_VIEW: Final = sa.table(
    "v_case_current",
    sa.column("workspace_id"),
    sa.column("invoice_id"),
    sa.column("case_id"),
    sa.column("effective_status", sa.Text()),
    sa.column("is_stale", sa.Boolean()),
)
_MATCHED_STATUSES: Final = ("matched", "matched_flags")


def document_stages(
    connection: Connection,
    workspace_id: UUID,
    *,
    file_ids: Sequence[UUID] = (),
    document_ids: Sequence[UUID] = (),
) -> list[DocumentStage]:
    """Stages of the active documents whose current version came from ``file_ids``, or
    that are listed in ``document_ids``."""

    if not file_ids and not document_ids:
        return []
    version = metadata.tables["document_version"]
    request = metadata.tables["ai_request"]
    case = metadata.tables["recon_case"]
    # A hold, a rejection or an approval replaces the status, a changed input marks the
    # case stale, and an edit makes a new version: none of those counts as proved.
    matched = sa.exists(
        sa.select(sa.literal(1))
        .select_from(_CASE_VIEW.join(case, case.c.id == _CASE_VIEW.c.case_id))
        .where(
            _CASE_VIEW.c.workspace_id == _DOCUMENTS.c.workspace_id,
            _CASE_VIEW.c.invoice_id == _DOCUMENTS.c.id,
            _CASE_VIEW.c.effective_status.in_(_MATCHED_STATUSES),
            _CASE_VIEW.c.is_stale.is_(False),
            case.c.invoice_version_id == _DOCUMENTS.c.current_version_id,
        )
        .correlate(_DOCUMENTS)
    )
    latest = (
        sa.select(request.c.sent_at, request.c.created_at)
        .where(
            request.c.workspace_id == _DOCUMENTS.c.workspace_id,
            request.c.subject_id == _DOCUMENTS.c.current_version_id,
            request.c.hook == "h6_vision",
            ~request.c.shadow,
        )
        .order_by(request.c.created_at.desc(), request.c.id.desc())
        .limit(1)
        .correlate(_DOCUMENTS)
        .lateral("latest_request")
    )
    rows = connection.execute(
        sa.select(
            _DOCUMENTS.c.id,
            version.c.source_file_id,
            _DOCUMENTS.c.reading_state,
            _DOCUMENTS.c.needs_verification,
            _DOCUMENTS.c.updated_at,
            latest.c.sent_at,
            latest.c.created_at.label("requested_at"),
            matched.label("matched"),
        )
        .select_from(
            _DOCUMENTS.join(
                version,
                sa.and_(
                    version.c.workspace_id == _DOCUMENTS.c.workspace_id,
                    version.c.id == _DOCUMENTS.c.current_version_id,
                ),
            ).outerjoin(latest, sa.true())
        )
        .where(
            _DOCUMENTS.c.workspace_id == workspace_id,
            _DOCUMENTS.c.withdrawn_at.is_(None),
            sa.or_(
                version.c.source_file_id.in_(file_ids) if file_ids else sa.false(),
                _DOCUMENTS.c.id.in_(document_ids) if document_ids else sa.false(),
            ),
        )
    ).mappings()
    result: list[DocumentStage] = []
    for row in rows:
        stage = stage_of(
            str(row["reading_state"]),
            needs_verification=bool(row["needs_verification"]),
            sent=row["sent_at"] is not None,
        )
        since = (
            row["sent_at"]
            if stage == READING_WITH_AI
            else (row["requested_at"] or row["updated_at"])
            if stage == WAITING_FOR_AI
            else None
        )
        proved = stage == NEEDS_REVIEW and bool(row["matched"])
        result.append(DocumentStage(row["id"], row["source_file_id"], stage, since, proved))
    return result


def file_stage(stages: Iterable[DocumentStage]) -> tuple[str, datetime | None] | None:
    """The one stage a file shows for its documents, or ``None`` when it has none."""

    found = list(stages)
    for stage in _FILE_STAGE_ORDER:
        since = [item.since for item in found if item.stage == stage]
        if since:
            known = [value for value in since if value is not None]
            return stage, min(known) if known else None
    return None


def file_proved(stages: Iterable[DocumentStage]) -> bool:
    """The file shows "needs review" and every document behind that is proved."""

    found = list(stages)
    shown = file_stage(found)
    return (
        shown is not None
        and shown[0] == NEEDS_REVIEW
        and all(item.proved for item in found if item.stage == NEEDS_REVIEW)
    )


__all__ = [
    "AI_FAILED",
    "ANSWER_INVALID",
    "DocumentStage",
    "FAILED",
    "MERGE_FAILED",
    "NEEDS_REVIEW",
    "NOT_ELIGIBLE",
    "NOT_QUEUED",
    "PAGES_FAILED",
    "PENDING_STAGES",
    "POSSIBLE_DUPLICATE",
    "READING_WITH_AI",
    "READY",
    "STAGE_READY",
    "STALLED",
    "WAITING",
    "WAITING_FOR_AI",
    "document_stages",
    "file_proved",
    "fail_finished_readings",
    "fail_stalled_readings",
    "file_stage",
    "mark_failed",
    "mark_ready",
    "mark_version_failed",
    "mark_waiting",
    "ready_clause",
]
