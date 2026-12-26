"""Back-compat shim. The DOCX export pipeline was generalized into
redactor.office.service (task 8); these names are re-exported so any external
importer keeps working. New code should import from redactor.office.service.
"""

from __future__ import annotations

from redactor.office.service import (  # noqa: F401
    build_office_preview,
    export_office,
    office_canonical_text,
    proof_boxes,
)


def build_docx_preview(store, doc_id, mode):
    return build_office_preview(store, doc_id, mode, "docx")


def export_docx(store, doc_id, state, mode):
    return export_office(store, doc_id, state, mode)
