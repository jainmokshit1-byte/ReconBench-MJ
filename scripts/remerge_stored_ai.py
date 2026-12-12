"""One-off operator script: re-merge an AI-read invoice from its STORED AI answer, 0 provider calls.

Use after a rules/merge change (for example consensus.v4) when a document that was read by AI
earlier should get the new merge without asking the provider again. The new AI version is made
by the code a fresh AI reading uses: ``ConsensusService._process`` (merge, second reading,
consensus decisions, ``IngestionService.append_ai_version``, ``reading_state.mark_ready``, the
D-016 auto-verify hook and the vendor follow-up job). Only its inputs differ: the answer comes
from ``ai_cache`` instead of the provider, and the page images are rendered again from the
stored source file (the sandbox has no network) and checked against the request's
``subject_version`` fingerprint.

What this script changes, all in ONE transaction:
  1. the document goes back to its rules version (the one the AI version derives from) in the
     ``waiting`` state, the page images of that version are stored again;
  2. the earlier consensus run of the stored request is re-queued (status ``queued``). Its
     decision rows are append-only (trigger), so they stay; the new pass adds only decisions
     for field keys that have no row yet (INSERT ... ON CONFLICT DO NOTHING, active only
     inside this call). The audit entry records the old run id and the kept decision count;
  3. the consensus service runs in-process on a single shared connection, appends a NEW AI
     version (derived from the rules version, seq + 1) and marks the document ready.
The earlier AI version stays in the version history.

Person edits: no code path carries a person's edit or verification into a newly made AI
version (the merge only protects values held by a person in the *rules* reading). A document
whose current AI version has a person's correction, verification mark, or a manual version is
REFUSED. System checks (D-016) are redone by the new version's own auto-verify pass.

Refuses (skips with a reason, writes nothing): document missing or withdrawn; not ``ready``
(waiting/reading/failed); current version is not an AI version made by the system; the rules
version it derives from is missing, manual or itself an AI version; person edits found; no
succeeded and applied vision request for the rules version; no stored answer in ``ai_cache``;
no succeeded consensus run to reuse; the re-rendered pages do not match the request's
fingerprint; the consensus run does not succeed.

Provider calls: this script never builds a provider. In addition the process refuses any
network connection other than the database and the object store (socket guard) and the
number of ``ai_request`` and ``ai_call_log`` rows of the workspace must be unchanged at the
end (asserted).

With ``--restore-previous-ai`` (default off) a READY document whose current version is a
system-made rules version (after a failed "Read again with AI") is accepted: the newest
earlier AI request of that rules version whose run made a system ``ai_first`` version is
re-merged from its stored answer, the same way, without the "current must be AI" check.

Dry run by default (everything is done, summarised, then ROLLED BACK); ``--apply`` commits.
Prints counts, booleans and field names only, never amounts, names, GSTINs or numbers.

    docker cp scripts/remerge_stored_ai.py reconbench-api-1:/tmp/remerge_stored_ai.py
    docker exec -w /app/backend -e PYTHONPATH=/app/backend reconbench-api-1 \
        /app/backend/.venv/bin/python /tmp/remerge_stored_ai.py \
        --workspace <id> --document <id> [--document <id>] [--apply]

(``/app/scripts`` does not exist in the image, so the file is copied to /tmp. It must run from
a file, not from stdin: the page renderer spawns a child process that re-imports the main file.)
Needs the api container's environment (RB_DATABASE_URL, RB_S3_*).
"""

from __future__ import annotations

import argparse
import faulthandler
import socket
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any, cast
from urllib.parse import urlparse
from uuid import UUID

import sqlalchemy as sa
from reconbench_app import reading_state
from reconbench_app.ai import vision
from reconbench_app.ai.consensus import ConsensusService
from reconbench_app.ai.contracts import VisionOutput
from reconbench_app.audit import write_audit_event
from reconbench_app.authorization import ActorContext
from reconbench_app.db.metadata import metadata
from reconbench_app.extraction.vision_pages import vision_pages_isolated
from reconbench_core.extraction.merge import CROSS_CHECK_KEY, FILL_REASON
from sqlalchemy.engine import Connection, Engine

DOCUMENTS = metadata.tables["document"]
VERSIONS = metadata.tables["document_version"]
LINES = metadata.tables["doc_line"]
EVIDENCE = metadata.tables["field_evidence"]
REQUESTS = metadata.tables["ai_request"]
CALLS = metadata.tables["ai_call_log"]
CACHE = metadata.tables["ai_cache"]
RUNS = metadata.tables["consensus_run"]
DECISIONS = metadata.tables["consensus_decision"]
AUDIT_ACTION = "document.remerge_stored_ai"

Followup = Callable[[Connection, UUID, UUID, UUID, str], None]


class Refused(Exception):
    """The document must not be re-merged (a reason, no data)."""


def _keep_first_decisions(
    conn: Connection,
    cursor: Any,
    statement: str,
    parameters: Any,
    context: Any,
    executemany: bool,
) -> tuple[str, Any]:
    """``consensus_decision`` is append-only (a trigger forbids UPDATE and DELETE) and holds
    one row per (run, field key); the run of a request is unique. The first reading's
    decisions therefore stay as they were, and only keys without a row yet are added."""

    del conn, cursor, context, executemany
    if statement.startswith("INSERT INTO consensus_decision "):
        statement += " ON CONFLICT DO NOTHING"
    return statement, parameters


def _decision_count(connection: Connection, workspace_id: UUID, run_id: UUID) -> int:
    return int(
        connection.scalar(
            sa.select(sa.func.count())
            .select_from(DECISIONS)
            .where(
                DECISIONS.c.workspace_id == workspace_id,
                DECISIONS.c.consensus_run_id == run_id,
            )
        )
        or 0
    )


class _SharedEngine:
    """An engine look-alike whose ``connect()`` and ``begin()`` use ONE connection.

    ``ConsensusService`` opens several short transactions; here they all run inside the
    caller's single transaction (``begin()`` is a savepoint), so a dry run can roll back all.
    """

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    @contextmanager
    def connect(self) -> Iterator[Connection]:
        yield self._connection

    @contextmanager
    def begin(self) -> Iterator[Connection]:
        with self._connection.begin_nested():
            yield self._connection


# ----------------------------------------------------------------------------- snapshots


def _latest_evidence(
    connection: Connection, workspace_id: UUID, version_id: UUID
) -> tuple[dict[str, str | None], dict[tuple[int, str], str | None], int]:
    """Latest value text per header field and per (line_no, field); and the line count."""

    lines = (
        connection.execute(
            sa.select(LINES.c.id, LINES.c.line_no).where(
                LINES.c.workspace_id == workspace_id,
                LINES.c.document_version_id == version_id,
            )
        )
        .mappings()
        .all()
    )
    line_no = {row["id"]: int(row["line_no"]) for row in lines}
    rows = (
        connection.execute(
            sa.select(EVIDENCE)
            .where(
                EVIDENCE.c.workspace_id == workspace_id,
                sa.or_(
                    EVIDENCE.c.document_version_id == version_id,
                    EVIDENCE.c.doc_line_id.in_(list(line_no))
                    if line_no
                    else sa.false(),
                ),
            )
            .order_by(EVIDENCE.c.created_at, EVIDENCE.c.id)
        )
        .mappings()
        .all()
    )
    header: dict[str, str | None] = {}
    per_line: dict[tuple[int, str], str | None] = {}
    for row in rows:
        if row["doc_line_id"] is None:
            header[str(row["field_name"])] = row["value_text"]
        else:
            per_line[(line_no[row["doc_line_id"]], str(row["field_name"]))] = row[
                "value_text"
            ]
    return header, per_line, len(line_no)


def _snapshot(
    connection: Connection, workspace_id: UUID, version_id: UUID
) -> dict[str, Any]:
    version = (
        connection.execute(
            sa.select(VERSIONS.c.seq, VERSIONS.c.extras).where(
                VERSIONS.c.workspace_id == workspace_id, VERSIONS.c.id == version_id
            )
        )
        .mappings()
        .one()
    )
    header_extras = dict((version["extras"] or {}).get("header") or {})
    header, per_line, line_count = _latest_evidence(
        connection, workspace_id, version_id
    )
    cross = [
        item
        for item in header_extras.get(CROSS_CHECK_KEY, ())
        if isinstance(item, Mapping)
    ]
    return {
        "seq": int(version["seq"]),
        "header": header,
        "lines": per_line,
        "line_count": line_count,
        "review_fields": sorted(
            str(name) for name in header_extras.get("review_fields", ())
        ),
        "filled": sum(1 for item in cross if item.get("reason") == FILL_REASON),
    }


def _empty(value: str | None) -> bool:
    return value is None or value == ""


def _changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    header_changed = sorted(
        name
        for name in set(before["header"]) | set(after["header"])
        if before["header"].get(name) != after["header"].get(name)
    )
    line_changed: Counter[str] = Counter()
    line_filled: Counter[str] = Counter()
    for key in set(before["lines"]) | set(after["lines"]):
        old, new = before["lines"].get(key), after["lines"].get(key)
        if old != new:
            line_changed[key[1]] += 1
        if _empty(old) and not _empty(new):
            line_filled[key[1]] += 1
    return {
        "header_fields_changed": header_changed,
        "line_fields_changed": dict(sorted(line_changed.items())),
        "line_cells_empty_to_filled": sum(line_filled.values()),
        "line_cells_empty_to_filled_by_field": dict(sorted(line_filled.items())),
    }


# ----------------------------------------------------------------------------- guards


_person_edits = (
    vision.person_edits
)  # moved into the app so "Read again with AI" shares it


def _previous_ai_request(
    connection: Connection, workspace_id: UUID, document_id: UUID, rules_id: UUID
) -> tuple[Mapping[str, Any], UUID]:
    """The newest AI request of the rules version that still has a usable stored answer.

    Used after a failed "Read again with AI" left the rules version current. The request
    succeeded and applied, has its cached answer key, and its consensus run succeeded on
    this rules version with a result that is an existing system-made ``ai_first`` version
    of this document derived from the rules version. Returns the request and that version.
    """

    requests = (
        connection.execute(
            sa.select(REQUESTS)
            .where(
                REQUESTS.c.workspace_id == workspace_id,
                REQUESTS.c.subject_id == rules_id,
                REQUESTS.c.hook == vision.HOOK,
                REQUESTS.c.shadow.is_(False),
                REQUESTS.c.request_state == "succeeded",
                REQUESTS.c.apply_outcome == "applied",
                REQUESTS.c.cache_key.is_not(None),
            )
            .order_by(REQUESTS.c.created_at.desc())
        )
        .mappings()
        .all()
    )
    for request in requests:
        result_id = connection.scalar(
            sa.select(RUNS.c.result_version_id).where(
                RUNS.c.workspace_id == workspace_id,
                RUNS.c.ai_request_id == request["id"],
                RUNS.c.status == "succeeded",
                RUNS.c.document_version_id == rules_id,
            )
        )
        if result_id is None:
            continue
        previous = (
            connection.execute(
                sa.select(VERSIONS).where(
                    VERSIONS.c.workspace_id == workspace_id,
                    VERSIONS.c.id == result_id,
                    VERSIONS.c.document_id == document_id,
                    VERSIONS.c.extraction_method == "ai_first",
                    VERSIONS.c.created_by.is_(None),
                    VERSIONS.c.derived_from_version_id == rules_id,
                )
            )
            .mappings()
            .one_or_none()
        )
        if previous is not None:
            return request, cast(UUID, previous["id"])
    raise Refused(
        "no earlier AI request of the rules version with a succeeded run that made "
        "a system AI version"
    )


def _provider_rows(connection: Connection, workspace_id: UUID) -> tuple[int, int]:
    requests = connection.scalar(
        sa.select(sa.func.count())
        .select_from(REQUESTS)
        .where(REQUESTS.c.workspace_id == workspace_id)
    )
    calls = connection.scalar(
        sa.select(sa.func.count())
        .select_from(CALLS)
        .where(CALLS.c.workspace_id == workspace_id)
    )
    return int(requests or 0), int(calls or 0)


# ----------------------------------------------------------------------------- the work


def remerge_document(
    connection: Connection,
    *,
    workspace_id: UUID,
    document_id: UUID,
    ingestion: Any,
    enqueue_followup: Followup | None,
    ocr_languages: tuple[str, ...] = ("eng",),
    restore_previous_ai: bool = False,
) -> dict[str, Any]:
    """Re-merge one document inside the caller's transaction (no commit, no rollback).

    ``restore_previous_ai``: the document's current version is a rules version (a failed
    "Read again with AI" fell back to it) and the AI version made from it earlier is
    rebuilt from its stored answer; see ``_previous_ai_request``.

    Raises ``Refused`` before changing anything, or after changing something when the
    consensus run does not succeed (the caller then rolls back). Returns the summary.
    """

    document = (
        connection.execute(
            sa.select(DOCUMENTS)
            .where(
                DOCUMENTS.c.workspace_id == workspace_id, DOCUMENTS.c.id == document_id
            )
            .with_for_update()
        )
        .mappings()
        .one_or_none()
    )
    if document is None:
        raise Refused("document not found in this workspace")
    if document["withdrawn_at"] is not None or document["current_version_id"] is None:
        raise Refused("document is withdrawn")
    if document["reading_state"] != reading_state.READY:
        raise Refused(f"document is {document['reading_state']}, not ready")
    current_id = cast(UUID, document["current_version_id"])
    current = (
        connection.execute(
            sa.select(VERSIONS).where(
                VERSIONS.c.workspace_id == workspace_id, VERSIONS.c.id == current_id
            )
        )
        .mappings()
        .one()
    )
    if restore_previous_ai:
        # A parsed rules version carries the uploader as ``created_by``; only the
        # method tells it from a person's manual version (which person_edits also counts).
        if current["extraction_method"] not in {"pdf_text", "pdf_ocr"}:
            raise Refused("current version is not a rules version")
        rules_id = current_id
        rules = current
    else:
        if (
            current["extraction_method"] != "ai_first"
            or current["created_by"] is not None
        ):
            raise Refused("current version is not a system-made AI version")
        rules_id = cast(UUID | None, current["derived_from_version_id"])
        rules = (
            connection.execute(
                sa.select(VERSIONS).where(
                    VERSIONS.c.workspace_id == workspace_id, VERSIONS.c.id == rules_id
                )
            )
            .mappings()
            .one_or_none()
            if rules_id is not None
            else None
        )
        if rules is None:
            raise Refused("the rules version the AI version derives from is missing")
        if rules["extraction_method"] in {"ai_first", "manual"}:
            raise Refused(
                "the version the AI version derives from is not a rules reading"
            )
    edits = _person_edits(connection, workspace_id, document_id, current_id)
    if edits:
        raise Refused(f"person edits found ({edits}); no carry-over path for them")

    if restore_previous_ai:
        stored, previous_ai_id = _previous_ai_request(
            connection, workspace_id, document_id, cast(UUID, rules_id)
        )
    else:
        previous_ai_id = current_id
        request = (
            connection.execute(
                sa.select(REQUESTS)
                .where(
                    REQUESTS.c.workspace_id == workspace_id,
                    REQUESTS.c.subject_id == rules_id,
                    REQUESTS.c.hook == vision.HOOK,
                    REQUESTS.c.shadow.is_(False),
                )
                .order_by(REQUESTS.c.created_at.desc())
            )
            .mappings()
            .all()
        )
        if not request:
            raise Refused("no AI request for the rules version")
        usable = [
            row
            for row in request
            if row["request_state"] == "succeeded"
            and row["apply_outcome"] == "applied"
            and row["cache_key"] is not None
        ]
        if not usable:
            raise Refused("the AI request did not succeed and apply")
        stored = usable[0]
    answer = connection.scalar(
        sa.select(CACHE.c.response).where(
            CACHE.c.workspace_id == workspace_id,
            CACHE.c.cache_key == stored["cache_key"],
        )
    )
    if not isinstance(answer, Mapping):
        raise Refused("no stored answer (cache entry missing)")
    run = (
        connection.execute(
            sa.select(RUNS)
            .where(
                RUNS.c.workspace_id == workspace_id,
                RUNS.c.ai_request_id == stored["id"],
            )
            .with_for_update()
        )
        .mappings()
        .one_or_none()
    )
    if (
        run is None
        or run["status"] != "succeeded"
        or run["document_version_id"] != rules_id
        or run["result_version_id"] != previous_ai_id
    ):
        raise Refused(
            "no succeeded consensus run for this request and version to reuse"
        )

    subject = vision.load_subject(connection, workspace_id, cast(UUID, rules_id))
    if subject is None or subject.object_key is None or not subject.pages:
        raise Refused("source file or page list of the rules version is not available")
    rendered = vision_pages_isolated(
        ingestion._read_object(subject.object_key),
        subject.pages,
        languages=ocr_languages,
    )
    if rendered is None or [page.page for page in rendered] != list(subject.pages):
        raise Refused("the pages could not be rendered again")
    if vision.fingerprint(rendered) != str(stored["subject_version"]):
        raise Refused(
            "the re-rendered pages differ from the pages the AI read (fingerprint)"
        )

    # ---- from here on the transaction is changed; the caller rolls back on any failure.
    before = _snapshot(connection, workspace_id, previous_ai_id)
    provider_rows_before = _provider_rows(connection, workspace_id)
    decision_count = _decision_count(connection, workspace_id, cast(UUID, run["id"]))
    vision.store_pages(connection, workspace_id, cast(UUID, rules_id), rendered)
    pages = vision.load_pages(
        connection, workspace_id, cast(UUID, rules_id), with_bytes=True
    )
    context = vision.context_for(
        connection, workspace_id, cast(UUID, rules_id), document["doc_type"], pages
    )
    validation = vision.validate_vision(
        VisionOutput.model_validate(dict(answer)), context
    )
    retagged = int(validation.check.dropped.get("retagged_tax", 0))

    if not reading_state.mark_waiting(
        connection, workspace_id, document_id, reread=True
    ):
        raise Refused("the reading state changed")
    connection.execute(
        sa.update(DOCUMENTS)
        .where(DOCUMENTS.c.workspace_id == workspace_id, DOCUMENTS.c.id == document_id)
        .values(current_version_id=rules_id)
    )
    connection.execute(
        sa.update(RUNS)
        .where(RUNS.c.workspace_id == workspace_id, RUNS.c.id == run["id"])
        .values(
            status="queued",
            summary=sa.null(),
            error_code=None,
            result_version_id=None,
            finished_at=None,
            consensus_version=_consensus_version(),
        )
    )
    service = ConsensusService(
        cast(Engine, _SharedEngine(connection)),
        ocr_languages=ocr_languages,
        enqueue_followup=enqueue_followup,
        append_ai_version=ingestion.append_ai_version,
    )
    sa.event.listen(
        connection, "before_cursor_execute", _keep_first_decisions, retval=True
    )
    try:
        outcome = service._process(workspace_id, cast(UUID, run["id"]))
    finally:
        sa.event.remove(connection, "before_cursor_execute", _keep_first_decisions)
    if outcome != "succeeded":
        raise Refused(f"the consensus run ended {outcome}")

    after_document = (
        connection.execute(
            sa.select(DOCUMENTS.c.current_version_id, DOCUMENTS.c.reading_state).where(
                DOCUMENTS.c.workspace_id == workspace_id, DOCUMENTS.c.id == document_id
            )
        )
        .mappings()
        .one()
    )
    new_id_value = cast(UUID, after_document["current_version_id"])
    if (
        new_id_value in {current_id, previous_ai_id, rules_id}
        or after_document["reading_state"] != "ready"
    ):
        raise Refused("no new AI version was made")
    decisions_after = _decision_count(connection, workspace_id, cast(UUID, run["id"]))
    provider_rows_after = _provider_rows(connection, workspace_id)
    if provider_rows_after != provider_rows_before:
        raise AssertionError(
            "provider ledger rows changed: a provider call was recorded"
        )
    after = _snapshot(connection, workspace_id, new_id_value)
    change = _changes(before, after)
    summary = {
        "stored_answer_found": True,
        "provider_calls": 0,
        "version_seq_before": before["seq"],
        "version_seq_after": after["seq"],
        "person_edits_found": edits,
        "person_edits_carried": "none to carry (none found)",
        "pages_fingerprint_matches": True,
        "retagged_totals_in_answer": retagged,
        "line_fields_filled_by_merge": after["filled"],
        "review_fields_before": before["review_fields"],
        "review_fields_after": after["review_fields"],
        "lines_before": before["line_count"],
        "lines_after": after["line_count"],
        **change,
        "_new_version_id": new_id_value,
        "_old_version_id": previous_ai_id,
        "_rules_version_id": rules_id,
        "_run_id": run["id"],
        "consensus_decisions_kept_from_first_reading": decision_count,
        "consensus_decisions_added": decisions_after - decision_count,
        "_old_decision_count": decision_count,
    }
    write_audit_event(
        connection,
        ActorContext(workspace_id, cast(UUID, None), cast(Any, None)),
        action=cast(Any, AUDIT_ACTION),
        target_type="document",
        target_id=document_id,
        before_state={
            "document_version_id": str(current_id),
            "version_seq": before["seq"],
            "consensus_run_id": str(run["id"]),
            "consensus_decisions_kept": decision_count,
        },
        after_state={
            "document_version_id": str(new_id_value),
            "version_seq": after["seq"],
            "provider_calls": 0,
        },
        reason="Re-merged from the stored AI answer by operator script (0 provider calls).",
    )
    return summary


def _consensus_version() -> str:
    from reconbench_core.extraction.consensus import CONSENSUS_VERSION

    return str(CONSENSUS_VERSION)


def remerge(
    engine: Engine,
    *,
    workspace_id: UUID,
    document_id: UUID,
    ingestion: Any,
    enqueue_followup: Followup | None,
    apply: bool,
    ocr_languages: tuple[str, ...] = ("eng",),
    restore_previous_ai: bool = False,
) -> dict[str, Any]:
    """One document in its own transaction: commit on ``apply`` and success, else roll back."""

    with engine.connect() as connection:
        try:
            summary = remerge_document(
                connection,
                workspace_id=workspace_id,
                document_id=document_id,
                ingestion=ingestion,
                enqueue_followup=enqueue_followup,
                ocr_languages=ocr_languages,
                restore_previous_ai=restore_previous_ai,
            )
        except (Refused, AssertionError) as problem:
            connection.rollback()
            return {"refused": True, "reason": str(problem) or type(problem).__name__}
        except BaseException:
            connection.rollback()
            raise
        if apply:
            connection.commit()
        else:
            connection.rollback()
    summary["applied"] = apply
    return summary


# ----------------------------------------------------------------------------- main


def _install_socket_guard(allowed_urls: Sequence[str]) -> None:
    """Refuse every outbound connection except the database and the object store."""

    allowed_ips: set[str] = {"127.0.0.1", "::1"}
    for url in allowed_urls:
        host = urlparse(url if "://" in url else f"//{url}").hostname
        if host:
            for info in socket.getaddrinfo(host, None):
                allowed_ips.add(str(info[4][0]))
    original = socket.socket.connect

    def guarded(self: socket.socket, address: Any) -> Any:
        if self.family != socket.AF_UNIX and str(address[0]) not in allowed_ips:
            raise RuntimeError(
                "blocked: outbound connection outside database and object store"
            )
        return original(self, address)

    socket.socket.connect = guarded  # type: ignore[method-assign]


def _print(document_id: UUID, summary: dict[str, Any]) -> None:
    print(f"document {document_id}:")
    if summary.get("refused"):
        print(f"  REFUSED: {summary['reason']}")
        return
    for key, value in summary.items():
        if key.startswith("_"):
            continue
        print(f"  {key}: {value}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else ""
    )
    parser.add_argument("--workspace", type=UUID, required=True)
    parser.add_argument("--document", type=UUID, action="append", required=True)
    parser.add_argument(
        "--apply", action="store_true", help="commit; without it a dry run"
    )
    parser.add_argument(
        "--restore-previous-ai",
        action="store_true",
        help="the document fell back to its rules version after a failed re-read with AI: "
        "rebuild the earlier AI version from its stored answer",
    )
    arguments = parser.parse_args(argv)
    if getattr(sys.modules["__main__"], "__file__", "") == "<stdin>":
        parser.error(
            "run it from a file (docker cp), not from stdin: the page renderer needs it"
        )
    faulthandler.dump_traceback_later(
        900, exit=True
    )  # a stuck run never holds locks for long

    from reconbench_app.ingestion import IngestionService
    from reconbench_app.jobs import make_s3_client, register_ingestion_tasks
    from reconbench_app.settings import Settings
    from reconbench_app.storage import S3ObjectStore

    settings = Settings()
    _install_socket_guard([settings.database_url, settings.s3_endpoint_url])
    engine = sa.create_engine(settings.database_url, pool_pre_ping=True)
    s3_client = make_s3_client(settings)
    _app, queue = register_ingestion_tasks(settings, engine, s3_client)
    languages = tuple(settings.pdf_ocr_languages.split("+"))
    ingestion = IngestionService(
        engine,
        S3ObjectStore(s3_client, settings.s3_bucket),
        queue,
        ocr_languages=languages,
    )

    def followup(
        connection: Connection,
        workspace_id: UUID,
        document_id: UUID,
        source_file_id: UUID,
        doc_type: str,
    ) -> None:
        # The same follow-up the consensus worker queues after a fresh AI version.
        queue.enqueue("resolve_vendors", file_id=source_file_id, connection=connection)
        if doc_type == "po":
            queue.enqueue_recompute_po(
                workspace_id=workspace_id,
                po_document_id=document_id,
                connection=connection,
            )

    exit_code = 0
    try:
        for document_id in arguments.document:
            summary = remerge(
                engine,
                workspace_id=arguments.workspace,
                document_id=document_id,
                ingestion=ingestion,
                enqueue_followup=followup,
                apply=arguments.apply,
                ocr_languages=languages,
                restore_previous_ai=arguments.restore_previous_ai,
            )
            _print(document_id, summary)
            if summary.get("refused"):
                exit_code = 1
    finally:
        engine.dispose()
    mode = "APPLIED" if arguments.apply else "DRY RUN (rolled back, nothing written)"
    print(mode)
    if arguments.apply:
        print(
            "Queued by the merge: vendor resolution per file (it queues link matching). "
            "Then run a new Reconciliation."
        )
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
