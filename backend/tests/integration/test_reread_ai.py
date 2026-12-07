"""Read again with AI for a ready scanned document, on a disposable PostgreSQL 16 database.

A scan whose AI reading failed falls back to rules and is ``ready`` (D-017); a person can
then ask for the AI reading again. The document waits, one new vision request is queued
for the person (never a cached answer), the action is audited, and every refusal leaves
the document as it was. Synthetic documents only; no provider is called.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import sqlalchemy as sa
from reconbench_app.ai import consensus as consensus_app
from reconbench_app.ai import vision
from reconbench_app.ai.consensus import ConsensusService, enqueue_consensus_run
from reconbench_app.db.metadata import metadata
from scripts import remerge_stored_ai as script
from sqlalchemy.engine import Connection, Engine
from tests.integration.test_ai_vision import (
    CSRF,
    World,
    _prepare,
    engine,
    forget_ai_values,
    keys,
    make_world,
)
from tests.integration.test_pd2c_pd2d_reading import (
    SETTINGS,
    _company_server,
    _current,
    _request_count,
    _upload,
)
from tests.integration.test_pd2f_waiting_for_reading import (
    _answer,
    _audit,
    _down,
    _etag,
    _reading,
    _runner,
)
from tests.support.scan_images import scanned_invoice_pdf, tesseract_with_english
from tests.support.vision_fixtures import recorded_response, synthetic_invoice_pdf

__all__ = ["engine", "forget_ai_values", "keys", "make_world"]

DOCUMENTS = metadata.tables["document"]
VERSIONS = metadata.tables["document_version"]
EVIDENCE = metadata.tables["field_evidence"]
REQUESTS = metadata.tables["ai_request"]
CACHE = metadata.tables["ai_cache"]
RUNS = metadata.tables["consensus_run"]
AUDIT = metadata.tables["audit_log"]


def _reread_ai(world: World, document_id: UUID, *, etag: str | None = None) -> Any:
    return world.client.post(
        f"/api/v1/documents/{document_id}/reading/reread-ai",
        headers={"If-Match": etag or _etag(world, document_id), "X-CSRF-Token": CSRF},
    )


def _switch(engine: Engine, world: World, reader: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            sa.update(SETTINGS)
            .where(SETTINGS.c.workspace_id == world.workspace_id)
            .values(scanned_invoice_reader=reader, version=SETTINGS.c.version + 1)
        )


def _ready_scan(engine: Engine, world: World) -> UUID:
    if not tesseract_with_english():
        pytest.skip("Tesseract with English data is required to read a synthetic scan")
    _company_server(engine, world, capable=True, scanned="rules")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="scan-ai-again.pdf")
    assert _reading(engine, document_id) == ("ready", None)
    return document_id


def test_ready_scan_waits_for_one_new_request(engine: Engine, make_world: Any) -> None:
    world = make_world()
    document_id = _ready_scan(engine, world)
    _switch(engine, world, "ai")

    response = _reread_ai(world, document_id)

    assert response.status_code == 200, response.text
    assert response.json()["document"]["reading_state"] == "waiting"
    assert _reading(engine, document_id) == ("waiting", None)
    version_id = _current(engine, document_id)["id"]
    assert world.queue.vision_versions == [version_id]
    assert world.queue.retried_by[-1] == world.user_id
    [(before, after)] = _audit(engine, world, "document.reading_reread_ai")
    ids = {"previous_ai_version_id": None, "base_version_id": str(version_id)}
    assert before["reading_state"] == "ready" and before["base_version_id"] == str(version_id)
    assert after == {"reading_state": "waiting", **ids}
    # The page job then queues exactly one request for the person.
    assert (
        world.service.prepare_vision_pages(
            world.workspace_id, version_id, requested_by=world.user_id
        )
        == "queued"
    )
    assert _request_count(engine, world) == 1


def test_a_document_that_is_not_ready_is_refused(engine: Engine, make_world: Any) -> None:
    world = make_world()
    document_id = _ready_scan(engine, world)
    _switch(engine, world, "ai")
    assert _reread_ai(world, document_id).status_code == 200

    refused = _reread_ai(world, document_id)

    assert refused.status_code == 422 and refused.json()["code"] == "reread_ai_not_ready"
    assert len(world.queue.vision_versions) == 1


def test_a_digital_document_is_refused(engine: Engine, make_world: Any) -> None:
    world = make_world()
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, synthetic_invoice_pdf(), name="digital-ai-again.pdf")
    assert _reading(engine, document_id) == ("ready", None)

    refused = _reread_ai(world, document_id)

    assert refused.status_code == 422 and refused.json()["code"] == "reread_ai_not_scanned"
    assert world.queue.vision_versions == []
    assert _audit(engine, world, "document.reading_reread_ai") == []


def test_the_switch_on_rules_refuses(engine: Engine, make_world: Any) -> None:
    world = make_world()
    document_id = _ready_scan(engine, world)

    refused = _reread_ai(world, document_id)

    assert refused.status_code == 422 and refused.json()["code"] == "reread_ai_unavailable"
    assert _reading(engine, document_id) == ("ready", None)
    assert world.queue.vision_versions == []


def test_a_live_request_refuses(engine: Engine, make_world: Any) -> None:
    world = make_world()
    document_id = _ready_scan(engine, world)
    _switch(engine, world, "ai")
    version_id = _current(engine, document_id)["id"]
    # A request already queued for this version (the page job ran on its own).
    assert world.service.prepare_vision_pages(world.workspace_id, version_id) == "queued"

    refused = _reread_ai(world, document_id)

    assert refused.status_code == 422 and refused.json()["code"] == "reread_ai_already_queued"
    assert _request_count(engine, world) == 1


def test_a_stale_version_is_a_conflict(engine: Engine, make_world: Any) -> None:
    world = make_world()
    document_id = _ready_scan(engine, world)
    _switch(engine, world, "ai")
    stale = _etag(world, document_id)
    with engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(version=DOCUMENTS.c.version + 1)
        )

    response = _reread_ai(world, document_id, etag=stale)

    assert response.status_code == 409 and response.json()["code"] == "version_conflict"
    assert world.queue.vision_versions == []


def test_an_unknown_document_is_not_found(make_world: Any) -> None:
    world = make_world(vision_on=False)
    response = world.client.post(
        "/api/v1/documents/00000000-0000-4000-8000-000000000001/reading/reread-ai",
        headers={"If-Match": '"1"', "X-CSRF-Token": CSRF},
    )
    assert response.status_code == 404


# ------------------------------------------------------------- a scan the AI already read


@pytest.fixture(autouse=True)
def _crops_read_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def reread(_pages: Any, needs: Any, *, languages: Any, round_no: int) -> dict[str, str]:
        del languages, round_no
        return {need.key.text(): "" for need in needs}

    monkeypatch.setattr(consensus_app, "reread_vision_crops_isolated", reread)


class _Provider:
    """The stub company server: the recorded answer, and a count of its page calls."""

    def __init__(self) -> None:
        self.posts = 0
        self._inner = _answer(json.dumps(recorded_response()))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            self.posts += 1
        return self._inner(request)


def _merge_newest_request(engine: Engine, keys: Any, world: World, server: Any) -> UUID:
    """The AI worker answers the newest request; the consensus pass makes the version."""

    request_id = world.ai_queue.request_ids[-1]
    run_ids: list[UUID] = []

    def enqueue(
        connection: Connection,
        workspace_id: UUID,
        version_id: UUID,
        ai_request_id: UUID,
        ai_call_id: UUID,
    ) -> bool:
        return enqueue_consensus_run(
            connection,
            workspace_id=workspace_id,
            document_version_id=version_id,
            ai_request_id=ai_request_id,
            ai_call_id=ai_call_id,
            defer_job=lambda _connection, _workspace_id, run_id: run_ids.append(run_id),
        )

    assert _runner(engine, keys[0], server, consensus=enqueue).run(request_id).state == "succeeded"
    service = ConsensusService(
        engine,
        enqueue_followup=lambda _c, _w, _d, _f, _t: None,
        append_ai_version=world.service.append_ai_version,
    )
    [run_id] = run_ids
    assert service._process(world.workspace_id, run_id) == "succeeded"
    return run_id


def _read_ai(engine: Engine, keys: Any, world: World, server: Any, name: str) -> UUID:
    """Upload a scan and let the stub provider read it once: a ready, AI-read document."""

    if not tesseract_with_english():
        pytest.skip("Tesseract with English data is required to read a synthetic scan")
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name=name)
    assert _prepare(world) == ["queued"]
    _merge_newest_request(engine, keys, world, server)
    assert _reading(engine, document_id) == ("ready", None)
    return document_id


_COLUMNS = (
    "current_version_id",
    "reading_state",
    "version",
    "vendor_identity",
    "doc_no",
    "canonical_doc_no",
    "doc_date",
    "grand_total",
    "needs_verification",
)


def _document(engine: Engine, document_id: UUID) -> dict[str, Any]:
    with engine.connect() as connection:
        row = (
            connection.execute(sa.select(DOCUMENTS).where(DOCUMENTS.c.id == document_id))
            .mappings()
            .one()
        )
    return {name: row[name] for name in _COLUMNS}


def _version(engine: Engine, version_id: UUID) -> dict[str, Any]:
    with engine.connect() as connection:
        return dict(
            connection.execute(sa.select(VERSIONS).where(VERSIONS.c.id == version_id))
            .mappings()
            .one()
        )


def _unchanged_state(engine: Engine, world: World, document_id: UUID) -> dict[str, Any]:
    """Everything a refused re-read must leave alone."""

    def count(table: sa.Table) -> int:
        with engine.connect() as connection:
            return int(
                connection.scalar(
                    sa.select(sa.func.count())
                    .select_from(table)
                    .where(table.c.workspace_id == world.workspace_id)
                )
                or 0
            )

    return {
        "document": _document(engine, document_id),
        "versions": count(VERSIONS),
        "requests": count(REQUESTS),
        "audit": count(AUDIT),
        "queued_pages": len(world.queue.vision_versions),
    }


def _refused(world: World, engine: Engine, document_id: UUID, code: str) -> None:
    before = _unchanged_state(engine, world, document_id)
    refused = _reread_ai(world, document_id)
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == code
    assert _unchanged_state(engine, world, document_id) == before


def _blur_document_columns(engine: Engine, document_id: UUID) -> None:
    """Make the document's denormalised columns differ from every version's header."""

    with engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(
                doc_no="AI-ONLY-NO-1",
                canonical_doc_no="AIONLYNO1",
                doc_date=date(2001, 2, 3),
                grand_total=1,
                vendor_identity="AIONLYVENDOR",
                needs_verification=True,
            )
        )


def test_an_ai_read_document_goes_back_to_its_rules_version_and_is_read_again(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    provider = _Provider()
    document_id = _read_ai(engine, keys, world, provider, "scan-ai-twice.pdf")
    first_ai = _document(engine, document_id)["current_version_id"]
    base_id = _version(engine, first_ai)["derived_from_version_id"]
    base = _version(engine, base_id)
    per_reading = provider.posts  # the page call and the header-band call of this reader
    assert base["extraction_method"] == "pdf_ocr" and per_reading >= 1
    _blur_document_columns(engine, document_id)

    response = _reread_ai(world, document_id)

    assert response.status_code == 200, response.text
    assert response.json()["document"]["reading_state"] == "waiting"
    document = _document(engine, document_id)
    assert document["current_version_id"] == base_id and document["reading_state"] == "waiting"
    # The denormalised columns are the base version's again, not the AI version's.
    assert document["doc_no"] == base["doc_no"]
    assert document["canonical_doc_no"] == base["canonical_doc_no"]
    assert document["doc_date"] == base["doc_date"]
    assert document["grand_total"] == base["grand_total"]
    assert document["needs_verification"] == base["needs_verification"]
    assert world.queue.vision_versions[-1] == base_id
    assert world.queue.retried_by[-1] == world.user_id
    [(before, after)] = _audit(engine, world, "document.reading_reread_ai")
    ids = {"previous_ai_version_id": str(first_ai), "base_version_id": str(base_id)}
    assert before["document_version_id"] == str(first_ai) and before["reading_state"] == "ready"
    assert {key: before[key] for key in ids} == ids
    assert after == {"reading_state": "waiting", **ids}
    # The page job queues exactly one new request, in a retry operation of its own.
    assert (
        world.service.prepare_vision_pages(world.workspace_id, base_id, requested_by=world.user_id)
        == "queued"
    )
    with engine.connect() as connection:
        requests = list(
            connection.execute(
                sa.select(REQUESTS)
                .where(REQUESTS.c.workspace_id == world.workspace_id)
                .order_by(REQUESTS.c.created_at)
            ).mappings()
        )
    old_request, new_request = requests
    assert old_request["operation_key"] == f"{vision.HOOK}:{base_id}"
    assert ":retry:" in new_request["operation_key"]
    assert new_request["requested_by"] == world.user_id
    assert new_request["subject_id"] == base_id and new_request["attempt_no"] == 2
    assert provider.posts == per_reading  # nothing is sent from the re-read itself


def test_the_second_ai_reading_is_a_fresh_call_and_makes_a_new_ai_version(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    provider = _Provider()
    document_id = _read_ai(engine, keys, world, provider, "scan-ai-fresh.pdf")
    per_reading = provider.posts
    first_ai = _document(engine, document_id)["current_version_id"]
    base_id = _version(engine, first_ai)["derived_from_version_id"]
    assert _reread_ai(world, document_id).status_code == 200
    assert (
        world.service.prepare_vision_pages(world.workspace_id, base_id, requested_by=world.user_id)
        == "queued"
    )

    _merge_newest_request(engine, keys, world, provider)

    # The stored answer was not reused: the provider got every call of a reading again.
    assert provider.posts == 2 * per_reading
    with engine.connect() as connection:
        requests = list(
            connection.execute(
                sa.select(REQUESTS)
                .where(REQUESTS.c.workspace_id == world.workspace_id)
                .order_by(REQUESTS.c.created_at)
            ).mappings()
        )
        cache_keys = set(
            connection.scalars(
                sa.select(CACHE.c.cache_key).where(CACHE.c.workspace_id == world.workspace_id)
            )
        )
        runs = list(
            connection.execute(
                sa.select(RUNS.c.status, RUNS.c.result_version_id).where(
                    RUNS.c.workspace_id == world.workspace_id
                )
            ).all()
        )
    old_key, new_key = (request["cache_key"] for request in requests)
    assert old_key and new_key and old_key != new_key
    assert {old_key, new_key} <= cache_keys
    document = _document(engine, document_id)
    second_ai = _version(engine, document["current_version_id"])
    assert document["reading_state"] == "ready"
    assert second_ai["id"] not in {first_ai, base_id}
    assert second_ai["extraction_method"] == "ai_first" and second_ai["created_by"] is None
    assert second_ai["derived_from_version_id"] == base_id
    assert second_ai["seq"] > _version(engine, first_ai)["seq"]
    assert _version(engine, first_ai)["id"] == first_ai  # the old AI version stays in history
    assert sorted(str(run.status) for run in runs) == ["succeeded", "succeeded"]
    assert {run.result_version_id for run in runs} == {first_ai, second_ai["id"]}
    # Values are the AI's, unverified; only the system's own D-016 checks may carry a mark.
    with engine.connect() as connection:
        marks = list(
            connection.execute(
                sa.select(EVIDENCE.c.verification, EVIDENCE.c.verified_by).where(
                    EVIDENCE.c.document_version_id == second_ai["id"]
                )
            ).all()
        )
        edits = vision.person_edits(connection, world.workspace_id, document_id, second_ai["id"])
    assert marks and {mark.verification for mark in marks} <= {"none", "system_check"}
    assert all(mark.verified_by is None for mark in marks) and edits == 0


def test_a_persons_edit_refuses_the_re_read(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_ai(engine, keys, world, _Provider(), "scan-ai-edited.pdf")
    current = _document(engine, document_id)["current_version_id"]
    with engine.begin() as connection:
        row = dict(
            connection.execute(
                sa.select(EVIDENCE)
                .where(EVIDENCE.c.document_version_id == current, EVIDENCE.c.field_name == "doc_no")
                .limit(1)
            )
            .mappings()
            .one()
        )
        row.update(id=uuid4(), verification="user", verified_by=str(world.user_id))
        row.pop("created_at")
        connection.execute(sa.insert(EVIDENCE).values(**row))

    _refused(world, engine, document_id, "reread_ai_person_edits")


def test_a_manual_current_version_refuses_the_re_read(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_ai(engine, keys, world, _Provider(), "scan-ai-manual.pdf")
    current = _document(engine, document_id)["current_version_id"]
    with engine.begin() as connection:
        row = dict(
            connection.execute(sa.select(VERSIONS).where(VERSIONS.c.id == current)).mappings().one()
        )
        manual = uuid4()
        row.update(
            id=manual,
            seq=row["seq"] + 1,
            extraction_method="manual",
            reading_method="rules",
            created_by=world.user_id,
            derived_from_version_id=current,
            content_hash="a" * 64,
        )
        row.pop("created_at")
        connection.execute(sa.insert(VERSIONS).values(**row))
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(current_version_id=manual)
        )

    _refused(world, engine, document_id, "reread_ai_person_edits")


def _insert_version(engine: Engine, source_id: UUID, world: World, **changes: Any) -> UUID:
    with engine.begin() as connection:
        row = dict(
            connection.execute(sa.select(VERSIONS).where(VERSIONS.c.id == source_id))
            .mappings()
            .one()
        )
        latest = connection.scalar(
            sa.select(sa.func.max(VERSIONS.c.seq)).where(
                VERSIONS.c.document_id == row["document_id"]
            )
        )
        new_version = uuid4()
        row.update(
            id=new_version,
            seq=int(latest) + 1,
            content_hash=uuid4().hex * 2,
            **changes,
        )
        row.pop("created_at")
        connection.execute(sa.insert(VERSIONS).values(**row))
    del world
    return new_version


@pytest.mark.parametrize("shape", ["person_made", "no_base", "manual_base"])
def test_an_ai_version_without_a_usable_rules_base_is_refused(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any, shape: str
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_ai(engine, keys, world, _Provider(), f"scan-ai-{shape}.pdf")
    ai_id = _document(engine, document_id)["current_version_id"]
    base_id = _version(engine, ai_id)["derived_from_version_id"]
    if shape == "person_made":
        odd = _insert_version(
            engine, ai_id, world, created_by=world.user_id, derived_from_version_id=base_id
        )
    elif shape == "no_base":
        odd = _insert_version(engine, ai_id, world, derived_from_version_id=None)
    else:
        manual_base = _insert_version(
            engine,
            base_id,
            world,
            extraction_method="manual",
            reading_method="rules",
            created_by=world.user_id,
        )
        odd = _insert_version(engine, ai_id, world, derived_from_version_id=manual_base)
    with engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS).where(DOCUMENTS.c.id == document_id).values(current_version_id=odd)
        )

    _refused(world, engine, document_id, "reread_ai_base_unavailable")


def test_an_unfinished_consensus_run_still_counts_as_live(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_ai(engine, keys, world, _Provider(), "scan-ai-live-run.pdf")
    with engine.begin() as connection:
        connection.execute(
            sa.update(RUNS)
            .where(RUNS.c.workspace_id == world.workspace_id)
            .values(
                status="queued",
                summary=sa.null(),
                error_code=None,
                result_version_id=None,
                finished_at=None,
            )
        )

    _refused(world, engine, document_id, "reread_ai_already_queued")


def test_a_request_not_yet_applied_still_counts_as_live(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_ai(engine, keys, world, _Provider(), "scan-ai-live-request.pdf")
    with engine.begin() as connection:
        connection.execute(
            sa.update(REQUESTS)
            .where(REQUESTS.c.workspace_id == world.workspace_id)
            .values(apply_outcome="pending")
        )

    _refused(world, engine, document_id, "reread_ai_already_queued")


def test_with_the_switch_on_rules_the_re_read_is_refused_and_nothing_changes(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_ai(engine, keys, world, _Provider(), "scan-ai-switch-off.pdf")
    _blur_document_columns(engine, document_id)
    _switch(engine, world, "rules")

    # The document was pointed back at its rules version inside the request; the refusal
    # rolls that back with the rest.
    _refused(world, engine, document_id, "reread_ai_unavailable")
    assert _document(engine, document_id)["doc_no"] == "AI-ONLY-NO-1"


def _failed_re_read(
    engine: Engine, keys: Any, world: World, name: str
) -> tuple[UUID, UUID, UUID, _Provider, int]:
    """A re-read whose provider call failed: the document fell back to its rules version.

    Returns the document, the rules (base) version, the first AI version, the provider and
    the number of provider calls one reading takes.
    """

    provider = _Provider()
    document_id = _read_ai(engine, keys, world, provider, name)
    per_reading = provider.posts
    first_ai = _document(engine, document_id)["current_version_id"]
    base_id = _version(engine, first_ai)["derived_from_version_id"]
    _blur_document_columns(engine, document_id)
    assert _reread_ai(world, document_id).status_code == 200
    assert (
        world.service.prepare_vision_pages(world.workspace_id, base_id, requested_by=world.user_id)
        == "queued"
    )
    _runner(engine, keys[0], _down).run(world.ai_queue.request_ids[-1])
    return document_id, base_id, first_ai, provider, per_reading


def _restore(
    engine: Engine, world: World, document_id: UUID, *, apply: bool, flag: bool = True
) -> dict[str, Any]:
    return script.remerge(
        engine,
        workspace_id=world.workspace_id,
        document_id=document_id,
        ingestion=world.service,
        enqueue_followup=None,
        apply=apply,
        restore_previous_ai=flag,
    )


def _provider_rows(engine: Engine, world: World) -> tuple[int, int]:
    calls = metadata.tables["ai_call_log"]
    with engine.connect() as connection:
        return tuple(  # type: ignore[return-value]
            int(
                connection.scalar(
                    sa.select(sa.func.count())
                    .select_from(table)
                    .where(table.c.workspace_id == world.workspace_id)
                )
                or 0
            )
            for table in (REQUESTS, calls)
        )


def test_a_failed_re_read_falls_back_to_rules_and_the_old_ai_reading_is_restored_by_script(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id, base_id, first_ai, provider, per_reading = _failed_re_read(
        engine, keys, world, "scan-ai-fails.pdf"
    )
    base = _version(engine, base_id)
    fallen_back = _document(engine, document_id)
    assert fallen_back["current_version_id"] == base_id
    assert fallen_back["reading_state"] == "ready"
    assert (
        fallen_back["doc_no"] == base["doc_no"]
        and fallen_back["grand_total"] == base["grand_total"]
    )
    assert provider.posts == per_reading
    with engine.connect() as connection:
        old_values = script._snapshot(connection, world.workspace_id, first_ai)

    # Without the flag the script refuses this shape, as before.
    summary = _restore(engine, world, document_id, apply=True, flag=False)
    assert summary["refused"] is True
    assert "not a system-made AI version" in summary["reason"]
    assert _document(engine, document_id) == fallen_back

    # A dry run writes nothing.
    before = _unchanged_state(engine, world, document_id)
    dry = _restore(engine, world, document_id, apply=False)
    assert "refused" not in dry, dry
    assert dry["applied"] is False and dry["provider_calls"] == 0
    assert _unchanged_state(engine, world, document_id) == before

    rows_before = _provider_rows(engine, world)
    applied = _restore(engine, world, document_id, apply=True)

    assert "refused" not in applied, applied
    assert applied["applied"] is True and applied["provider_calls"] == 0
    assert _provider_rows(engine, world) == rows_before  # 0 provider calls
    assert provider.posts == per_reading
    document = _document(engine, document_id)
    new_ai = _version(engine, document["current_version_id"])
    assert document["reading_state"] == "ready"
    assert new_ai["id"] not in {first_ai, base_id}
    assert new_ai["extraction_method"] == "ai_first" and new_ai["created_by"] is None
    assert new_ai["derived_from_version_id"] == base_id
    assert _version(engine, first_ai)["id"] == first_ai  # the old AI version stays in history
    with engine.connect() as connection:
        new_values = script._snapshot(connection, world.workspace_id, new_ai["id"])
    assert new_values["header"] == old_values["header"]
    assert new_values["lines"] == old_values["lines"]


def test_restore_previous_ai_refuses_a_person_edit_on_the_rules_version(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id, base_id, _first_ai, _provider, _per_reading = _failed_re_read(
        engine, keys, world, "scan-ai-fails-edited.pdf"
    )
    with engine.begin() as connection:
        row = dict(
            connection.execute(
                sa.select(EVIDENCE)
                .where(EVIDENCE.c.document_version_id == base_id, EVIDENCE.c.field_name == "doc_no")
                .limit(1)
            )
            .mappings()
            .one()
        )
        row.update(id=uuid4(), verification="user", verified_by=str(world.user_id))
        row.pop("created_at")
        connection.execute(sa.insert(EVIDENCE).values(**row))
    before = _unchanged_state(engine, world, document_id)

    summary = _restore(engine, world, document_id, apply=True)

    assert summary["refused"] is True and "person edits" in summary["reason"]
    assert _unchanged_state(engine, world, document_id) == before


def test_restore_previous_ai_refuses_when_there_is_no_earlier_ai_version(
    engine: Engine, make_world: Any
) -> None:
    world = make_world()
    document_id = _ready_scan(engine, world)  # read by rules only: no AI request ever

    summary = _restore(engine, world, document_id, apply=True)

    assert summary["refused"] is True and "no earlier AI request" in summary["reason"]
