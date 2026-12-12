"""Numbering scheme of the bench set's buyer.

Hardcoded in the core library before D-033 made numbering a workspace setting
(`engine.numbering`). Bench and test data only; the application never reads it.
"""

from __future__ import annotations

from reconbench_core.extraction.numbering import NumberingScheme, RefForm

# PO/YY-YY/MM-NNN, servicepur/YY-YY/MM-NN[N], GRN/<SITE>/YY-YY/MM-NNN, and the bare forms
# of a PO number.
SCHEME_FY_MONTH_SERIAL = NumberingScheme(
    po=RefForm(template="PO/{fy}/{mm}-{n3}"),
    service_po=RefForm(
        template="SERVICEPUR/{fy}/{mm}-{n2-3}", ignore_case=True, left_boundary=False
    ),
    grn=RefForm(template="GRN/{site}/{fy}/{mm}-{n3}", ignore_case=True, left_boundary=False),
    short="{mm}-{n3}",
    bare_forms=True,
    po_prefix_misreads=("PO", "P0", "Po", "0"),
)

__all__ = ["SCHEME_FY_MONTH_SERIAL"]
