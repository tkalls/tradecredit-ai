"""Readable invented names. Each distinctive word is built from syllables, not picked from life."""

import random
from dataclasses import dataclass
from itertools import product

from synthetic.pdf_packs import SANCTIONED

# The endings hold clusters neither Swahili nor English words use, so a made-up word stays made up.
_STARTS = (
    "Bem", "Dov", "Fal", "Gav", "Hav", "Jur", "Kes", "Lum", "Mib", "Nar", "Orv", "Pel", "Rud",
    "Sef", "Tam", "Ulb", "Vek", "Wim", "Yor", "Zan", "Chel", "Pir", "Kov", "Lir", "Gos", "Hul",
    "Jem", "Nup", "Rav", "Tiv",
)  # fmt: skip
_ENDS = (
    "brova", "drilo", "ktavi", "lquen", "mbrek", "ndrova", "pstra", "rvixa", "skelu", "tvano",
    "vrimo", "xandu", "zvela", "gruma", "dvika", "lsteno",
)  # fmt: skip
WORDS = tuple(a + b + c for a, b, c in product(_STARTS, "aeiou", _ENDS))
HELD_OUT_WORDS = WORDS[::6]  # so no applicant is in both splits
BOOK_WORDS = tuple(word for word in WORDS if word not in set(HELD_OUT_WORDS))

CITIES = ("Dar es Salaam", "Arusha", "Mwanza", "Dodoma", "Mbeya", "Tanga", "Morogoro")
BANKS = tuple(
    f"{name} (synthetic)"
    for name in (
        "Umbeviro Commercial Bank",
        "Taluvrek Trade Bank",
        "Corvimstra Merchant Bank",
        "Jandrexa Savings Bank",
    )
)


@dataclass(frozen=True)
class Trade:
    company: str
    supplier: str
    peak: int  # the busiest month, 1 to 12
    goods: tuple[tuple[str, float], ...]  # what it imports, and a typical unit price in USD


TRADES = (
    Trade(
        "Hardware Imports Ltd",
        "Tools Export Co",
        8,
        (("Cordless drill sets", 62.5), ("Steel door hinges, boxed", 38), ("Wire mesh rolls", 74)),
    ),
    Trade(
        "Water Systems Ltd",
        "Pumps Export Co",
        9,
        (("Submersible pumps", 485), ("Pressure pipes, 6 m", 18.5), ("Gate valves", 26)),
    ),
    Trade(
        "Electrical Supplies Ltd",
        "Cable Export Co",
        7,
        (("Copper cable drums", 210), ("Distribution boards", 95), ("LED floodlights", 31)),
    ),
    Trade(
        "Auto Parts Ltd",
        "Motor Spares Export Co",
        12,
        (("Brake pad sets", 16), ("Clutch kits", 71), ("Shock absorbers", 34)),
    ),
    Trade(
        "Farm Inputs Ltd",
        "Farm Tools Export Co",
        11,
        (("Knapsack sprayers", 22), ("Drip irrigation kits", 140), ("Shade netting rolls", 58)),
    ),
    Trade(
        "Homeware Imports Ltd",
        "Kitchenware Export Co",
        12,
        (("Stainless cookware sets", 54), ("Glass tumblers, boxed", 14.5), ("Serving trays", 6.8)),
    ),
    Trade(
        "Textile Imports Ltd",
        "Fabrics Export Co",
        6,
        (("Cotton fabric rolls", 88), ("Polyester thread, boxed", 19), ("Sewing machines", 175)),
    ),
    Trade(
        "Medical Supplies Ltd",
        "Clinic Goods Export Co",
        3,
        (
            ("Examination gloves, cartons", 41),
            ("Wheelchairs", 118),
            ("Blood pressure monitors", 29),
        ),
    ),
)

COUNTRIES = ("Norvania", "Drasvia", "Quillorra", "Belmorra", "Tovenne", "Ustrelle")
_SUPPLIERS = tuple(
    a + b
    for a, b in product(
        ("Lindo", "Brune", "Hesta", "Tavri", "Olma", "Vinte"),
        ("qvale", "meldt", "rovna", "vrik", "mundby", "xholt", "prena", "drask"),
    )
)


def supplier(rng: random.Random, trade: Trade, *, sanctioned: bool) -> tuple[str, str]:
    """A supplier in this trade and its country. One supplier always has the same country."""
    row = TRADES.index(trade)
    own = _SUPPLIERS[row :: len(TRADES)]
    if sanctioned:
        return f"{own[0]} {trade.supplier} (synthetic)", SANCTIONED[row % len(SANCTIONED)]
    index = rng.randrange(1, len(own))
    country = COUNTRIES[(row + index) % len(COUNTRIES)]
    return f"{own[index]} {trade.supplier} (synthetic)", f"{country} (synthetic)"
