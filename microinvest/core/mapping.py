"""Merchant descriptor -> instrument mapping.

Phase 1: mappings live in the database (instrument_mappings table), seeded
from SEED_MAPPINGS below and editable over the API. MappingSet is the pure
matching engine; callers build it from DB rows and fall back to the seed
list when the table is empty. Confidence below CONFIDENCE_THRESHOLD (see
rules.py) is recorded but never invested against.
"""

import re
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class MerchantMatch:
    merchant_key: str
    display_name: str
    ticker: str
    confidence: float


# Brands map to their ULTIMATE LISTED OWNER, not the shop on the receipt:
# Costa -> Coca-Cola, Whole Foods -> Amazon, Primark -> AB Foods. Ownership
# changes over time (e.g. Boots went private in 2025), so at scale this table
# needs curation and effective dates — see ARCHITECTURE.md §3.2. Confidence
# below the threshold is recorded but never invested against.
SEED_MAPPINGS: list[tuple[str, MerchantMatch]] = [
    (r"AMZN|AMAZON", MerchantMatch("amazon", "Amazon", "AMZN", 0.98)),
    (r"WHOLE\s?FOODS", MerchantMatch("amazon", "Whole Foods (Amazon)", "AMZN", 0.92)),
    (r"TESCO", MerchantMatch("tesco", "Tesco", "TSCO.L", 0.95)),
    (r"SAINSBURY", MerchantMatch("sainsburys", "Sainsbury's", "SBRY.L", 0.95)),
    (r"ARGOS", MerchantMatch("sainsburys", "Argos (Sainsbury's)", "SBRY.L", 0.92)),
    (r"STARBUCKS", MerchantMatch("starbucks", "Starbucks", "SBUX", 0.95)),
    (r"NETFLIX", MerchantMatch("netflix", "Netflix", "NFLX", 0.97)),
    (r"GREGGS", MerchantMatch("greggs", "Greggs", "GRG.L", 0.95)),
    (r"MCDONALD", MerchantMatch("mcdonalds", "McDonald's", "MCD", 0.95)),
    (r"UBER", MerchantMatch("uber", "Uber", "UBER", 0.90)),
    (r"APPLE\.COM|ITUNES", MerchantMatch("apple", "Apple", "AAPL", 0.90)),
    (r"COSTA", MerchantMatch("coca_cola", "Costa (Coca-Cola)", "KO", 0.85)),
    (r"INSTAGRAM|FACEBOOK|META", MerchantMatch("meta", "Meta (Facebook/Instagram)", "META", 0.92)),
    (r"PRIMARK", MerchantMatch("ab_foods", "Primark (AB Foods)", "ABF.L", 0.95)),
    (r"CADBURY", MerchantMatch("mondelez", "Cadbury (Mondelez)", "MDLZ", 0.90)),
    # Franchise nuance: Domino's UK is its own London-listed company (DOM.L),
    # separate from US Domino's (DPZ) — the UK entity earns from a UK order.
    (r"DOMINO'?S", MerchantMatch("dominos_uk", "Domino's Pizza UK (DOM.L)", "DOM.L", 0.85)),
    # Deliberately below threshold — exercises the low-confidence skip path.
    (r"TEMU", MerchantMatch("temu", "Temu (PDD Holdings)", "PDD", 0.50)),
]


class MappingSet:
    """Ordered first-match-wins descriptor matcher."""

    def __init__(self, rules: Iterable[tuple[str, MerchantMatch]]):
        self._rules = list(rules)
        self._compiled = [(re.compile(p, re.IGNORECASE), m) for p, m in self._rules]

    def map_descriptor(self, raw_descriptor: str) -> MerchantMatch | None:
        for pattern, match in self._compiled:
            if pattern.search(raw_descriptor):
                return match
        return None

    def display_for_ticker(self, ticker: str) -> str:
        for _, match in self._rules:
            if match.ticker == ticker:
                return match.display_name
        return ticker


def default_mapping_set() -> MappingSet:
    return MappingSet(SEED_MAPPINGS)
