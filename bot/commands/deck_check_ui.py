"""
The owned-versus-missing view of /deck: the compact list with missing cards marked, and the private account picker.

Uses the card collection HSJeeves uploads (see services/collection_data.py). A player with several uploaded
accounts picks one in a private (ephemeral) message; the resulting list is always public.
"""
import logging
from typing import Awaitable, Callable

import discord

from bot.services.collection_data import CollectionAccount

log = logging.getLogger(__name__)

DISCORD_LIMIT = 2000

RARITY_ICON = {
    "FREE":      "⚪",
    "COMMON":    "⚪",
    "RARE":      "🔵",
    "EPIC":      "🟣",
    "LEGENDARY": "🟡",
}


def _entry_lines(deck, missing: dict) -> list[str]:
    """Compact list: one short line per card, the circle shows the rarity, a cross shows how many copies are missing."""
    def mark(entry) -> str:
        n = missing.get(id(entry), 0)
        return f" ❌{n}" if n else ""

    def icon(entry) -> str:
        return RARITY_ICON.get(entry.card.rarity.upper(), "⚪")

    lines = [f"{icon(e)} {e.count}x ({e.card.cost}) {e.card.name}{mark(e)}"
             for e in sorted(deck.cards, key=lambda e: (e.card.cost, e.card.name))]
    for title, entries in (
        ("E.T.C. Band Manager:", deck.etc_sideboard_cards),
        ("Zilliax modules:", deck.zilliax_sideboard_cards),
        ("King of the Underbelly:", deck.king_sideboard_cards),
        ("Commander Beatrix:", deck.beatrix_sideboard_cards),
    ):
        if entries:
            lines.append(title)
            lines += [f"{icon(e)} ({e.card.cost}) {e.card.name}{mark(e)}" for e in sorted(entries, key=lambda e: e.card.name)]
    for e in deck.unknown_cards:
        lines.append(f"⚠️ unknown card (dbfId {e.card.dbf_id}), not checked")
    return lines


def build_deck_text(deck, code: str, check=None, account: CollectionAccount | None = None) -> str:
    """
    The one deck list layout: header, a compact code-block list (the deck code at the end) and, when the deck was
    checked against a collection, markers for missing cards, `cost/missing` dust and a small footer.
    Fits one Discord message.
    """
    from bot.services.deck_check import total_dust

    if check is not None:
        head = f"**{deck.hero_class} deck - {deck.format_label}**\n**{check.total_dust}/{check.missing_dust}** 💠"
    else:
        head = f"**{deck.hero_class} deck - {deck.format_label}**\n**{total_dust(deck)}** 💠"
    foot = ""
    if check is not None and account is not None:
        status = "✅ complete" if check.complete else f"❌ {check.missing_copies} missing"
        foot = (f"\n-# {status} · {account.label} · read <t:{int(account.captured_at.timestamp())}:R>"
                " · Core, free and earnable cards count as owned")

    def assemble(lines: list[str], with_code: bool) -> str:
        sep = "─" * min(max((len(x) for x in lines), default=10), 40)
        body = "\n".join(lines + ([sep, code] if with_code else []))
        return f"{head}\n```\n{body}\n```{foot}"

    lines = _entry_lines(deck, check.missing if check is not None else {})
    text = assemble(lines, True)
    if len(text) <= DISCORD_LIMIT:
        return text
    text = assemble(lines, False)       # too long: the code goes first
    while len(text) > DISCORD_LIMIT and lines:
        lines = lines[:-1]
        text = assemble(lines + ["…"], False)
    return text


def build_check_text(deck, check, code: str, account: CollectionAccount) -> str:
    return build_deck_text(deck, code, check, account)


class AccountPicker(discord.ui.View):
    """Private account choice. Only the user who ran the command sees it."""

    def __init__(self, check_text: Callable[[str, CollectionAccount], Awaitable[str]], code: str,
                 accounts: list[CollectionAccount]) -> None:
        super().__init__(timeout=120)
        self.check_text = check_text
        self.code = code
        self.accounts = {str(a.collection_id): a for a in accounts[:25]}
        select = discord.ui.Select(
            placeholder="Which account?",
            options=[discord.SelectOption(label=a.label, value=str(a.collection_id), description=f"{a.unique_cards} unique cards")
                     for a in accounts[:25]],
        )
        select.callback = self._chosen
        self.add_item(select)

    async def _chosen(self, interaction: discord.Interaction) -> None:
        account = self.accounts[interaction.data["values"][0]]
        await interaction.response.edit_message(content=f"⏳ Checking **{account.label}**…", view=None)
        try:
            text = await self.check_text(self.code, account)
        except ValueError as exc:
            await interaction.edit_original_response(content=f"❌ Invalid deck code: {exc}")
            return
        except Exception:
            log.exception("Unexpected error in /deck (collection check)")
            await interaction.edit_original_response(content="❌ Something went wrong. Please try again.")
            return
        await interaction.edit_original_response(content=f"✅ Checked **{account.label}**. The list is posted below.")
        await interaction.followup.send(text)  # public
