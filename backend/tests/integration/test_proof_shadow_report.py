"""The verify-by-match measurement script on a disposable PostgreSQL 16 database.

It must see an invoice read by AI as it was before a person verified it, and report the
person's later result as the truth. Synthetic documents only.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from scripts.proof_shadow_report import measure
from sqlalchemy.engine import Engine
from tests.integration.test_flow_three_way_match import (
    _match_and_run,
    _upload_set,
    scratch_engine,
)
from tests.integration.test_pd4d_verify_ai_values import _copy_version

__all__ = ["scratch_engine"]


def test_it_measures_an_ai_invoice_as_it_was_before_a_person(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    actor, ingestion, invoice_id, _queue = _upload_set(scratch_engine, tmp_path, "shadow-ai")
    _copy_version(scratch_engine, invoice_id, method="pdf_ocr", ai=False)
    _copy_version(scratch_engine, invoice_id, method="ai_first", ai=True)
    details = ingestion.get_document(actor.workspace_id, invoice_id)
    assert details is not None
    ingestion.verify_ai_values(
        actor, invoice_id, expected_version=int(details["document"]["version"]), all_agreeing=True
    )
    assert _match_and_run(scratch_engine, actor).status.value == "matched"

    totals = measure(scratch_engine, date(2026, 4, 30))
    invoices = totals["invoices"]

    assert invoices["invoices read by AI"] >= 1
    assert invoices["... that ended Matched after people verified"] >= 1
    # Every AI invoice lands in exactly one of the two outcomes.
    assert (
        invoices["WOULD GO STRAIGHT THROUGH (proved, no person)"]
        + invoices["not proved (a person still checks, as today)"]
        == invoices["invoices read by AI"]
    )
    # The person's verification is not counted: an invoice is proved by evidence or it is
    # listed with the reason.
    assert not [name for name in invoices if name.startswith("WOULD BE WRONG")]
    if invoices["not proved (a person still checks, as today)"]:
        assert totals["gaps"]
