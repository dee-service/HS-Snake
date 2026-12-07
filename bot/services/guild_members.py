"""
Keeps the guild_members table (registered users per Discord server) in step with Discord.

jeeves-api has no Discord connection, so the bot publishes who is in which server and the
API's /API/season-score?guild= reads it. Only users with a registered BattleTag are stored.
"""


async def replace_guild_members(conn, guild_id: int, discord_ids: set[str]) -> None:
    """Make guild_members hold exactly `discord_ids` for the guild."""
    ids = sorted(discord_ids)
    async with conn.transaction():
        await conn.execute(
            "DELETE FROM guild_members WHERE guild_id = $1 AND discord_id <> ALL($2::text[])",
            guild_id, ids,
        )
        await conn.execute(
            "INSERT INTO guild_members (guild_id, discord_id) "
            "SELECT $1, unnest($2::text[]) ON CONFLICT DO NOTHING",
            guild_id, ids,
        )


async def remove_guild(conn, guild_id: int) -> None:
    await conn.execute("DELETE FROM guild_members WHERE guild_id = $1", guild_id)
