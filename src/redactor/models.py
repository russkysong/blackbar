"""Domain models shared across detection, PDF engine, session, and API layers.

Coordinate contract (pinned, also documented in api/schemas.py):
all rectangles are PDF points with top-left origin and y growing downward —
the PyMuPDF convention. The frontend converts to/from viewport pixels via
PDF.js viewport transforms.
"""

from __future__ import annotations

import enum
from datetime import datetime, timezone

from pydantic import BaseModel, Field


class Category(str, enum.Enum):
    PERSON = "person"
    ORG = "org"
    ADDRESS = "address"
    PHONE = "phone"
    EMAIL = "email"
    AMOUNT = "amount"
    DATE = "date"  # personal date (DOB, signature date) — auto-redact
    DATE_OPERATIVE = "date_operative"  # effective/term/maturity/expiration —
    #   detected but routed to human review, not auto-redacted. Backward-
    #   compatible: old manifests/vault keys with "date" still mean personal.
    ID = "id"  # matter numbers, account/contract identifiers
    SSN = "ssn"  # US SSN and ITIN
    CREDIT_CARD = "credit_card"
    BANK = "bank"  # IBAN, ABA routing numbers
    GOV_ID = "gov_id"  # passport, driver's license (labeled)
    IP = "ip"
    URL = "url"
    CRYPTO = "crypto"  # BTC/ETH wallet addresses
    JURISDICTION = "jurisdiction"  # governing-law/venue place — detected but
    #   routed to human review, not auto-redacted (informational, not an ID).
    OTHER = "other"


class Source(str, enum.Enum):
    REGEX = "regex"
    STRUCTURE = "structure"  # contract-structure extraction (preamble, aliases)
    NER = "ner"
    OCR = "ocr"  # span text came (partly) from OCR'd image content
    PROPAGATION = "propagation"
    WATCHLIST = "watchlist"
    SEARCH = "search"  # user search-and-redact
    MANUAL = "manual"


class Sensitivity(str, enum.Enum):
    """How confidently a span should be redacted, orthogonal to its category.

    Drives the review UI: `high` spans (checksummed IDs, email, phone) are safe
    to auto-accept; `medium` are normal review; `low` are weak (propagation /
    single-source heuristic names) — show but don't auto-accept; `review` are
    detected-but-not-auto-redacted (reserved for `date_operative` in Stage 4).
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    REVIEW = "review"


class TextSpan(BaseModel):
    """A detected span as character offsets into the canonical document string."""

    start: int
    end: int
    text: str
    category: Category
    confidence: float = 1.0
    sources: list[Source]
    sensitivity: Sensitivity = Sensitivity.MEDIUM
    # Which registered rule produced this span (regex layer only; None for
    # NER/structure/OCR spans). Written by PatternDetector and consumed by the
    # pattern-coverage benchmark; optional so sessions written before it keep
    # loading.
    rule_id: str | None = None
    # Optional English entity enrichment used by labels/pseudonyms. Optional
    # fields preserve compatibility with sessions written before enrichment.
    subtype: str | None = None
    entity_key: str | None = None


class RedactionBox(BaseModel):
    """One rectangle on one page, in PDF points (top-left origin, y-down)."""

    page: int  # 0-based
    x0: float
    y0: float
    x1: float
    y1: float


class ProposalStatus(str, enum.Enum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class Proposal(BaseModel):
    """A reviewable redaction candidate: a span plus its located boxes.

    Manual boxes drawn in the UI have span=None and a single box.
    `replacement` is a user override for replace-mode export; when None the
    machine-wide pseudonym vault supplies the fake.
    """

    id: str
    span: TextSpan | None = None
    boxes: list[RedactionBox]
    status: ProposalStatus = ProposalStatus.PROPOSED
    replacement: str | None = None
    # Whole-region redaction: "image" wipes one whole picture, "page" wipes a
    # whole PDF page. None = ordinary span or hand-drawn box.
    scope: str | None = None
    # Office files only: the media part (e.g. "word/media/image1.png") a
    # whole-image redaction targets. Office images have no review-PDF box.
    part: str | None = None


# Label drawn on a whole-region redaction in Label and Replace styles.
REGION_LABELS = {"image": "Image redacted", "page": "Page redacted"}


class ScannedPage(BaseModel):
    page: int
    extractable_chars: int
    # True once OCR has indexed this page (its content is then detectable and
    # redactable; the export block no longer applies to it).
    ocr_used: bool = False
    # Why OCR did not index this page. None = not attempted or unknown (legacy
    # sessions). Values: unavailable | low_quality | timeout | error | empty.
    ocr_skip_reason: str | None = None
    # Places on a page OCR did read where the text is doubtful or was not read.
    unsure_boxes: list[RedactionBox] = Field(default_factory=list)


class DocumentMeta(BaseModel):
    id: str
    filename: str
    page_count: int
    page_sizes: list[tuple[float, float]]  # (width, height) in PDF points
    sha256: str
    scanned_pages: list[ScannedPage] = Field(default_factory=list)
    # "pdf" | "docx". For docx, page data describes the LibreOffice source
    # proof (the review surface); sha256 is of the uploaded .docx itself.
    kind: str = "pdf"
    # True when the uploaded source had text hidden under opaque fills (the
    # x-ray leak scan: blackbar/pdf/bad_redactions.py). Reports only — it is
    # not a refusal. Office sources carry no drawing-layer coverage, so they
    # stay False.
    source_had_covered_text: bool = False


class Manifest(BaseModel):
    """Export manifest: the auditable record of what was redacted and how."""

    contains_sensitive_data: bool = True
    # Bump when fields change meaning; v2 adds profile/verification/review flags.
    schema_version: int = 2
    tool_version: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    input_filename: str
    input_sha256: str
    output_sha256: str
    page_count: int
    proposals: list[Proposal]
    accepted_count: int
    rejected_count: int
    extraction_safe: bool
    alias_map: dict[str, str] = Field(default_factory=dict)  # surface text -> label on box
    # "box" | "label" | "replace". The replacement->original mapping is NOT
    # recorded here — it deanonymizes the export; see export/legend.json.
    replacement_mode: str = "box"
    # Named policy driving the export, when one was given: name, per-category
    # strategies and the default (strategies dict is receipt-safe — no PII).
    policy: dict = Field(default_factory=dict)
    # proposal id -> original for masked proposals: the page keeps only the
    # tail display, the full original lives here (sensitive, like alias_map).
    masked_originals: dict[str, str] = Field(default_factory=dict)
    # Image-only export style: pages rebuilt as pixels with no text layer.
    flatten: bool = False
    # Per-page SHA-256 of the flattened page's pixel bytes (flatten only).
    flatten_page_hashes: list[str] = Field(default_factory=list)
    pseudonyms_used: int = 0
    # Dual output record (docx): e.g. ["censored.docx", "redacted.pdf"]
    outputs: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    # Detection profile at export time (mode, models, optional detectors) —
    # no span text or PII.
    detection_profile: dict = Field(default_factory=dict)
    # True when the SOURCE had text hidden under opaque fills (x-ray leak
    # scan). A boolean fact about the upload, so it is receipt-safe.
    source_had_covered_text: bool = False
    # Which independent extractors / OCR re-checks ran for the safety gate.
    verification: dict = Field(default_factory=dict)
    # True when no proposal remained in "proposed" at export.
    review_complete: bool = False
    # True when the session accepted every proposal without human review (CLI).
    unattended_accept_all: bool = False
    # SHA-256 of the pseudonym vault file (mapping not included).
    vault_fingerprint: str | None = None
