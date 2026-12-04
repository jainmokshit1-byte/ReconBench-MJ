"""``IngestionService.reread_with_ai`` without a database: the refusals and the happy path.

The service is built bare and every collaborator is a small fake, so this runs offline.
The real flow on PostgreSQL is covered by ``tests/integration/test_reread_ai.py``.
Synthetic ids only.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from reconbench_app import ingestion as ingestion_module
from reconbench_app import reading_state
from reconbench_app.authorization import ActorContext, resolve_effective_role
from reconbench_app.ingestion import BatchVersionConflict, IngestionFailure, IngestionService

WORKSPACE = uuid4()
DOCUMENT = uuid4()
VERSION = uuid4()
ACTOR = ActorContext(WORKSPACE, uuid4(), resolve_effective_role(None))
PREVIOUS_AI = uuid4()
BASE = uuid4()
live_calls: list[dict[str, Any]] = []
pointed: list[UUID] = []


class _Hooks:
    def __init__(self, targets: bool) -> None:
        self.targets = targets

    def vision_targets(self, connection: Any, workspace_id: UUID, ids: list[UUID]) -> list[UUID]:
        del connection, workspace_id
        return list(ids) if self.targets else []


class _Queue:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def enqueue_vision_pages(self, **kwargs: Any) -> int:
        self.calls.append(kwargs)
        return 1


class _Engine:
    @contextmanager
    def begin(self) -> Iterator[object]:
        yield object()


def _subject(*, scanned: bool = True, file_format: str = "pdf") -> Any:
    return SimpleNamespace(
        doc_type="invoice",
        facts=SimpleNamespace(file_format=file_format, scanned=scanned),
    )


def _service(
    monkeypatch: pytest.MonkeyPatch,
    *,
    state: str = "ready",
    targets: bool = True,
    live: bool = False,
    subject: Any = None,
    hooks: bool = True,
    conflict: bool = False,
    base: Any = None,
    base_refusal: str | None = None,
) -> tuple[IngestionService, _Queue, list[dict[str, Any]], list[dict[str, Any]]]:
    service = object.__new__(IngestionService)
    queue = _Queue()
    audits: list[dict[str, Any]] = []
    waits: list[dict[str, Any]] = []
    service.engine = _Engine()  # type: ignore[assignment]
    service.queue = queue  # type: ignore[assignment]
    service.ai_hooks = _Hooks(targets) if hooks else None  # type: ignore[assignment]
    service.get_document = lambda ws, doc: {"document": {"id": doc, "version": 2}}  # type: ignore[method-assign,assignment,misc]

    def locked(*args: Any, **kwargs: Any) -> Any:
        del kwargs
        if conflict:
            raise BatchVersionConflict("changed")
        return {"reading_state": state, "current_version_id": VERSION}

    service._locked_reading_document = locked  # type: ignore[method-assign,assignment]
    vision = ingestion_module.vision
    live_calls.clear()

    def live_request(*args: Any, **kwargs: Any) -> bool:
        live_calls.append({"version": args[2], **kwargs})
        return live

    monkeypatch.setattr(vision, "live_request", live_request)
    pointed.clear()

    def reread_base(*args: Any) -> Any:
        if base_refusal is not None:
            raise IngestionFailure(base_refusal, "refused")
        return (base, PREVIOUS_AI) if base is not None else (None, None)

    monkeypatch.setattr(IngestionService, "_reread_ai_base", staticmethod(reread_base))
    monkeypatch.setattr(
        IngestionService,
        "_point_document_at_version",
        staticmethod(lambda *a: pointed.append(a[3]["id"])),
    )
    monkeypatch.setattr(vision, "load_subject", lambda *a, **k: subject or _subject())
    monkeypatch.setattr(vision, "acknowledge_uncertain", lambda *a, **k: None)

    def mark_waiting(*args: Any, **kwargs: Any) -> bool:
        waits.append(kwargs)
        return True

    monkeypatch.setattr(reading_state, "mark_waiting", mark_waiting)
    monkeypatch.setattr(ingestion_module, "write_audit_event", lambda *a, **k: audits.append(k))
    return service, queue, audits, waits


def _code(service: IngestionService) -> str:
    with pytest.raises(IngestionFailure) as raised:
        service.reread_with_ai(ACTOR, DOCUMENT, expected_version=1)
    return raised.value.code


def test_ready_scanned_document_goes_waiting_with_one_new_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, queue, audits, waits = _service(monkeypatch)
    result = service.reread_with_ai(ACTOR, DOCUMENT, expected_version=1)
    assert result == {"document": {"id": DOCUMENT, "version": 2}}
    assert waits == [{"reread": True}]
    [call] = queue.calls
    assert call["document_version_id"] == VERSION and call["requested_by"] == ACTOR.actor_id
    [audit] = audits
    assert audit["action"] == "document.reading_reread_ai"
    assert audit["after_state"] == {
        "reading_state": "waiting",
        "previous_ai_version_id": None,
        "base_version_id": str(VERSION),
    }
    assert pointed == []


@pytest.mark.parametrize("state", ["waiting", "failed"])
def test_not_ready_is_refused(monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    service, queue, _audits, _waits = _service(monkeypatch, state=state)
    assert _code(service) == "REREAD_AI_NOT_READY"
    assert queue.calls == []


def test_digital_document_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    service, queue, _audits, _waits = _service(monkeypatch, subject=_subject(scanned=False))
    assert _code(service) == "REREAD_AI_NOT_SCANNED"
    assert queue.calls == []


def test_ai_off_or_not_connected_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    service, queue, _audits, _waits = _service(monkeypatch, targets=False)
    assert _code(service) == "REREAD_AI_UNAVAILABLE"
    assert queue.calls == []
    bare, queue, _audits, _waits = _service(monkeypatch, hooks=False)
    assert _code(bare) == "REREAD_AI_UNAVAILABLE"
    assert queue.calls == []


def test_a_live_request_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    service, queue, _audits, _waits = _service(monkeypatch, live=True)
    assert _code(service) == "REREAD_AI_ALREADY_QUEUED"
    assert queue.calls == []


def test_version_mismatch_is_a_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    service, queue, _audits, _waits = _service(monkeypatch, conflict=True)
    with pytest.raises(BatchVersionConflict):
        service.reread_with_ai(ACTOR, DOCUMENT, expected_version=1)
    assert queue.calls == []


def test_an_ai_read_document_goes_back_to_its_rules_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, queue, audits, waits = _service(monkeypatch, base={"id": BASE})
    service.reread_with_ai(ACTOR, DOCUMENT, expected_version=1)
    assert pointed == [BASE]
    assert live_calls == [{"version": BASE, "finished_runs_end": True}]
    [call] = queue.calls
    assert call["document_version_id"] == BASE and call["requested_by"] == ACTOR.actor_id
    [audit] = audits
    ids = {"previous_ai_version_id": str(PREVIOUS_AI), "base_version_id": str(BASE)}
    assert audit["before_state"] == {
        "reading_state": "ready",
        "document_version_id": str(VERSION),
        **ids,
    }
    assert audit["after_state"] == {"reading_state": "waiting", **ids}


@pytest.mark.parametrize("code", ["REREAD_AI_BASE_UNAVAILABLE", "REREAD_AI_PERSON_EDITS"])
def test_a_base_refusal_queues_nothing(monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    service, queue, audits, waits = _service(monkeypatch, base_refusal=code)
    assert _code(service) == code
    assert queue.calls == [] and audits == [] and waits == [] and pointed == []


def test_an_ai_read_document_with_the_switch_off_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The document was pointed back before the check; the refusal rolls the transaction back.
    service, queue, audits, waits = _service(monkeypatch, base={"id": BASE}, targets=False)
    assert _code(service) == "REREAD_AI_UNAVAILABLE"
    assert queue.calls == [] and audits == [] and waits == []
