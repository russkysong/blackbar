"""API request/response models.

COORDINATE CONTRACT (pinned): every rectangle crossing this API is in PDF
points with the origin at the TOP-LEFT of the page and y growing DOWNWARD —
the PyMuPDF convention. The frontend converts to/from canvas pixels with
PDF.js viewport transforms (see frontend/src/api/client.ts).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from redactor.models import DocumentMeta, Proposal, ProposalStatus, RedactionBox
from redactor.session.store import DetectionState


class DocumentResponse(BaseModel):
    meta: DocumentMeta
    detection: DetectionState
    proposal_count: int
    exported: bool


class LeakItem(BaseModel):
    """One piece of text the x-ray scan found hidden under an opaque fill."""

    page: int  # 0-based
    text: str
    bbox: tuple[float, float, float, float]


class LeakResponse(BaseModel):
    doc_id: str
    source_had_covered_text: bool
    leaks: list[LeakItem]


class DetectRequest(BaseModel):
    # Counsel-facing level (preferred). Default standard = high precision.
    level: str | None = None  # "standard" | "thorough"
    # Deprecated: deep=True → thorough, deep=False → standard.
    deep: bool | None = None


class JobStatus(BaseModel):
    doc_id: str
    status: str  # idle | running | done | error
    # Deprecated: detection is indeterminate (no real chunk progress). Always 0.
    # Kept for API compatibility with older frontends.
    done_chunks: int = 0
    total_chunks: int = 0
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    proposal_count: int = 0


class ProposalPatch(BaseModel):
    status: ProposalStatus | None = None
    boxes: list[RedactionBox] | None = None  # replace boxes (manual adjustment)
    # Replace-mode override for this entity; empty string clears back to the
    # vault default. None = leave unchanged.
    replacement: str | None = None


class ProposalBulkPatch(BaseModel):
    """Set the same status on many proposals in one request."""

    ids: list[str]
    status: ProposalStatus


class BoxCreate(BaseModel):
    page: int
    x0: float
    y0: float
    x1: float
    y1: float


class ImageRegion(BaseModel):
    """One picture a whole-image redaction can target.

    PDF: `page` plus the picture's rectangle (PDF points). Office: `part` (the
    media part) plus its pixel size; it has no reliable review-PDF position."""

    index: int
    page: int | None = None
    x0: float | None = None
    y0: float | None = None
    x1: float | None = None
    y1: float | None = None
    part: str | None = None
    width: int | None = None
    height: int | None = None


class ImageRegionsResponse(BaseModel):
    images: list[ImageRegion]


class RegionCreate(BaseModel):
    """Whole-region redaction: scope "page" needs `page` (PDF only); scope
    "image" needs `image`, an index from GET /documents/{id}/images."""

    scope: str
    page: int | None = None
    image: int | None = None


class ProposalList(BaseModel):
    proposals: list[Proposal]


class ExportRequest(BaseModel):
    acknowledge_scanned: bool = False
    require_all_reviewed: bool = False
    # "box" (black boxes) | "label" (alias labels on boxes) | "replace"
    # (pseudonyms as real extractable text + legend.json)
    mode: str = "box"
    alias_labels: bool = False  # deprecated alias for mode="label"
    # Rebuild every page as 300 dpi pixels with no text layer (nothing
    # selectable, searchable or copyable). The receipt records the style and
    # per-page pixel hashes.
    flatten: bool = False
    # Named policy file (policies_dir/<name>.json): per-category strategies
    # black/label/pseudonym/mask/hash plus a hash salt. Overrides the per-
    # category rendering on top of mode.
    policy: str | None = None

    def effective_mode(self) -> str:
        return "label" if self.alias_labels and self.mode == "box" else self.mode


class PreviewRequest(BaseModel):
    mode: str = "box"
    alias_labels: bool = False  # deprecated alias for mode="label"
    policy: str | None = None  # named policy file, same as ExportRequest

    def effective_mode(self) -> str:
        return "label" if self.alias_labels and self.mode == "box" else self.mode


class StyleLabelsResponse(BaseModel):
    """Live main-viewer labels for alias / pseudonym modes (before export).

    Keys are proposal ids; values are the text drawn on accepted boxes in the
    review overlay. Empty when mode is box or nothing is accepted yet.
    """

    mode: str
    labels: dict[str, str] = Field(default_factory=dict)


class SearchMatch(BaseModel):
    start: int
    end: int
    page: int
    snippet: str


class SearchResponse(BaseModel):
    query: str
    matches: list[SearchMatch]


class RedactTextRequest(BaseModel):
    text: str
    replacement: str | None = None  # replace-all: carried by every created proposal


class RedactTextResponse(BaseModel):
    # Proposals created or changed (an open/rejected suggestion now accepted).
    proposals: list[Proposal]
    # Occurrences of the text in the document, including ones already redacted.
    matched: int


class Watchlist(BaseModel):
    terms: list[str]


class ExportResponse(BaseModel):
    extraction_safe: bool
    redacted_url: str
    manifest_url: str
    receipt_url: str
    legend_url: str | None = None  # replace mode only; contains originals
    censored_url: str | None = None  # docx only: the censored, hardened .docx


class Address(BaseModel):
    """Where this Blackbar answers, for the status card."""

    host: str
    this_computer_only: bool = True
    usual_port_taken: bool = False


class ConfigResponse(BaseModel):
    tools: dict[str, bool] = Field(default_factory=dict)
    address: Address | None = None
