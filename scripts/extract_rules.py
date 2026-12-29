"""Dump the rule table and frozenset constants from redactor.detection.patterns
as Rust-ish literals so the port is mechanical (no hand transcription).

Usage: .venv/bin/python scripts/extract_rules.py > /tmp/rules_dump.rs
"""
import re
import sys

sys.path.insert(0, "src")

from redactor.detection import patterns as P
from redactor.detection import checksums

# Map each validator function used by the rules to a Rust name.
VALIDATOR_NAMES = {
    checksums.ssn_ok: "ssn_ok",
    checksums.itin_ok: "itin_ok",
    checksums.luhn_ok: "luhn_ok",
    checksums.iban_ok: "iban_ok",
    checksums.aba_ok: "aba_ok",
    checksums.phone_digit_count_ok: "phone_digit_count_ok",
    checksums.korean_resident_or_foreigner_plausible: "kr_resident_or_foreigner_plausible",
    checksums.korean_rrn_birth_ok: "kr_rrn_birth_ok",
    checksums.korean_driver_license_ok: "kr_driver_license_ok",
    checksums.korean_business_reg_ok: "kr_business_reg_ok",
    checksums.ipv4_ok: "ipv4_ok",
    checksums.ipv6_plausible: "ipv6_plausible",
    checksums.btc_ok: "btc_ok",
    checksums.intl_phone_ok: "intl_phone_ok",
    P._year_range_ok: "year_range_ok",
    P._labeled_person_ok: "labeled_person_ok",
    P._korean_given_name_ok: "korean_given_name_ok",
    P._account_digits_ok: "account_digits_ok",
}

# Inline lambdas keyed by rule id -> short Rust expression label.
LAMBDA_NAMES = {
    "temporal.dotted-dmy": "dotted_dmy_ok",
    "entities.org-weak-suffix": "org_weak_suffix_ok",
    "entities.korean-comma-name": "ko_comma_name_ok",
    "entities.labeled-comma-name": "ko_labeled_comma_ok",
    "entities.korean-labeled-inline-name": "ko_labeled_inline_ok",
    "entities.korean-cell-name": "ko_cell_ok",
}


def rust_str(s: str) -> str:
    """Quote a Python string as a Rust string literal."""
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ord(ch) > 126:
            out.append(ch)  # keep unicode as-is (utf-8 source)
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def main():
    rules = list(P._RULES)
    print(f"// {len(rules)} rules")
    for r in rules:
        pat = r.pattern.pattern
        src = P.__dict__  # noqa
        # flags
        flags = r.pattern.flags
        ignorecase = bool(flags & re.IGNORECASE)
        multiline = bool(flags & re.MULTILINE)
        # group indices actually captured (excluding lookbehind quirks: python counts
        # group(1) as the rule's group). Rules use group=1 default; a few may differ.
        vname = None
        if r.validator is not None:
            vname = VALIDATOR_NAMES.get(r.validator) or LAMBDA_NAMES.get(r.id, f"UNKNOWN({r.id})")
        cat = r.category.name.lower()
        print(
            f"rule({rust_str(r.id)},\n"
            f"     {rust_str(pat)},\n"
            f"     Category::{cat.title().replace('_', '')},\n"
            f"     group={{{r.group}}},\n"
            f"     ic={{{str(ignorecase).lower()}}}, ml={{{str(multiline).lower()}}},\n"
            f"     conf={{{r.confidence}}},\n"
            f"     validator={{{rust_str(vname) if vname else ''}}});"
        )

    print("\n// ==== frozensets ====")
    sets = {
        "_GIVEN_NAMES": P._GIVEN_NAMES,
        "_NAME_STOPWORDS": P._NAME_STOPWORDS,
        "_ORG_SUFFIX_WORDS": P._ORG_SUFFIX_WORDS,
        "_ORG_DET_ALIAS": P._ORG_DET_ALIAS,
        "_ORG_WEAK_SUFFIX_WORDS": P._ORG_WEAK_SUFFIX_WORDS,
        "_ORG_CLASS_STEMS": P._ORG_CLASS_STEMS,
        "_INSTITUTION_STEM_TAILS": P._INSTITUTION_STEM_TAILS,
        "_US_STATE_NAMES": P._US_STATE_NAMES,
        "_NAME_CUES": set(P._NAME_CUES),
        "_TRAILING_LABELS": P._TRAILING_LABELS,
        "_CONTEXT_GIVEN_NAMES": P._CONTEXT_GIVEN_NAMES,
        "_ROLE_LEAD_WORDS": P._ROLE_LEAD_WORDS,
        "_KO_PLACE_WORDS": P._KO_PLACE_WORDS,
        "_EN_HYPHEN_PREFIXES": P._EN_HYPHEN_PREFIXES,
        "_KO_CORPORATE_FORMS": P._KO_CORPORATE_FORMS,
    }
    for name, s in sets.items():
        items = sorted(s, key=lambda x: (x.lower(), x))
        print(f"pub static {name.upper()}: &[&str] = &[")
        for it in items:
            print(f"    {rust_str(it)},")
        print("];")

    print("\n// ==== module regexes ====")
    for name in dir(P):
        obj = getattr(P, name)
        if isinstance(obj, re.Pattern) and name.startswith("_") and name.isupper() is False:
            pass
    for name, obj in [
        ("_KO_SYLLABLE", P._KO_SYLLABLE),
        ("_KO_TWO_SYLLABLES", P._KO_TWO_SYLLABLES),
        ("_NAME_CANDIDATE_RE", P._NAME_CANDIDATE_RE),
        ("_NEXT_FIELD_RE", P._NEXT_FIELD_RE),
        ("_ORG_ROLE_LINE_RE", P._ORG_ROLE_LINE_RE),
        ("_ORG_BLANK_LINE_RE", P._ORG_BLANK_LINE_RE),
        ("_ORG_PARTY_ROLE_RE", P._ORG_PARTY_ROLE_RE),
        ("_PARTY_FIELD_ORG_RE", P._PARTY_FIELD_ORG_RE),
        ("_UNIT_RECIPIENT_RE", P._UNIT_RECIPIENT_RE),
        ("_PLACE_WORD_RE", P._PLACE_WORD_RE),
        ("_COLUMN_GAP_RE", P._COLUMN_GAP_RE),
    ]:
        print(f"// {name}: {rust_str(obj.pattern)} ic={bool(obj.flags & re.IGNORECASE)} ml={bool(obj.flags & re.MULTILINE)}")

    # checksums data used by validators
    print("\n// ==== checksums helpers needed ====")
    for fname in ("_KR_DRIVER_REGION_CODES", "_KR_FOREIGNER_CODES", "_KR_REGION_CODES"):
        v = getattr(checksums, fname, None)
        if v is not None:
            items = sorted(v, key=str)
            print(f"pub static {fname.upper()}: &[&str] = &[")
            for it in items:
                print(f"    {rust_str(str(it))},")
            print("];")


if __name__ == "__main__":
    main()