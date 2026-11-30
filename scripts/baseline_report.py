"""Baseline accuracy table: rules + OCR only, by document type and digital / scanned.

MEASUREMENT ONLY. Reads the owner's local truth set with the app's real parsers
(the same ``read_file`` the accuracy bench uses) and prints counts. It never calls a
model provider (no vision code is imported or run), never writes to the database,
and never prints a value, a name, a file name or a document id: only counts.

Unit of evidence (docs/accuracy-plan.md §2.5): a truth document is one unique
document, whatever number of copies, re-scans or photos of it were read. A (document,
cell) result is *correct* only if it is correct in every copy read, *wrong* if any
copy gave a wrong value, otherwise *missing*. A document is counted once per class: a
document that has both a digital copy and a scanned copy appears in both columns, each
scored only on its own copies. Class of one copy = "scanned" when any of its own pages
was read by OCR, "digital" when none was, "structured" for XML/CSV, taken from the
parser's page flags (``ParseResult.page_texts[].is_ocr``).

Line cells (qty, rate, amount, description, HSN) are counted per truth line row, with
rows aligned exactly as ``accuracy_vision_eval.line_cells`` aligns them (by amount,
else by quantity). Their unique-document count ``n`` is the number of documents
behind the rows (rows of one document are correlated).

Run it inside the worker image, no network, like ``make accuracy-bench``:

    docker run --rm --network none \\
      -v "$PWD/backend/reconbench_core:/app/backend/reconbench_core:ro" \\
      -v "$PWD/backend/reconbench_app:/app/backend/reconbench_app:ro" \\
      -v "$PWD/scripts:/app/scripts:ro" -v "$PWD/work:/app/work" \\
      reconbench-worker /app/backend/.venv/bin/python /app/scripts/baseline_report.py
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from reconbench_app.extraction.einvoice_keys import einvoice_keys
from reconbench_core.extraction.pages import split_pages
from reconbench_core.schema import DocType, Document, FileFormat
from reconbench_core.version import ENGINE_VERSION

from scripts import accuracy_bench as bench
from scripts import accuracy_vision_eval as vision_eval

TYPES = (DocType.INVOICE, DocType.PO, DocType.GRN)
CLASSES = ("digital", "scanned")
STRUCTURED = "structured"

# (row label, kind, cell names). kind "h" = header field, "l" = line cell.
ROWS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("doc_no", "h", ("doc_no",)),
    ("doc_date", "h", ("doc_date",)),
    ("supplier name", "h", ("vendor_name",)),
    ("supplier GSTIN", "h", ("vendor_gstin",)),
    ("PO/GRN refs", "h", ("po_refs",)),
    ("taxable", "h", ("taxable_total",)),
    ("tax totals (CGST, SGST, IGST cells)", "h", ("cgst", "sgst", "igst")),
    ("grand total", "h", ("grand_total",)),
    ("line qty", "l", ("quantity",)),
    ("line rate", "l", ("rate",)),
    ("line amount", "l", ("amount",)),
    ("line description", "l", ("description",)),
    ("line HSN/SAC", "l", ("hsn_sac",)),
)
HEADER_NAMES = tuple(name for _, kind, names in ROWS if kind == "h" for name in names)
Key = tuple  # ("h", name) or ("l", row_index, cell)
Cells = dict[Key, str]


def header_cells(truth: bench.TruthDocument, document: Document) -> Cells:
    """Header outcome per field present in the truth: correct, wrong or missing."""

    cells: Cells = {}
    for name in HEADER_NAMES:
        if name not in truth.header:
            continue
        if name == "po_refs" and not hasattr(document.header, "po_refs"):
            continue
        expected = bench._normal(name, truth.header[name])
        actual = bench._normal(name, bench._header_field(document, name))
        if expected is None and actual is None:
            continue
        if expected is None:
            cells[("h", name)] = "wrong"  # a value where the truth has none
        elif actual is None:
            cells[("h", name)] = "missing"
        else:
            cells[("h", name)] = (
                "correct" if bench._same(name, expected, actual) else "wrong"
            )
    return cells


def line_outcomes(truth: bench.TruthDocument, document: Document) -> Cells:
    """Line-cell outcome per truth row (rows aligned as ``line_cells`` aligns them)."""

    cells: Cells = {}
    if truth.lines is None:
        return cells
    got = vision_eval._line_values(document)
    used: set[int] = set()
    for row_index, item in enumerate(truth.lines):
        expected = {
            "amount": vision_eval._decimal(item.get("amount")),
            "quantity": vision_eval._decimal(item.get("quantity")),
            "rate": vision_eval._decimal(item.get("rate")),
            "description": vision_eval._text(item.get("description")),
            "hsn_sac": vision_eval._text(item.get("hsn_sac") or item.get("hsn")),
        }
        match = None
        for index, row in enumerate(got):
            if index in used:
                continue
            if expected["amount"] is not None and row["amount"] != expected["amount"]:
                continue
            if expected["amount"] is None and (
                expected["quantity"] is None or row["quantity"] != expected["quantity"]
            ):
                continue
            match = index
            break
        if match is not None:
            used.add(match)
        for name in ("quantity", "rate", "amount", "description", "hsn_sac"):
            if expected[name] is None:
                continue
            actual = got[match][name] if match is not None else None
            if actual is None:
                cells[("l", row_index, name)] = "missing"
            elif vision_eval._cell_same(name, expected[name], actual):
                cells[("l", row_index, name)] = "correct"
            else:
                cells[("l", row_index, name)] = "wrong"
    return cells


def copy_class(
    outcome: bench.ReadOutcome, document: Document, file_format: FileFormat
) -> str:
    """digital / scanned / structured / unknown, from the copy's own pages."""

    if file_format is not FileFormat.PDF:
        return STRUCTURED
    pages = {page.page: page for page in outcome.result.page_texts}
    own = split_pages(document) or tuple(pages)
    flags = [pages[number].is_ocr for number in own if number in pages]
    if not flags:
        return "unknown"
    return "scanned" if any(flags) else "digital"


def strict(values: list[str]) -> str:
    """Strict unique-document rule: wrong if any copy is wrong, correct only if all are."""

    if "wrong" in values:
        return "wrong"
    return "correct" if all(value == "correct" for value in values) else "missing"


def main() -> int:
    work = ROOT / "work"
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument(
        "--truth", type=Path, default=work / "accuracy-truth" / "truth.json"
    )
    parser.add_argument("--samples", type=Path, default=work / "accuracy-samples")
    # A cache of its own, so the owner's bench cache is not touched.
    parser.add_argument("--cache", type=Path, default=work / "baseline-cache")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument(
        "--languages", default=os.environ.get("RB_PDF_OCR_LANGUAGES", "eng")
    )
    parser.add_argument(
        "--engine", default=os.environ.get("RB_EXTRACTION_ENGINE", "local_hybrid")
    )
    parser.add_argument(
        "--buyer-entities", choices=("truth", "config", "none"), default="truth"
    )
    parser.add_argument(
        "--out", type=Path, default=None, help="also write the markdown here"
    )
    args = parser.parse_args()

    truth = bench.load_truth(args.truth)
    body = bench.config_body(truth, args.buyer_entities)
    languages = tuple(args.languages.split("+"))
    key_path = os.environ.get("RB_EINVOICE_PUBLIC_KEY_FILE")
    key_file = Path(key_path) if key_path else None
    key_bytes = key_file.read_bytes() if key_file is not None else None
    fingerprint = bench.reader_fingerprint(languages, args.engine, key_bytes)

    started = time.monotonic()
    failed_reads = 0

    def read(item: bench.TruthFile) -> bench.ReadOutcome | None:
        try:
            return bench.read_file(
                item,
                args.samples,
                args.cache,
                fingerprint,
                body,
                refresh=args.refresh,
                languages=languages,
                engine_name=args.engine,
                einvoice_public_keys=einvoice_keys(key_file),
            )
        except Exception as error:  # noqa: BLE001  # type only: a message could hold a path
            print(f"read failed: {type(error).__name__}", file=sys.stderr)
            return None

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        reads = dict(
            zip(
                (item.file_id for item in truth.files),
                pool.map(read, truth.files),
                strict=True,
            )
        )

    by_id = truth.by_id()
    # (doc id, class) -> cell key -> outcome of each copy read
    results: dict[tuple[str, str], dict[Key, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    # (doc id, class) -> per-copy effort facts
    effort: dict[tuple[str, str], list[tuple[bool, bool, int, int]]] = defaultdict(list)
    seen_docs: set[str] = set()
    copies = Counter()
    unknown_copies = 0
    spurious = 0
    for truth_file in truth.files:
        outcome = reads[truth_file.file_id]
        if outcome is None or not outcome.result.success:
            failed_reads += 1
            continue
        file_format = bench._format_for(Path(truth_file.path))
        documents = outcome.result.documents
        assigned = bench.assign_truth(
            bench_for_file(truth, truth_file.file_id), documents
        )
        spurious += len(documents) - len(assigned)
        for index, document in enumerate(documents):
            truth_id = assigned.get(index)
            if truth_id is None:
                continue
            klass = copy_class(outcome, document, file_format)
            if klass == "unknown":
                unknown_copies += 1
                continue
            doc = by_id[truth_id]
            cells = {**header_cells(doc, document), **line_outcomes(doc, document)}
            bucket = results[(truth_id, klass)]
            for key, value in cells.items():
                bucket[key].append(value)
            score = bench.score_document(doc, truth_file.file_id, document)
            effort[(truth_id, klass)].append(
                (score.flagged, score.false_safe, score.touch, score.confirm)
            )
            seen_docs.add(truth_id)
            copies[(doc.doc_type.value, klass)] += 1
    not_found = Counter(
        doc.doc_type.value for doc in truth.documents if doc.doc_id not in seen_docs
    )

    # Aggregate: (type, class, row label) -> counts and unique documents.
    table: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
    behind: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    docs_in: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (doc_id, klass), bucket in results.items():
        doc_type = by_id[doc_id].doc_type.value
        docs_in[(doc_type, klass)].add(doc_id)
        for key, values in bucket.items():
            name = key[1] if key[0] == "h" else key[2]
            label = next(
                label for label, kind, names in ROWS if kind == key[0] and name in names
            )
            table[(doc_type, klass, label)][strict(values)] += 1
            behind[(doc_type, klass, label)].add(doc_id)
            if key[0] == "h":
                table[(doc_type, klass, "ALL header cells")][strict(values)] += 1
                behind[(doc_type, klass, "ALL header cells")].add(doc_id)

    def cell(doc_type: str, klass: str, label: str) -> str:
        counts = table.get((doc_type, klass, label))
        if not counts:
            return "n/a"
        total = sum(counts.values())
        rate = 100 * counts["correct"] / total
        unique = len(behind[(doc_type, klass, label)])
        return f"{counts['correct']}/{counts['wrong']}/{counts['missing']} ({rate:.0f}%) n={unique}"

    out: list[str] = []
    out.append("# Baseline: rules + OCR only, 0 AI calls")
    out.append("")
    out.append(
        f"Engine {ENGINE_VERSION}; truth digest `{truth.digest[:12]}`; "
        f"read time {time.monotonic() - started:.0f} s; failed file reads {failed_reads}."
    )
    out.append("")
    out.append(
        "Cell = correct/wrong/missing (correct %) n=unique documents behind the cell. "
        "Strict rule: a cell is correct only if correct in every copy read of that "
        "document in that class; wrong if any copy is wrong. Header cells are counted per "
        "document; line cells per truth row."
    )
    out.append("")
    head = "| field |"
    rule = "|---|"
    for doc_type in TYPES:
        for klass in CLASSES:
            head += f" {doc_type.value} {klass} |"
            rule += "---|"
    out.append(head)
    out.append(rule)
    docs_row = "| **unique documents (copies read)** |"
    for doc_type in TYPES:
        for klass in CLASSES:
            docs_row += (
                f" {len(docs_in[(doc_type.value, klass)])}"
                f" ({copies[(doc_type.value, klass)]}) |"
            )
    out.append(docs_row)
    for label, _kind, _names in (*ROWS, ("ALL header cells", "h", ())):
        row = f"| {label} |"
        for doc_type in TYPES:
            for klass in CLASSES:
                row += f" {cell(doc_type.value, klass, label)} |"
        out.append(row)
    out.append("")
    out.append("## Structured sources (XML/CSV), same cells")
    out.append("")
    out.append("| field | " + " | ".join(f"{t.value} structured" for t in TYPES) + " |")
    out.append("|---|" + "---|" * len(TYPES))
    out.append(
        "| unique documents (copies read) | "
        + " | ".join(
            f"{len(docs_in[(t.value, STRUCTURED)])} ({copies[(t.value, STRUCTURED)]})"
            for t in TYPES
        )
        + " |"
    )
    for label, _kind, _names in (*ROWS, ("ALL header cells", "h", ())):
        out.append(
            f"| {label} | "
            + " | ".join(cell(t.value, STRUCTURED, label) for t in TYPES)
            + " |"
        )
    out.append("")
    out.append("## Human effort proxy (from the bench's own flags)")
    out.append("")
    out.append(
        "Auto-verified = not flagged `needs_verification` in every copy of the document. "
        "False-safe = unflagged with a critical field wrong or a line mismatch in any copy "
        "(a hard zero). Touch = fields a person must type (wrong or missing), confirm = "
        "correct values not trusted (< 0.98); both averaged per copy."
    )
    out.append("")
    out.append(
        "| type | class | unique docs | auto-verified docs | false-safe docs | avg touch/copy | avg confirm/copy |"
    )
    out.append("|---|---|---|---|---|---|---|")
    for doc_type in TYPES:
        for klass in (*CLASSES, STRUCTURED):
            keys = [(d, klass) for d in docs_in[(doc_type.value, klass)]]
            if not keys:
                continue
            all_copies = [item for key in keys for item in effort[key]]
            auto = sum(not any(flag for flag, *_ in effort[key]) for key in keys)
            unsafe = sum(any(safe for _, safe, *_ in effort[key]) for key in keys)
            touch = sum(item[2] for item in all_copies) / len(all_copies)
            confirm = sum(item[3] for item in all_copies) / len(all_copies)
            out.append(
                f"| {doc_type.value} | {klass} | {len(keys)} | {auto} | {unsafe} | "
                f"{touch:.2f} | {confirm:.2f} |"
            )
    out.append("")
    out.append("## Coverage")
    out.append("")
    out.append(
        f"Truth documents never found in any read: invoice {not_found['invoice']}, "
        f"po {not_found['po']}, grn {not_found['grn']}. Parsed documents matching no truth "
        f"document: {spurious}. Copies whose pages could not be classified: {unknown_copies}."
    )
    text = "\n".join(out) + "\n"
    print(text)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 0


def bench_for_file(truth: bench.Truth, file_id: str) -> list[bench.TruthDocument]:
    return truth.for_file(file_id)


if __name__ == "__main__":
    raise SystemExit(main())
