"""Named redaction policies: per-category strategies applied to one export.

The policy module answers one question — given a small JSON file, how does
each detection category render on export? These tests pin the mechanics:
the file model and its validation, salt minting/stability, the two text
strategies (mask tail, salted hash), and that a policy actually reaches
the rendered PDF and the manifest without disturbing the defaults.
"""

from __future__ import annotations

import json

import fitz
import pytest

from redactor import service
from redactor.models import (
    Category,
    DocumentMeta,
    Proposal,
    ProposalStatus,
    RedactionBox,
    Source,
    TextSpan,
)
from redactor.policies import (
    Policy,
    ensure_salt,
    hash_value,
    load_policy,
    mask_label,
    masked_originals,
    policy_replacements,
)
from redactor.session.store import DocumentState, SessionStore


def proposal(pid, text, category, start=0):
    return Proposal(
        id=pid,
        span=TextSpan(
            start=start,
            end=start + len(text),
            text=text,
            category=category,
            sources=[Source.MANUAL],
        ),
        boxes=[RedactionBox(page=0, x0=50, y0=60, x1=250, y1=80)],
        status=ProposalStatus.ACCEPTED,
    )


def state_with(*proposals):
    return DocumentState(
        meta=DocumentMeta(
            id="test",
            filename="source.pdf",
            page_count=1,
            page_sizes=[(612, 792)],
            sha256="0" * 64,
        ),
        proposals=list(proposals),
    )


def pdf_case(tmp_path, *proposals):
    """A one-page PDF source, a session store with the proposals loaded."""
    source = tmp_path / "source.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 72), "Contract for account 987-65-4301 with Northwind.")
        doc.save(source)
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(source.name, source.read_bytes())
    state = store.load(doc_id)
    state.proposals = list(proposals)
    store.save(doc_id, state)
    return store, doc_id


# --- the policy file ---------------------------------------------------------


def test_policy_file_roundtrips_through_load_policy(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(
        '{"strategies": {"bank": "mask", "org": "pseudonym"}, "default": "black"}'
    )
    policy = load_policy(path)
    assert policy.strategy_for(Category.BANK) == "mask"
    assert policy.strategy_for("org") == "pseudonym"
    # An unnamed category falls back to the default.
    assert policy.strategy_for(Category.PERSON) == "black"


def test_unknown_strategy_name_is_rejected_with_the_full_list():
    with pytest.raises(Exception) as excinfo:
        Policy(strategies={"person": "bogus"})
    assert "bogus" in str(excinfo.value)
    for name in ("black", "label", "pseudonym", "mask", "hash"):
        assert name in str(excinfo.value)


def test_ensure_salt_mints_once_and_keeps_a_named_salt():
    policy = Policy(strategies={"account": "mask"})
    minted = ensure_salt(policy)
    assert minted.salt and policy.salt == ""
    # A named salt is preserved verbatim; re-salting is idempotent.
    assert ensure_salt(minted).salt == minted.salt


# --- the two text strategies -------------------------------------------------


def test_mask_label_keeps_only_the_tail_of_a_long_value():
    assert mask_label("987-65-4301") == "••••••-4301"
    # A short value keeps nothing, so the mask never re-exposes itself.
    assert mask_label("1234") == "••••"


def test_hash_value_is_stable_per_salt_and_family_per_salt():
    first = hash_value("Northwind", "salt-a")
    assert first == hash_value("Northwind", "salt-a")
    assert first != hash_value("Northwind", "salt-b")
    assert first.startswith("#")


def test_policy_replacements_and_masked_originals_cover_only_mask_and_hash():
    proposals = [
        proposal("p1", "987-65-4301", Category.BANK),
        proposal("p2", "Northwind", Category.ORG),
    ]
    policy = Policy(strategies={"bank": "mask", "org": "hash"}, salt="salt-a")
    replacements = policy_replacements(proposals, policy)
    assert replacements == {"p1": "••••••-4301", "p2": hash_value("Northwind", "salt-a")}
    # Only the mask strategy records its original in the manifest.
    assert masked_originals(proposals, policy) == {"p1": "987-65-4301"}
    # No mask/hash strategy selected: nothing drawn, nothing recorded.
    plain = Policy()
    assert policy_replacements(proposals, plain) == {}
    assert masked_originals(proposals, plain) == {}


# --- the policy reaches the rendered export ----------------------------------


def test_policy_text_is_drawn_into_the_exported_pdf(tmp_path):
    proposals = [proposal("p1", "987-65-4301", Category.BANK)]
    store, doc_id = pdf_case(tmp_path, *proposals)
    policy = Policy(strategies={"bank": "mask"}, salt="salt-a")
    out, manifest_path, result = service.export_document(
        store, doc_id, mode="box", policy=policy
    )
    assert result.safe
    with fitz.open(out) as doc:
        text = "".join(page.get_text() for page in doc)
        # The tail display is real text on the page ...
        assert "••••••-4301" in text
        # ... but the full original number never does: manifest only.
        assert "987-65" not in text
    # The manifest records the policy (receipt-safe) and the mask originals.
    manifest = json.loads(manifest_path.read_text())
    assert manifest["policy"]["strategies"] == {"bank": "mask"}
    assert manifest["masked_originals"] == {"p1": "987-65-4301"}


def test_export_without_a_policy_leaves_the_manifest_and_page_unchanged(tmp_path):
    proposals = [proposal("p1", "987-65-4301", Category.BANK)]
    store, doc_id = pdf_case(tmp_path, *proposals)
    out, manifest_path, result = service.export_document(store, doc_id, mode="box")
    assert result.safe
    manifest = json.loads(manifest_path.read_text())
    assert manifest["policy"] == {}
    assert manifest["masked_originals"] == {}
    with fitz.open(out) as doc:
        assert "••••••-4301" not in "".join(page.get_text() for page in doc)


def test_user_override_beats_the_policy_text(tmp_path):
    proposals = [proposal("p1", "987-65-4301", Category.BANK)]
    proposals[0].replacement = "MY OVERRIDE"
    store, doc_id = pdf_case(tmp_path, *proposals)
    policy = Policy(strategies={"bank": "mask"}, salt="salt-a")
    out, _, result = service.export_document(store, doc_id, mode="replace", policy=policy)
    assert result.safe
    with fitz.open(out) as doc:
        text = "".join(page.get_text() for page in doc)
        # The manual replacement wins over the policy's mask display.
        assert "MY OVERRIDE" in text
        assert "••••••-4301" not in text