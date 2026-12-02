"""scripts/withdraw_document.py: dry run, apply and the refusals."""

from __future__ import annotations

import hashlib
import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from uuid import UUID

import pytest
import sqlalchemy as sa
from reconbench_app.db.ids import new_id
from reconbench_app.db.metadata import metadata
from reconbench_app.ingestion import PARSER_VERSION
from sqlalchemy.engine import Engine
from tests.integration.test_rescan_source_identity import _Harness, ingestion_engine

__all__ = ["ingestion_engine"]

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "withdraw_document.py"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("withdraw_document_script", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _add_document(harness: _Harness, *, doc_type: str = "invoice", withdrawn: bool = False) -> UUID:
    """A second document with a version read from the harness's source file."""

    document_id, version_id = new_id(), new_id()
    with harness.engine.begin() as connection:
        connection.execute(
            sa.insert(metadata.tables["document"]).values(
                id=document_id,
                workspace_id=harness.workspace_id,
                doc_type=doc_type,
                natural_key=hashlib.sha256(document_id.bytes).hexdigest(),
                doc_no="SYN-SIBLING",
                withdrawn_at=datetime(2026, 11, 1, tzinfo=UTC) if withdrawn else None,
            )
        )
        connection.execute(
            sa.insert(metadata.tables["document_version"]).values(
                id=version_id,
                workspace_id=harness.workspace_id,
                document_id=document_id,
                seq=1,
                content_hash=hashlib.sha256(version_id.bytes).hexdigest(),
                extraction_method="pdf_ocr",
                reading_method="rules",
                needs_verification=True,
                source_file_id=harness.file_id,
                parser_version=PARSER_VERSION,
                created_by=harness.user_id,
            )
        )
        if not withdrawn:
            connection.execute(
                sa.update(metadata.tables["document"])
                .where(metadata.tables["document"].c.id == document_id)
                .values(current_version_id=version_id)
            )
    return document_id


def _state(engine: Engine, document_id: UUID) -> tuple[object, object, int]:
    table = metadata.tables["document"]
    event = metadata.tables["processing_event"]
    with engine.connect() as connection:
        row = connection.execute(
            sa.select(table.c.withdrawn_at, table.c.current_version_id).where(
                table.c.id == document_id
            )
        ).one()
        events = connection.scalar(
            sa.select(sa.func.count()).where(event.c.document_id == document_id)
        )
    return row.withdrawn_at, row.current_version_id, int(events or 0)


def _withdraw(module: ModuleType, engine: Engine, harness: _Harness, document_id: UUID) -> None:
    with engine.begin() as connection:
        module.withdraw_document(
            connection,
            workspace_id=harness.workspace_id,
            document_id=document_id,
            actor_id=harness.user_id,
            reason="synthetic duplicate",
        )


def test_dry_run_changes_nothing_and_apply_withdraws(
    ingestion_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _script()
    harness = _Harness(ingestion_engine, tmp_path)
    first = harness.upsert(("100.00", "50.00"))[1]
    sibling = _add_document(harness)
    before = _state(ingestion_engine, sibling)
    assert before[0] is None and before[1] is not None

    monkeypatch.setenv(
        "RB_DATABASE_URL", ingestion_engine.url.render_as_string(hide_password=False)
    )
    args = [
        "--workspace-id",
        str(harness.workspace_id),
        "--document-id",
        str(sibling),
        "--reason",
        "synthetic duplicate",
    ]
    assert module.main(args) == 0
    assert _state(ingestion_engine, sibling) == before

    assert module.main([*args, "--apply"]) == 0
    withdrawn_at, current_version_id, events = _state(ingestion_engine, sibling)
    assert withdrawn_at is not None and current_version_id is None and events == 1
    # The other document is untouched.
    assert _state(ingestion_engine, first)[0] is None


def test_refusals(ingestion_engine: Engine, tmp_path: Path) -> None:
    module = _script()
    harness = _Harness(ingestion_engine, tmp_path)
    only = harness.upsert(("100.00",))[1]
    with pytest.raises(module.WithdrawRefused, match="no other active"):
        _withdraw(module, ingestion_engine, harness, only)

    withdrawn_sibling = _add_document(harness, withdrawn=True)
    with pytest.raises(module.WithdrawRefused, match="already withdrawn"):
        _withdraw(module, ingestion_engine, harness, withdrawn_sibling)
    with pytest.raises(module.WithdrawRefused, match="no other active"):
        _withdraw(module, ingestion_engine, harness, only)

    po = _add_document(harness, doc_type="po")
    with pytest.raises(module.WithdrawRefused, match="not an invoice"):
        _withdraw(module, ingestion_engine, harness, po)

    with pytest.raises(module.WithdrawRefused, match="not found"):
        _withdraw(module, ingestion_engine, harness, new_id())
    assert _state(ingestion_engine, only)[0] is None
