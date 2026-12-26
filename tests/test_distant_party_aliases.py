"""Aliases defined at the end of a long party description.

Cross-border MOUs name a party, describe its incorporation and office, and
only then give the short name: 'Kia Motors Corporation, a corporation ...
having its principal office at ..., Seoul, Korea ("KMC")'. The alias names
the party at the start of that clause, not the place right before the quote.
"""

from redactor.detection.engine import HybridDetector
from redactor.detection.patterns import PatternDetector
from redactor.detection.structure import StructureDetector
from redactor.models import Category

PREAMBLE = (
    "This Memorandum of Understanding (the “MOU”) is made in Moscow by and between:\n"
    "Kia Motors Corporation, a corporation duly organized and existing under the laws of the "
    "Republic of Korea (“Korea”), having its principal office at 231 Yangjae-dong, "
    "Seocho-gu, Seoul, Korea (“KMC”)\n"
    "and\n"
    "SoKia Ltd., a legal entity duly organized and existing under the laws of Russia, having its "
    "principal office at 26B, Akademika Vargi st., Moscow, 117133, Russia (“SoKia”) "
    "together with SOK Group, a legal entity duly organized and existing under the laws of Russia, "
    "having its principal office at Street Michurina 98 Samara, 443068, Russia (“SOK”),\n"
    "hereinafter referred to individually as a “Party”.\n"
)
BODY = (
    "1.1. KMC has decided to establish its own subsidiary, while SOK shall support KMC.\n"
    "1.2. KMC intends to acquire SoKia’s business, and SOK intends to sell it to KMC.\n"
)


def _detect(text):
    return HybridDetector([PatternDetector(), StructureDetector()]).detect(text)


def test_aliases_after_a_long_description_name_their_party_and_propagate():
    spans = _detect(PREAMBLE + BODY)
    orgs = [s.text for s in spans if s.category is Category.ORG]
    assert orgs.count("KMC") == 1 + 4
    assert orgs.count("SoKia") == 1 + 1
    # "SOK Group" in the preamble, the quoted alias, and two body uses.
    assert orgs.count("SOK") == 1 + 1 + 2


def test_principal_office_addresses_are_found():
    text = PREAMBLE
    addresses = [s.text for s in _detect(text) if s.category is Category.ADDRESS]
    assert any("Yangjae-dong" in a and "Seoul" in a for a in addresses), addresses
    assert any("Akademika Vargi" in a and "117133" in a for a in addresses), addresses
    assert any("Michurina 98" in a and "443068" in a for a in addresses), addresses
    # The alias quote is not part of the address.
    assert not any("“" in a for a in addresses), addresses


def test_place_alias_and_role_alias_do_not_become_parties():
    spans = _detect(PREAMBLE)
    orgs = {s.text for s in spans if s.category in (Category.ORG, Category.PERSON)}
    assert "Korea" not in orgs
    assert "Party" not in orgs
    assert "MOU" not in orgs


def test_unrelated_acronym_after_a_party_clause_is_not_an_alias():
    text = (
        "Northwind Holdings LLC, a Delaware limited liability company, will report under the "
        "Foreign Corrupt Practices Act (“FCPA”). FCPA applies.\n"
    )
    orgs = [s.text for s in _detect(text) if s.category is Category.ORG]
    assert "FCPA" not in orgs


def test_quoted_factory_name_is_a_company_everywhere():
    text = (
        "SOK shall assign the rights in its agreement with the “IZHAVTO” Factory. "
        "The warranty proffered by SoKia and/or IZHAVTO stays.\n"
    )
    orgs = [s.text for s in _detect(text) if s.category is Category.ORG]
    assert orgs.count("IZHAVTO") == 2
