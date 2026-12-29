"""Deterministic pseudo-realistic value generators for the pseudonym vault.

One seeded :class:`random.Random` drives every method, so the same seed always
yields the same value — two machines sharing a vault file agree. The word pools
are curated for this project (short, memorable, contactable-looking without
being real), which is why the values stay stable across upgrades: a generator
change re-maps nothing, because every assignment is persisted anyway.

The public names are deliberately generic (``last_name``, ``company``, ``city``,
``country``, ``word``) — they describe *what* a value is, not where it comes
from, and they are the only surface the vault's generation loop uses.
"""

from __future__ import annotations

from random import Random

# ---------------------------------------------------------------------------
# Word pools (curated; kept small on purpose — distinctness is the caller's job)
# ---------------------------------------------------------------------------

_FIRST_NAMES = [
    "Adrian", "Beatrice", "Claire", "Dominic", "Elise", "Felix", "Grace",
    "Henry", "Iris", "Julian", "Kara", "Leon", "Maeve", "Nolan", "Ophelia",
    "Peter", "Quinn", "Rosa", "Silas", "Tessa", "Ursula", "Victor", "Wendy",
    "Xander", "Yara", "Zachary",
]

_LAST_NAMES = [
    "Ashford", "Blackwell", "Carlisle", "Dunmore", "Eastwood", "Fairbanks",
    "Glenville", "Hawthorne", "Ingram", "Kingsley", "Larkspur", "Mercer",
    "Northrop", "Ollerton", "Pemberton", "Quill", "Ravenswood", "Sinclair",
    "Thornbury", "Underwood", "Voss", "Whitfield", "Yardley", "Winslow",
    "Marlowe", "Holloway", "Ashcombe", "Brightwell", "Coldridge", "Everhart",
    "Frostwick", "Granger",
]

_COMPANY_STEMS = [
    "Aldergate", "Bellweather", "Cinderfall", "Dunbrook", "Emberline",
    "Fairholm", "Glassmoor", "Hollowbrook", "Ironvale", "Juniperhall",
    "Kingsmere", "Larkfield", "Mistral", "Northwind", "Oakenshaw",
    "Pinecrest", "Quarryhill", "Ravenstone", "Silverbrook", "Thornfield",
    "Umberdale", "Valemont", "Westbrook", "Yarrowgate",
]

_COMPANY_SUFFIXES = [
    "Holdings", "Group", "Partners", "Industries", "Enterprises", "Trading",
    "Solutions", "Consulting", "Logistics", "Properties",
]

_CITIES = [
    "Ashford", "Brenham", "Colton", "Dunwick", "Elmsbury", "Fairmouth",
    "Grayson", "Hartfield", "Kirkwall", "Larkton", "Merrow", "Nortonfield",
    "Ockham", "Penhill", "Rushmore", "Stanwick", "Thornebridge", "Ullswater",
    "Valewick", "Westmoor", "Yardleigh", "Zephyrhills",
]

_STATES = [
    "Avonshire", "Brambleton", "Cedarfield", "Dunmoor", "Eastvale",
    "Fairbrook", "Glenmoor", "Halloway", "Ironhill", "Juniperfield",
    "Kingsmoor", "Larkspur", "Mistmoor", "Northfield", "Oakhaven",
    "Pinebrook", "Quillmoor", "Ravensdale", "Silverfield", "Thornbury",
]

_COUNTRIES = [
    "Aldoria", "Bellania", "Cortania", "Dunbrook", "Elvaria", "Fairmont",
    "Granleigh", "Halloway", "Ironvale", "Juniperland", "Kestrel",
    "Larkspur", "Mireland", "Northhaven", "Ostmark", "Pineford",
    "Quorra", "Ravenmark", "Silvaria", "Thornwick", "Ullerdale",
    "Vestfjord", "Westmark", "Yardland",
]

_WORDS = [
    "amber", "basalt", "cedar", "drift", "ember", "fathom", "glade",
    "harbor", "ivory", "juniper", "kiln", "lark", "marrow", "nectar",
    "onyx", "prairie", "quarry", "ridge", "summit", "tundra", "umber",
    "vale", "willow", "yarrow", "zenith", "anchor", "brock", "cinder",
    "dell", "estuary", "ferrite", "grove", "hollow", "islet", "jetty",
    "kindle", "loom", "meadow", "nook", "orchard",
]


class ValueGenerator:
    """Seeded generator of pseudo-realistic names, companies and places.

    Every method draws from :attr:`rng`, so seeding the instance (or the
    constructor) fixes the whole output stream.
    """

    def __init__(self, seed: int | None = None):
        self.rng = Random()
        if seed is not None:
            self.rng.seed(seed)

    def seed_instance(self, seed: int) -> None:
        self.rng.seed(seed)

    # -- people ------------------------------------------------------------

    def first_name(self) -> str:
        return self.rng.choice(_FIRST_NAMES)

    def last_name(self) -> str:
        return self.rng.choice(_LAST_NAMES)

    # -- organizations -----------------------------------------------------

    def company(self) -> str:
        stem = self.rng.choice(_COMPANY_STEMS)
        suffix = self.rng.choice(_COMPANY_SUFFIXES)
        return f"{stem} {suffix}"

    # -- places ------------------------------------------------------------

    def building_number(self) -> str:
        return str(self.rng.randrange(1, 9999))

    def street_name(self) -> str:
        return self.rng.choice(_LAST_NAMES) + " " + self.rng.choice(
            ["Street", "Avenue", "Road", "Lane", "Boulevard", "Way"]
        )

    def city(self) -> str:
        return self.rng.choice(_CITIES)

    def state(self) -> str:
        return self.rng.choice(_STATES)

    def zipcode(self) -> str:
        return f"{self.rng.randrange(10000, 99999)}"

    def country(self) -> str:
        return self.rng.choice(_COUNTRIES)

    # -- words -------------------------------------------------------------

    def word(self) -> str:
        return self.rng.choice(_WORDS)