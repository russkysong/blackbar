"""Sensitivity tier: derive a span's review priority from its category + sources.

Orthogonal to `Category` (what kind of thing it is), `Sensitivity` says how
confidently it should be redacted (how the review UI should treat it). One
helper, applied once per span after merge/propagate, so detection layers stay
agnostic of the tier.

Policy (Stage 2 of the detection-model plan):
- `high` (auto-accept): checksummed identifiers + EMAIL/PHONE — validators or
  shape make these near-certain, so the reviewer can bulk-accept them.
- `medium`: normal review — ID/AMOUNT/ADDRESS/URL/DATE, and PERSON/ORG backed by
  >=2 sources or a trusted (structure/watchlist/search) source.
- `low`: weak — propagation-only spans and single-source NER/heuristic
  PERSON/ORG. Show, but do not auto-accept.
- `review`: detected but not auto-redacted — reserved for `date_operative`
  (Stage 4).
"""

from __future__ import annotations

from redactor.models import Category, Sensitivity, Source, TextSpan

# Near-certain categories: safe to auto-accept in bulk.
_HIGH_CATEGORIES = frozenset(
    {
        Category.SSN,
        Category.CREDIT_CARD,
        Category.BANK,
        Category.CRYPTO,
        Category.IP,
        Category.GOV_ID,
        Category.EMAIL,
        Category.PHONE,
    }
)
_TRUSTED_SOURCES = frozenset({Source.STRUCTURE, Source.WATCHLIST, Source.SEARCH})

# Detected but not auto-redacted: routed to human review. Operative dates
# (effective/term/expiration) and jurisdiction (governing-law/venue places)
# are surfaced for awareness, not bulk-redacted.
_REVIEW_CATEGORIES = frozenset({Category.DATE_OPERATIVE, Category.JURISDICTION})


def sensitivity_for(span: TextSpan) -> Sensitivity:
    sources = set(span.sources)
    if span.sensitivity is Sensitivity.REVIEW:
        # A layer explicitly routed to review — keep it.
        return Sensitivity.REVIEW
    if span.category in _REVIEW_CATEGORIES:
        return Sensitivity.REVIEW
    # OCR can turn ordinary prose into identifier-shaped digit noise. Do not
    # allow a weak OCR hit into the bulk auto-accept tier solely by category.
    if Source.OCR in sources and span.confidence < 0.80:
        return Sensitivity.LOW
    if span.category in _HIGH_CATEGORIES:
        return Sensitivity.HIGH
    if sources == {Source.PROPAGATION}:
        return Sensitivity.LOW
    if span.category in (Category.PERSON, Category.ORG):
        if sources & _TRUSTED_SOURCES or len(sources) >= 2:
            return Sensitivity.MEDIUM
        return Sensitivity.LOW
    return Sensitivity.MEDIUM


def _surface_key(text: str) -> str:
    return " ".join(text.split()).casefold()


def assign_sensitivity(spans: list[TextSpan]) -> list[TextSpan]:
    """Return spans with `sensitivity` set (model_copy where it changes)."""
    out: list[TextSpan] = []
    for s in spans:
        tier = sensitivity_for(s)
        if tier is not s.sensitivity:
            s = s.model_copy(update={"sensitivity": tier})
        out.append(s)
    # A signature line in another case ("U-MIND CLUB, INC.") is the same party
    # as the medium preamble hit. The OCR tag is applied later and does not
    # recompute this tier, so the lift has to happen here.
    best: dict[str, Sensitivity] = {}
    rank = {Sensitivity.MEDIUM: 1, Sensitivity.HIGH: 2}
    for span in out:
        if span.category not in (Category.PERSON, Category.ORG):
            continue
        weight = rank.get(span.sensitivity)
        if weight is None:
            continue
        key = _surface_key(span.text)
        if weight > rank.get(best.get(key, Sensitivity.LOW), 0):
            best[key] = span.sensitivity
    lifted: list[TextSpan] = []
    for span in out:
        target = best.get(_surface_key(span.text))
        if (
            span.category in (Category.PERSON, Category.ORG)
            and span.sensitivity is Sensitivity.LOW
            and target is not None
        ):
            span = span.model_copy(update={"sensitivity": target})
        lifted.append(span)
    return lifted


# Identifiers: alone enough to identify a person. Quasi: combine for re-id risk.
# Adapted from Marker-Inc-Korea/ko-pii combined_risk (MIT) onto our categories.
_IDENTIFIER_CATEGORIES = frozenset(
    {
        Category.SSN,
        Category.CREDIT_CARD,
        Category.BANK,
        Category.CRYPTO,
    }
)
_QUASI_CATEGORIES = frozenset(
    {
        Category.PERSON,
        Category.PHONE,
        Category.EMAIL,
        Category.ADDRESS,
    }
)
_BUMP_TARGETS = frozenset({Category.PERSON, Category.ORG, Category.ADDRESS})


def apply_combined_risk(spans: list[TextSpan]) -> list[TextSpan]:
    """Bump weak PERSON/ORG/ADDRESS to medium when co-occurring identifiers or
    multiple quasi-identifiers make re-identification likely.

    Name alone stays low; name+phone or name+RRN becomes normal review.
    """
    has_identifier = False
    quasi_kinds: set[Category | str] = set()
    for s in spans:
        if s.category in _IDENTIFIER_CATEGORIES:
            has_identifier = True
        elif s.category is Category.GOV_ID:
            if s.subtype == "business_reg":
                quasi_kinds.add("business_reg")
            else:
                has_identifier = True
        elif s.category in _QUASI_CATEGORIES:
            quasi_kinds.add(s.category)

    if not (has_identifier or len(quasi_kinds) >= 2):
        return spans

    out: list[TextSpan] = []
    for s in spans:
        if (
            s.category in _BUMP_TARGETS
            and s.sensitivity is Sensitivity.LOW
        ):
            s = s.model_copy(update={"sensitivity": Sensitivity.MEDIUM})
        out.append(s)
    return out
