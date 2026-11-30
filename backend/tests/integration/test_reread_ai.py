"""Read again with AI for a ready scanned document, on a disposable PostgreSQL 16 database.

A scan whose AI reading failed falls back to rules and is ``ready`` (D-017); a person can
then ask for the AI reading again. The document waits, one new vision request is queued
for the person (never a cached answer), the action is audited, and every refusal leaves
the document as it was. Synthetic documents only; no provider is called.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from reconbench_app.db.metadata import metadata
from scripts.vision_fixtures import synthetic_invoice_pdf
from sqlalchemy.engine import Engine
from tests.integration.test_ai_vision import (
    CSRF,
    World,
    engine,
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
from tests.integration.test_pd2f_waiting_for_reading import _audit, _etag, _reading
from tests.support.scan_images import scanned_invoice_pdf, tesseract_with_english

__all__ = ["engine", "keys", "make_world"]

DOCUMENTS = metadata.tables["document"]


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
    assert before["reading_state"] == "ready" and after == {"reading_state": "waiting"}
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
