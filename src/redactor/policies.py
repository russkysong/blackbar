"""Named redaction policies: one strategy per category, as a small JSON file.

A policy selects how each detection category is rendered on export:

- ``black``      — a black box (the default everywhere);
- ``label``      — a black box with the stable alias label drawn on it;
- ``pseudonym``  — a stable realistic fake value, drawn as real text (the
                   Replace-style stand-in supplied by the pseudonym vault);
- ``mask``       — a black box with the value's tail kept visible
                   ("••••-62856"); the original is recorded in the manifest
                   only, never on the page;
- ``hash``       — a salted SHA-256 prefix drawn as real text, so the same
                   original links across documents without exposing it.

The policy file is a JSON object::

    {
      "strategies": {"account": "mask", "phone": "mask", "org": "pseudonym"},
      "salt": "***",
      "default": "black"
    }

``strategies`` keys are ``Category`` values (``person``, ``org``, ``phone``,
``bank``, ...); ``default`` (usually ``"black"``) applies to every category
the file does not name. ``salt`` seeds the hash strategy; without one the
policy module mints and prints a random salt, so hashes stay stable within
one policy file. Policies are deterministic: no LLM in the loop.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from redactor.models import Category

STRATEGIES = ("black", "label", "pseudonym", "mask", "hash")

_HASH_LEN = 12
_MASK_KEEP = 4  # keep the last 4 characters of an account/phone-style value


class Policy(BaseModel):
    """A per-matter named policy: strategy per category, hash salt, default."""

    strategies: dict[str, str] = Field(default_factory=dict)
    salt: str = ""
    default: str = "black"

    @field_validator("strategies", "default")
    @classmethod
    def _known_strategies(cls, value):
        if isinstance(value, dict):
            for key, strategy in value.items():
                if strategy not in STRATEGIES:
                    raise ValueError(
                        f"unknown strategy {strategy!r} for {key!r} "
                        f"(expected one of {', '.join(STRATEGIES)})"
                    )
        elif value not in STRATEGIES:
            raise ValueError(f"unknown strategy {value!r} (default)")
        return value

    def strategy_for(self, category: Category | str) -> str:
        """The strategy for one category; ``default`` when unnamed."""
        key = category.value if isinstance(category, Category) else str(category)
        return self.strategies.get(key, self.default)


def load_policy(path: Path | str) -> Policy:
    """Read a policy JSON file. A missing ``salt`` is minted by ``ensure_salt``
    (and should be written back so later exports hash identically); an empty
    salt would make hashes trivial to guess."""
    return Policy.model_validate(json.loads(Path(path).read_text()))


def ensure_salt(policy: Policy) -> Policy:
    """Return the policy with a salt: keep a named one, else mint a random one."""
    if policy.salt:
        return policy
    return policy.model_copy(update={"salt": _random_salt()})


def _random_salt() -> str:
    import secrets

    return secrets.token_hex(16)


# --- strategy renderings ------------------------------------------------------


def hash_value(surface: str, salt: str) -> str:
    """Stable salted SHA-256 prefix — cross-document linkage without exposure.

    The same (salt, surface) always yields the same token, so one original can
    be followed across documents; a different salt rewrites the whole family.
    """
    digest = hashlib.sha256(f"{salt}|{surface}".encode()).hexdigest()
    return f"#{digest[:_HASH_LEN]}"


def mask_label(surface: str, *, keep: int = _MASK_KEEP) -> str:
    """Display label for the mask strategy: bullets plus the value's tail.

    The tail keeps the last ``keep`` characters of the value ALONG WITH the
    separators that sit before them, so a hyphenated account stays readable:
    "987-65-4301" -> "•••••-4301". A value too short to keep anything shows
    bullets only, so the mask never re-exposes itself: "1234" -> "••••".
    """
    normalized = " ".join(surface.split())
    if len(normalized) <= keep:
        return "•" * len(normalized)
    cut = len(normalized) - keep
    # Extend the cut left over any run of separator characters so the tail
    # starts on a value boundary, never mid-token ("987-65-43|01" is wrong).
    while cut > 0 and not normalized[cut - 1].isalnum():
        cut -= 1
    return "•" * cut + normalized[cut:]


def masked_originals(state_proposals, policy: Policy) -> dict[str, str]:
    """proposal id -> original text for the proposals the mask strategy draws.

    Used by the manifest record: the mask display keeps only the tail, but
    the full original lives only in the (sensitive) manifest.
    """
    out: dict[str, str] = {}
    for p in state_proposals:
        span = getattr(p, "span", None)
        if span is None:
            continue
        if policy.strategy_for(_category_of(p)) == "mask":
            out[p.id] = " ".join(span.text.split())
    return out


# --- policy application -------------------------------------------------------


def _category_of(proposal) -> Category:
    span = getattr(proposal, "span", None)
    return span.category if span is not None else Category.OTHER


def policy_replacements(state_proposals, policy: Policy) -> dict[str, str]:
    """proposal id -> display text for mask and hash strategies.

    Only mask and hash produce text; pseudonym is supplied by the vault
    (``build_replacement_map``), label by the alias map, black by nothing.
    """
    out: dict[str, str] = {}
    for p in state_proposals:
        span = getattr(p, "span", None)
        if span is None:
            continue
        strategy = policy.strategy_for(_category_of(p))
        surface = " ".join(span.text.split())
        if strategy == "mask":
            out[p.id] = mask_label(surface)
        elif strategy == "hash":
            out[p.id] = hash_value(surface, policy.salt)
    return out