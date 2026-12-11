"""
Compare a decoded deck with a player's collection: which cards are missing and what they would cost in dust.
Pure logic (no Discord, no database), so it is unit-tested directly.
"""
from dataclasses import dataclass, field

from bot.services.image_generator import _dust_cost
from bot.services.models import CardEntry, DeckInfo


@dataclass
class DeckCheck:
    total_dust: int = 0                 # crafting cost of the whole deck (same rule as /deck)
    missing_dust: int = 0               # crafting cost of the copies the player lacks
    missing_copies: int = 0
    # id(entry) -> copies of that entry the player does not own. Only entries with missing > 0 are present.
    missing: dict = field(default_factory=dict)
    unchecked: list = field(default_factory=list)   # placeholder cards that no source could identify

    @property
    def complete(self) -> bool:
        return self.missing_copies == 0


def all_entries(deck: DeckInfo) -> list[CardEntry]:
    """Main list first, then the sideboards: the same set /deck prices."""
    return [
        *deck.cards,
        *deck.etc_sideboard_cards,
        *deck.zilliax_sideboard_cards,
        *deck.king_sideboard_cards,
        *deck.beatrix_sideboard_cards,
    ]


def total_dust(deck: DeckInfo) -> int:
    """Crafting cost of the whole deck (main list and sideboards)."""
    return sum(_dust_cost(e.card, e.count) for e in all_entries(deck))


def check_deck(deck: DeckInfo, owned: dict[str, int], companion_ids: frozenset = frozenset()) -> DeckCheck:
    """
    owned: card_id -> copies owned. companion_ids: card_ids of fabled companions, which come with their fabled
    card and are never in a collection, so they are not checked (and are not priced as missing).

    Cards that cost no dust (Core, free, earnable) count as owned: they are free for everybody.
    The same card_id in the main list and a sideboard is one pool of copies, used up in list order.
    """
    result = DeckCheck()
    remaining_owned = dict(owned)
    for entry in all_entries(deck):
        card = entry.card
        result.total_dust += _dust_cost(card, entry.count)
        if card.is_placeholder:
            result.unchecked.append(entry)
            continue
        if card.card_id in companion_ids:
            continue
        if _dust_cost(card, 1) == 0:
            continue
        have = min(entry.count, remaining_owned.get(card.card_id, 0))
        remaining_owned[card.card_id] = remaining_owned.get(card.card_id, 0) - have
        lacking = entry.count - have
        if lacking > 0:
            result.missing[id(entry)] = lacking
            result.missing_copies += lacking
            result.missing_dust += _dust_cost(card, lacking)
    return result
