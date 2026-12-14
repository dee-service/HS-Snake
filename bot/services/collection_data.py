"""
Read-side queries for the card collections HSJeeves uploads (tables created by jeeves-api:
player_collections + player_collection_cards, owner = the Discord id of the API key's owner).
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional



@dataclass(frozen=True)
class CollectionAccount:
    collection_id: int
    region: str
    account_id: str          # "<hi>-<lo>"
    battletag: Optional[str]
    captured_at: datetime    # when the client read it (timezone-aware)
    unique_cards: int
    total_copies: int

    @property
    def label(self) -> str:
        return f"{self.battletag or 'Unknown BattleTag'} ({self.region})"


async def list_collection_accounts(conn, discord_id: str) -> list[CollectionAccount]:
    """The accounts of this Discord user that have an uploaded collection, newest upload first.

    Raises asyncpg.UndefinedTableError while jeeves-api has not created the tables yet."""
    rows = await conn.fetch(
        "SELECT id, region, account_id, battletag, captured_at, unique_cards, total_copies "
        "FROM player_collections WHERE discord_id = $1 ORDER BY captured_at DESC, id",
        discord_id,
    )
    return [
        CollectionAccount(r["id"], r["region"], r["account_id"], r["battletag"], r["captured_at"],
                          r["unique_cards"], r["total_copies"])
        for r in rows
    ]


async def owned_copies(conn, collection_id: int) -> dict[str, int]:
    """card_id -> copies owned over all versions (normal + golden + signature + diamond)."""
    rows = await conn.fetch(
        "SELECT card_id, normal + golden + signature + diamond AS copies "
        "FROM player_collection_cards WHERE collection_id = $1",
        collection_id,
    )
    return {r["card_id"]: r["copies"] for r in rows}


