"""
Background sync of guild_members (registered users per server) and guild_settings.guild_name,
see bot/services/guild_members.py.

Runs every 10 minutes (so a new /rank registration or a member join shows up in the API within
that time) and drops a server's rows when the bot leaves it.
"""
import logging

import discord
from discord.ext import commands, tasks

from bot.services.db import get_db
from bot.services.guild_members import remove_guild, replace_guild_members, update_guild_names

log = logging.getLogger(__name__)


class GuildMembersSync(commands.Cog):

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.sync.start()

    async def cog_unload(self) -> None:
        self.sync.cancel()

    @tasks.loop(minutes=10)
    async def sync(self) -> None:
        try:
            async with get_db() as conn:
                registered = {r["discord_id"] for r in await conn.fetch("SELECT DISTINCT discord_id FROM user_battletags")}
                for guild in self.bot.guilds:
                    ids = {str(m.id) for m in guild.members} & registered
                    await replace_guild_members(conn, guild.id, ids)
                await update_guild_names(conn, {g.id: g.name for g in self.bot.guilds})
        except Exception:
            log.exception("guild_members sync failed")  # retried on the next tick

    @sync.before_loop
    async def _wait(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        if before.name != after.name:
            async with get_db() as conn:
                await update_guild_names(conn, {after.id: after.name})

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        async with get_db() as conn:
            await remove_guild(conn, guild.id)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(GuildMembersSync(bot))
