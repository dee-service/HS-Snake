"""
Deck-related slash commands: /deck, /analyzedeck, /deckimage.
"""
import io
import logging

import discord
from discord import app_commands
from discord.ext import commands

from bot.commands.deck_check_ui import RARITY_ICON, AccountPicker, build_check_text, build_deck_text
from bot.services.collection_data import CollectionAccount, list_collection_accounts, owned_copies
from bot.services.db import get_db
from bot.services.deck_check import all_entries, check_deck
from bot.services.deck_decoder import DeckDecoder
from bot.services.hs_json_client import HSJsonClient
from bot.services.image_generator import ImageGenerator, _dust_cost as _image_dust_cost

log = logging.getLogger(__name__)

FORMAT_LABELS = {
    1: "Wild",
    2: "Standard",
    3: "Classic",
    4: "Twist",
}


def _total_dust(deck) -> int:
    """Same calculation as the /deckimage footer: main cards plus every sideboard card."""
    entries = [
        *deck.cards,
        *deck.etc_sideboard_cards,
        *deck.zilliax_sideboard_cards,
        *deck.king_sideboard_cards,
        *deck.beatrix_sideboard_cards,
    ]
    return sum(_image_dust_cost(e.card, e.count) for e in entries)


def build_simple_deck_text(deck, code: str) -> str:
    """The plain deck list (no collection data). Same layout as the collection check, see deck_check_ui."""
    return build_deck_text(deck, code)


TYPE_LABELS = {
    "MINION":   "Minions",
    "SPELL":    "Spells",
    "WEAPON":   "Weapons",
    "HERO":     "Heroes",
    "LOCATION": "Locations",
    "OTHER":    "Other",
}


def _subtype(card) -> str:
    """Return the tribe (minion) or spell school, or '-' if none."""
    if card.race:
        return card.race.capitalize()
    if card.spell_school:
        return card.spell_school.capitalize()
    return "-"


def _table_block(entries) -> str:
    """Render a section of cards as a monospace code-block table."""
    if not entries:
        return ""

    sorted_e = sorted(entries, key=lambda e: (e.card.cost, e.card.name))

    # Column widths
    name_w    = max(len(e.card.name) for e in sorted_e)
    subtype_w = max(len(_subtype(e.card)) for e in sorted_e)
    name_w    = max(name_w, 4)
    subtype_w = max(subtype_w, 4)

    header = f"  {'Cost':<4} {'Cnt':<3} {'Name':<{name_w}}  {'Type':<{subtype_w}}"
    sep    = "─" * len(header)
    rows   = [header, sep]

    for e in sorted_e:
        rar  = RARITY_ICON.get(e.card.rarity.upper(), "⚪")
        cost = str(e.card.cost)
        cnt  = f"×{e.count}"
        name = e.card.name
        sub  = _subtype(e.card)
        rows.append(f"{rar} {cost:<4} {cnt:<3} {name:<{name_w}}  {sub:<{subtype_w}}")

    return "```\n" + "\n".join(rows) + "\n```"


def _mana_curve_block(deck) -> str:
    """Render a mana curve as a vertical bar chart in a code block."""
    curve: dict[str, int] = {}
    for entry in deck.cards:
        cost = entry.card.cost
        key = "7+" if cost >= 7 else str(cost)
        curve[key] = curve.get(key, 0) + entry.count

    labels = [str(i) for i in range(7)] + ["7+"]
    counts = [curve.get(lbl, 0) for lbl in labels]
    max_count = max(counts) or 1
    bar_height = 8

    rows = []
    for row in range(bar_height, 0, -1):
        line = ""
        for count in counts:
            filled = round(count / max_count * bar_height)
            line += " █ " if filled >= row else "   "
        rows.append(line)

    rows.append("─" * (len(labels) * 3))
    rows.append("".join(f"{lbl:^3}" for lbl in labels))
    rows.append("".join(f"{c:^3}" for c in counts))

    return "```\n" + "\n".join(rows) + "\n```"


def build_deck_embed(deck) -> discord.Embed:
    """Return the detailed grouped embed (used by /deckanalyze)."""
    total_dust = _total_dust(deck)
    title = f"{deck.hero_class} — {deck.format_label}"
    embed = discord.Embed(title=title, colour=0x1A1A2E)
    embed.description = f"**Cost:** {total_dust:,} 💠  |  **Cards:** {deck.total_cards}"
    if deck.unknown_cards:
        ids = ", ".join(str(e.card.dbf_id) for e in deck.unknown_cards)
        embed.description += f"\n⚠️ Could not identify card(s) with dbfId {ids} (too new for the card database)."

    type_order = ["MINION", "SPELL", "WEAPON", "LOCATION", "HERO", "OTHER"]
    grouped: dict[str, list] = {t: [] for t in type_order}

    for entry in deck.cards:
        ct = entry.card.card_type.upper()
        grouped.get(ct, grouped["OTHER"]).append(entry)

    for type_key in type_order:
        entries = grouped[type_key]
        if not entries:
            continue
        label = f"{TYPE_LABELS.get(type_key, type_key)} ({len(entries)})"
        block = _table_block(entries)
        # Discord embed field value limit is 1024 chars; truncate if needed
        if len(block) > 1024:
            block = block[:1020] + "\n```"
        embed.add_field(name=label, value=block, inline=False)

    if deck.etc_sideboard_cards:
        block = _table_block(deck.etc_sideboard_cards)
        if len(block) > 1024:
            block = block[:1020] + "\n```"
        embed.add_field(name="E.T.C. Band Manager sideboard (3)", value=block, inline=False)

    if deck.zilliax_sideboard_cards:
        block = _table_block(deck.zilliax_sideboard_cards)
        if len(block) > 1024:
            block = block[:1020] + "\n```"
        embed.add_field(name="Zilliax Deluxe 3000 modules (2)", value=block, inline=False)

    if deck.king_sideboard_cards:
        block = _table_block(deck.king_sideboard_cards)
        if len(block) > 1024:
            block = block[:1020] + "\n```"
        embed.add_field(name="King of the Underbelly sideboard (3)", value=block, inline=False)

    if deck.beatrix_sideboard_cards:
        block = _table_block(deck.beatrix_sideboard_cards)
        if len(block) > 1024:
            block = block[:1020] + "\n```"
        embed.add_field(name="Commander Beatrix minion", value=block, inline=False)

    embed.add_field(name="Mana Curve", value=_mana_curve_block(deck), inline=False)

    return embed


class DeckCommands(commands.Cog):
    """Commands for Hearthstone deck codes."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.hs_client = HSJsonClient()
        self.decoder = DeckDecoder(self.hs_client)
        self.image_gen = ImageGenerator(self.hs_client)

    async def _accounts_with_collection(self, user_id: int) -> list[CollectionAccount]:
        """The user's accounts that have an uploaded collection. Any DB trouble (or tables that do not exist yet)
        means none, so /deck keeps working as the plain list."""
        try:
            async with get_db() as conn:
                return await list_collection_accounts(conn, str(user_id))
        except Exception:
            log.warning("collection lookup failed, showing the plain deck list", exc_info=True)
            return []

    async def check_text(self, code: str, account: CollectionAccount) -> str:
        """The deck list with the cards this account lacks marked."""
        deck = await self.decoder.decode(code.strip())
        companions: set[str] = set()
        for entry in all_entries(deck):
            if not entry.card.is_placeholder:
                companions.update(c.card_id for c in await self.hs_client.get_fabled_companions(entry.card.card_id))
        async with get_db() as conn:
            owned = await owned_copies(conn, account.collection_id)
        return build_check_text(deck, check_deck(deck, owned, frozenset(companions)), code.strip(), account)

    @app_commands.command(name="deck", description="Show a card list for a Hearthstone deck code (missing cards marked if you synced your collection).")
    @app_commands.describe(code="The Hearthstone deck code to decode")
    async def deck(self, interaction: discord.Interaction, code: str) -> None:
        log.info("/deck user=%s guild=%s channel=%s code=%.40s", interaction.user, interaction.guild_id, interaction.channel_id, code.strip())
        accounts = await self._accounts_with_collection(interaction.user.id)
        log.info("/deck collection accounts found: %d (discord id ends %s)", len(accounts), str(interaction.user.id)[-3:])

        if len(accounts) > 1:
            # Private choice; the list itself is posted publicly by the picker.
            await interaction.response.send_message(
                "You have more than one account with a synced collection. Which one should I check?",
                view=AccountPicker(self.check_text, code, accounts), ephemeral=True,
            )
            return

        await interaction.response.send_message("⏳ Decoding deck…")
        try:
            if accounts:
                text = await self.check_text(code, accounts[0])
            else:
                deck = await self.decoder.decode(code.strip())
                text = build_simple_deck_text(deck, code.strip())
            await interaction.edit_original_response(content=text)
        except ValueError as exc:
            await interaction.edit_original_response(content=f"❌ Invalid deck code: {exc}")
        except Exception:
            log.exception("Unexpected error in /deck")
            await interaction.edit_original_response(content="❌ Something went wrong. Please try again.")

    @app_commands.command(name="deckanalyze", description="Show a detailed grouped analysis of a Hearthstone deck.")
    @app_commands.describe(code="The Hearthstone deck code to analyze")
    async def analyzedeck(self, interaction: discord.Interaction, code: str) -> None:
        log.info("/deckanalyze user=%s guild=%s channel=%s code=%.40s", interaction.user, interaction.guild_id, interaction.channel_id, code.strip())
        await interaction.response.send_message("⏳ Analysing deck…")
        try:
            deck = await self.decoder.decode(code.strip())
            embed = build_deck_embed(deck)
            await interaction.edit_original_response(content=None, embed=embed)
        except ValueError as exc:
            await interaction.edit_original_response(content=f"❌ Invalid deck code: {exc}")
        except Exception:
            log.exception("Unexpected error in /deckanalyze")
            await interaction.edit_original_response(content="❌ Something went wrong. Please try again.")

    @app_commands.command(name="deckimage", description="Render a visual image of a Hearthstone deck.")
    @app_commands.describe(code="The Hearthstone deck code to render")
    async def deckimage(self, interaction: discord.Interaction, code: str) -> None:
        log.info("/deckimage user=%s guild=%s channel=%s code=%.40s", interaction.user, interaction.guild_id, interaction.channel_id, code.strip())
        await interaction.response.defer()
        try:
            deck = await self.decoder.decode(code.strip())
            image_bytes = await self.image_gen.generate_deck_image(deck)
            file = discord.File(fp=image_bytes, filename="deck.png")
            await interaction.followup.send(
                content=f"**{deck.hero_class}** — {deck.format_label}  ·  {deck.total_cards} cards",
                file=file,
            )
        except ValueError as exc:
            await interaction.followup.send(content=f"❌ Invalid deck code: {exc}", ephemeral=True)
        except Exception:
            log.exception("Unexpected error in /deckimage")
            await interaction.followup.send(content="❌ Something went wrong. Please try again.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(DeckCommands(bot))

