"""Silent measurement of verify-by-match (D-013, plan step P2-b).

MEASUREMENT ONLY. Reads the database in read-only transactions, runs the pure engine in
memory and prints counts. It never writes, never calls a model provider and never prints
a value, a name, a file name or an id.

Question answered: had the rule been on, which invoices read by AI would have matched
with no person's check, and would any of those have been wrong?

For every invoice that has an AI-read version it compares two things:

* **before a person** - the invoice's latest AI version, with every person's
  verification ignored, its PO links put back to "suggested", and the rule ON;
* **after people** - the documents as they are now (verified, corrected, links
  confirmed), with the rule OFF. This is the truth the people left.

"Would be wrong" = proved before a person, but a person later changed a payment value
or the case did not end as Matched. That count must be 0.

Run it with the new code and the live database's own connection string, e.g. in a
one-off container on the compose network (nothing is written):

    PYTHONPATH=/app/backend python /app/scripts/proof_shadow_report.py --run-date 2026-11-13
"""

from __future__ import annotations

import argparse
import os
import re
from collections import Counter
from datetime import date
from typing import Any, cast
from uuid import UUID

import sqlalchemy as sa
from reconbench_app.db.metadata import metadata
from reconbench_app.mapping_service import _make_document
from reconbench_app.reconciliation_service import ReconciliationService
from reconbench_core.recon import ReconciliationConfig, ReconciliationSnapshot, evaluate
from reconbench_core.schema import (
    CaseResult,
    CaseStatus,
    CheckOutcome,
    DocType,
    Document,
    FieldOrigin,
    FieldSource,
    FieldValue,
    LinkState,
)
from sqlalchemy.engine import Connection, Engine

_MATCHED = {CaseStatus.MATCHED, CaseStatus.MATCHED_FLAGS}
_HEADER_VALUES = (
    "doc_no",
    "doc_date",
    "vendor_gstin",
    "taxable_total",
    "cgst",
    "sgst",
    "igst",
    "grand_total",
    "po_refs",
)
_LINE_VALUES = ("quantity", "rate", "amount")


_WAITS_FOR_A_PERSON = frozenset(
    {"s1.ai_values_verified", "s1.extraction_gate", "s2.link_confidence"}
)


def _read_only_engine(url: str) -> Engine:
    # The server refuses every write on these connections.
    return sa.create_engine(
        url, connect_args={"options": "-c default_transaction_read_only=on"}
    )


def _ai_versions(
    connection: Connection, workspace_id: UUID, invoice_ids: list[UUID]
) -> dict[UUID, UUID]:
    """The latest AI-read version of each invoice that has one."""

    version = metadata.tables["document_version"]
    rows = connection.execute(
        sa.select(version.c.document_id, version.c.id)
        .where(
            version.c.workspace_id == workspace_id,
            version.c.document_id.in_(invoice_ids),
            version.c.reading_method == "ai",
            # A person's correction of an AI reading is a "manual" version that is still
            # labelled AI-read; only the reading itself is the state before a person.
            version.c.extraction_method.in_(("ai_first", "ai_fallback")),
        )
        .order_by(version.c.document_id, version.c.seq)
    )
    return {cast(UUID, row.document_id): cast(UUID, row.id) for row in rows}


def _before_a_person(
    connection: Connection, workspace_id: UUID, version_id: UUID
) -> Document:
    """The AI version as the reading left it: no person's verification counted."""

    document = metadata.tables["document"]
    version = metadata.tables["document_version"]
    line = metadata.tables["doc_line"]
    evidence = metadata.tables["field_evidence"]
    taken = {"id", "seq", "workspace_id", "document_id"}
    row = (
        connection.execute(
            sa.select(
                document.c.id.label("document_id"),
                document.c.doc_type,
                document.c.natural_key,
                document.c.vendor_id,
                version.c.id.label("version_id"),
                version.c.seq.label("version_seq"),
                *(column for column in version.c if column.name not in taken),
            )
            .select_from(
                document.join(
                    version,
                    sa.and_(
                        document.c.workspace_id == version.c.workspace_id,
                        document.c.id == version.c.document_id,
                    ),
                )
            )
            .where(version.c.workspace_id == workspace_id, version.c.id == version_id)
        )
        .mappings()
        .one()
    )
    lines = list(
        connection.execute(
            sa.select(*line.c)
            .where(
                line.c.workspace_id == workspace_id,
                line.c.document_version_id == version_id,
            )
            .order_by(line.c.line_no)
        ).mappings()
    )
    line_ids = [item["id"] for item in lines]
    header_evidence: dict[str, Any] = {}
    line_evidence: dict[UUID, dict[str, Any]] = {}
    scope = [evidence.c.document_version_id == version_id]
    if line_ids:
        scope.append(evidence.c.doc_line_id.in_(line_ids))
    for item in connection.execute(
        sa.select(*evidence.c)
        .where(
            evidence.c.workspace_id == workspace_id,
            sa.or_(*scope),
            # A person's Verify adds a newer row; leaving it out restores the reading.
            sa.or_(
                evidence.c.verification.is_(None), evidence.c.verification != "user"
            ),
        )
        .order_by(evidence.c.created_at, evidence.c.id)
    ).mappings():
        name = str(item["field_name"])
        if item["document_version_id"] is not None:
            header_evidence[name] = item
        elif item["doc_line_id"] is not None:
            line_evidence.setdefault(cast(UUID, item["doc_line_id"]), {})[name] = item
    return _make_document(row, lines, "", header_evidence, line_evidence)


def _has_ai_value(document: Document) -> bool:
    items = [
        getattr(document.header, name) for name in type(document.header).model_fields
    ]
    items.extend(
        getattr(line, name)
        for line in document.lines
        for name in type(line).model_fields
    )
    return any(
        isinstance(item, FieldValue)
        and (item.origin is FieldOrigin.AI or item.source is FieldSource.AI)
        for item in items
    )


def _plain(value: object) -> object:
    return value.value if isinstance(value, FieldValue) else None


def _payment_values_changed(before: Document, after: Document) -> bool:
    """A person changed a value the payment rests on (compared, never printed)."""

    for name in _HEADER_VALUES:
        if _plain(getattr(before.header, name, None)) != _plain(
            getattr(after.header, name, None)
        ):
            return True
    if len(before.lines) != len(after.lines):
        return True
    after_lines = {line.line_no: line for line in after.lines}
    for line in before.lines:
        other = after_lines.get(line.line_no)
        if other is None:
            return True
        if any(
            _plain(getattr(line, name)) != _plain(getattr(other, name))
            for name in _LINE_VALUES
        ):
            return True
    return False


def _gap_kind(gap: str) -> str:
    # "line 3 ..." -> "line N ..." so the same gap on different lines is one kind.
    return re.sub(r"line \d+", "line N", gap)


def _not_matched_label(
    final_case: CaseResult | None, totals: dict[str, Counter[str]]
) -> str:
    """Why a proved invoice is not Matched today (rule off).

    Where the only open checks are the ones the proof lifts, nobody has checked the
    invoice yet: that is the click the rule saves, not a wrong result.
    """

    if final_case is None:
        return "WOULD BE WRONG: the case did not end Matched"
    checks = [
        *final_case.checks,
        *(c for line in final_case.lines for c in line.checks),
    ]
    open_ids = {
        c.check_id
        for c in checks
        if c.result not in (CheckOutcome.PASS, CheckOutcome.INFO)
    }
    for check_id in open_ids:
        totals.setdefault(
            "open checks today on proved invoices not Matched", Counter()
        )[check_id] += 1
    if open_ids <= _WAITS_FOR_A_PERSON:
        return "... proved, and today it only waits for a person's check"
    return "WOULD BE WRONG: the case did not end Matched"


def measure(engine: Engine, run_date: date) -> dict[str, Counter[str]]:
    totals: dict[str, Counter[str]] = {
        "invoices": Counter(),
        "gaps": Counter(),
        "final status of invoices not proved": Counter(),
        "number of gaps on invoices not proved": Counter(),
    }
    service = ReconciliationService(engine)
    with engine.connect() as connection:
        workspace_ids = list(
            connection.scalars(sa.select(metadata.tables["workspace"].c.id))
        )
    for workspace_id in workspace_ids:
        try:
            snapshot, _manifest, config, *_rest = service._load_snapshot(
                workspace_id, run_date=run_date, scope={"kind": "all"}
            )
        except sa.exc.NoResultFound:
            continue  # a workspace with no active configuration has no runs
        invoice_ids = [
            item.document_id
            for item in snapshot.documents
            if item.document.header.doc_type is DocType.INVOICE
        ]
        totals["invoices"]["invoices ready now (all readers)"] += len(invoice_ids)
        if not invoice_ids:
            continue
        with engine.connect() as connection:
            ai_versions = _ai_versions(connection, workspace_id, invoice_ids)
            before = {
                document_id: _before_a_person(connection, workspace_id, version_id)
                for document_id, version_id in ai_versions.items()
            }
        if not before:
            continue
        current = {item.document_id: item for item in snapshot.documents}
        shadow = ReconciliationSnapshot(
            documents=tuple(
                item.model_copy(
                    update={
                        "document": before[item.document_id],
                        "version_id": ai_versions[item.document_id],
                    }
                )
                if item.document_id in before
                else item
                for item in snapshot.documents
            ),
            links=tuple(
                # Before a person confirmed it, the link was a suggestion.
                link.model_copy(update={"state": LinkState.SUGGESTED})
                if link.from_document_id in before and link.state is LinkState.CONFIRMED
                else link
                for link in snapshot.links
            ),
            opening_balances=snapshot.opening_balances,
            vendor_pan_by_id=snapshot.vendor_pan_by_id,
            rejected_invoice_ids=tuple(
                item for item in snapshot.rejected_invoice_ids if item not in before
            ),
        )
        off: ReconciliationConfig = config.model_copy(update={"proof_by_match": "off"})
        on: ReconciliationConfig = config.model_copy(update={"proof_by_match": "on"})
        final = {case.invoice_id: case for case in evaluate(snapshot, off, run_date)}
        shadow_cases: tuple[CaseResult, ...] = evaluate(shadow, on, run_date)
        # Second question: the same unverified readings, but with the links as people
        # left them (the one "Confirm PO" click a handwritten number keeps, D-005).
        one_click = totals.setdefault(
            "with only the PO link confirmed by a person", Counter()
        )
        with_links = shadow.model_copy(update={"links": snapshot.links})
        for case in evaluate(with_links, on, run_date):
            if case.invoice_id not in before:
                continue
            final_case = final.get(case.invoice_id)
            ended_matched = final_case is not None and final_case.status in _MATCHED
            if not any(check.check_id == "s1.proved_by_match" for check in case.checks):
                one_click["not proved (a person still checks values)"] += 1
                continue
            one_click["WOULD NEED ONLY THAT ONE CLICK (proved)"] += 1
            changed = _payment_values_changed(
                before[case.invoice_id], current[case.invoice_id].document
            )
            if changed:
                one_click["WOULD BE WRONG: a person later changed a payment value"] += 1
            if not ended_matched:
                one_click[_not_matched_label(final_case, {})] += 1
        for case in shadow_cases:
            if case.invoice_id not in before:
                continue
            count = totals["invoices"]
            count["invoices read by AI"] += 1
            if not _has_ai_value(before[case.invoice_id]):
                # Self-check: the rebuilt copy must still carry the AI's values.
                count["LOADER PROBLEM: the copy before a person has no AI value"] += 1
            final_case = final.get(case.invoice_id)
            ended_matched = final_case is not None and final_case.status in _MATCHED
            if ended_matched:
                count["... that ended Matched after people verified"] += 1
            proved = any(
                check.check_id == "s1.proved_by_match" for check in case.checks
            )
            if proved:
                changed = _payment_values_changed(
                    before[case.invoice_id], current[case.invoice_id].document
                )
                count["WOULD GO STRAIGHT THROUGH (proved, no person)"] += 1
                if changed:
                    count["WOULD BE WRONG: a person later changed a payment value"] += 1
                if not ended_matched:
                    count[_not_matched_label(final_case, totals)] += 1
                if not changed and ended_matched:
                    count["... proved and right"] += 1
                continue
            count["not proved (a person still checks, as today)"] += 1
            if ended_matched and not _payment_values_changed(
                before[case.invoice_id], current[case.invoice_id].document
            ):
                # The reading was right all along: these are the clicks the rule could save.
                count[
                    "... not proved, though no payment value was changed and it ended Matched"
                ] += 1
            gaps = {
                _gap_kind(gap)
                for check in case.checks
                for gap in check.evidence.get("proof_gaps", [])
            }
            if not gaps:
                gaps = {
                    "no liftable check (blocked earlier: duplicate, unlinked or unreadable)"
                }
            for gap in gaps:
                totals["gaps"][gap] += 1
            totals["number of gaps on invoices not proved"][str(len(gaps))] += 1
            status = final_case.status.value if final_case is not None else "no case"
            totals["final status of invoices not proved"][status] += 1
            if ended_matched:
                # One line per invoice: everything that stopped the rule on it.
                totals.setdefault(
                    "what stopped each invoice that ended Matched", Counter()
                )[" + ".join(sorted(gaps))] += 1
    return totals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    url = os.environ.get("RB_DATABASE_URL")
    if not url:
        parser.error("RB_DATABASE_URL is required")
    engine = _read_only_engine(url)
    with engine.connect() as connection:
        # Refuse to go on unless the server itself will reject every write.
        if connection.scalar(sa.text("SHOW transaction_read_only")) != "on":
            parser.error("the connection is not read-only; nothing was read")
    print("connection is read-only (the server refuses writes)")
    totals = measure(engine, args.run_date)
    for title, counter in totals.items():
        print(f"== {title}")
        if not counter:
            print("   (none)")
        for name, count in sorted(
            counter.items(), key=lambda item: (-item[1], item[0])
        ):
            print(f"   {count:5d}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
