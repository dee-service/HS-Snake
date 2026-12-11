"""Tests for /deckcheck: the owned-versus-missing logic and the message text."""
from datetime import datetime, timezone

from bot.commands.deck_check_ui import build_check_text, build_deck_text
from bot.services.collection_data import CollectionAccount
from bot.services.deck_check import check_deck
from bot.services.models import CardEntry, CardInfo, DeckInfo


def card(card_id, rarity="COMMON", cost=1, card_set="TITANS", **kw):
    return CardInfo(dbf_id=abs(hash(card_id)) % 100000, card_id=card_id, name=card_id.title(), cost=cost,
                    card_type="MINION", rarity=rarity, card_class="PRIEST", card_set=card_set, **kw)


def deck(cards, **kw):
    return DeckInfo(format_id=1, format_label="Wild", hero_dbf_id=813, hero_class="Priest", cards=cards, **kw)


ACCOUNT = CollectionAccount(1, "EU", "1-2", "Deesnow#2794", datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc), 10, 20)


def test_owning_everything_is_complete_and_costs_nothing_missing():
    d = deck([CardEntry(card("A"), 2), CardEntry(card("L", "LEGENDARY"), 1)])
    r = check_deck(d, {"A": 2, "L": 1})
    assert r.complete and r.missing_dust == 0 and r.missing == {}
    assert r.total_dust == 2 * 40 + 1600


def test_missing_copies_are_priced_by_rarity():
    a, e, l = card("A", "COMMON"), card("E", "EPIC"), card("L", "LEGENDARY")
    ea, ee, el = CardEntry(a, 2), CardEntry(e, 2), CardEntry(l, 1)
    r = check_deck(deck([ea, ee, el]), {"A": 1, "E": 2})
    assert r.missing == {id(ea): 1, id(el): 1}
    assert r.missing_copies == 2
    assert r.missing_dust == 40 + 1600
    assert r.total_dust == 80 + 800 + 1600


def test_golden_and_other_versions_count_as_copies_through_the_summed_input():
    # collection_data sums normal+golden+signature+diamond; 1 golden + 1 normal covers a 2-of
    assert check_deck(deck([CardEntry(card("A"), 2)]), {"A": 2}).complete


def test_more_copies_than_needed_is_fine():
    assert check_deck(deck([CardEntry(card("A"), 2)]), {"A": 37}).complete


def test_core_free_and_earnable_cards_count_as_owned():
    core = card("CORE_X", "COMMON", card_set="CORE")
    free = card("F", "FREE")
    earn = card("W", "EPIC", how_to_earn="Earnable by completing the Wild Tavern Pass")
    r = check_deck(deck([CardEntry(core, 2), CardEntry(free, 2), CardEntry(earn, 2)]), {})
    assert r.complete and r.missing_dust == 0 and r.total_dust == 0


def test_fabled_companions_are_not_checked():
    fabled, comp = card("FAB", "LEGENDARY"), card("FAB_t1", "EPIC")
    ef, ec = CardEntry(fabled, 1), CardEntry(comp, 1)
    r = check_deck(deck([ef, ec]), {"FAB": 1}, frozenset({"FAB_t1"}))
    assert r.complete


def test_unknown_cards_are_reported_not_checked():
    ph = CardInfo(dbf_id=9, card_id="UNKNOWN_9", name="Unknown card (9)", cost=0, card_type="UNKNOWN", rarity="FREE",
                  card_class="NEUTRAL", card_set="UNKNOWN", is_placeholder=True)
    r = check_deck(deck([CardEntry(ph, 2)]), {})
    assert r.complete and len(r.unchecked) == 1


def test_same_card_in_main_and_sideboard_shares_one_pool_of_copies():
    a = card("A", "RARE")
    main, side = CardEntry(a, 1), CardEntry(a, 1)
    r = check_deck(deck([main], etc_sideboard_cards=[side]), {"A": 1})
    assert r.missing == {id(side): 1}
    assert r.missing_dust == 100


def test_text_header_and_cost_versus_missing():
    ea = CardEntry(card("A", "EPIC", cost=3), 2)
    el = CardEntry(card("L", "LEGENDARY", cost=8), 1)
    d = deck([ea, el])
    text = build_check_text(d, check_deck(d, {"A": 2}), "CODE123", ACCOUNT)
    lines = text.splitlines()
    assert lines[0] == "**Priest deck - Wild**"
    assert lines[1] == "**2400/1600** 💠"
    assert lines[2] == "```"
    assert lines[3] == "🟣 2x (3) A"
    assert lines[4] == "🟡 1x (8) L ❌1"
    assert lines[5] == "─" * len("🟡 1x (8) L ❌1")   # separator before the code
    assert lines[6] == "CODE123"          # copyable, inside the block
    assert lines[7] == "```"
    assert "# " not in text.replace("-# ", "")  # no big headings
    assert "❌ 1 missing" in lines[8] and "Deesnow#2794 (EU)" in lines[8]


def test_text_when_complete():
    d = deck([CardEntry(card("A", "RARE", cost=2), 2)])
    text = build_check_text(d, check_deck(d, {"A": 2}), "C", ACCOUNT)
    assert "**200/0** 💠" in text
    assert "✅ complete" in text and "❌" not in text


def test_sideboards_get_a_short_title_and_markers():
    a = card("A", "RARE", cost=2)
    main, side = CardEntry(a, 1), CardEntry(a, 1)
    d = deck([main], etc_sideboard_cards=[side])
    text = build_check_text(d, check_deck(d, {"A": 1}), "C", ACCOUNT)
    assert "E.T.C. Band Manager:\n🔵 (2) A ❌1" in text


def test_text_never_exceeds_the_discord_limit():
    entries = [CardEntry(card(f"CARD_{i}_{'x' * 40}", "RARE", cost=i % 10), 2) for i in range(60)]
    d = deck(entries)
    text = build_check_text(d, check_deck(d, {}), "C" * 600, ACCOUNT)
    assert len(text) <= 2000
    assert text.count("```") == 2          # the block is still closed


# ---- the /deck command: which view the player gets --------------------------------------------------------------

import pytest
from unittest.mock import AsyncMock, MagicMock

from bot.commands.deck_commands import DeckCommands


def _cog(accounts):
    cog = DeckCommands(MagicMock())
    cog._accounts_with_collection = AsyncMock(return_value=accounts)
    cog.check_text = AsyncMock(return_value="CHECKED")
    cog.decoder = MagicMock()
    cog.decoder.decode = AsyncMock(return_value=deck([CardEntry(card("A", "RARE", cost=2), 2)]))
    return cog


def _interaction():
    i = MagicMock()
    i.user.id = 42
    i.response.send_message = AsyncMock()
    i.edit_original_response = AsyncMock()
    return i


@pytest.mark.asyncio
async def test_deck_without_a_collection_shows_the_plain_list():
    cog, i = _cog([]), _interaction()
    await DeckCommands.deck.callback(cog, i, "CODE")
    text = i.edit_original_response.await_args.kwargs["content"]
    assert text.startswith("**Priest deck - Wild**\n**200** 💠\n```") and "❌" not in text and "-#" not in text
    cog.check_text.assert_not_awaited()
    assert "ephemeral" not in i.response.send_message.await_args.kwargs


@pytest.mark.asyncio
async def test_deck_with_one_account_shows_the_check_publicly():
    cog, i = _cog([ACCOUNT]), _interaction()
    await DeckCommands.deck.callback(cog, i, "CODE")
    cog.check_text.assert_awaited_once_with("CODE", ACCOUNT)
    assert i.edit_original_response.await_args.kwargs["content"] == "CHECKED"
    assert "ephemeral" not in i.response.send_message.await_args.kwargs


@pytest.mark.asyncio
async def test_deck_with_several_accounts_asks_privately_first():
    other = CollectionAccount(2, "US", "3-4", "Other#1111", ACCOUNT.captured_at, 5, 9)
    cog, i = _cog([ACCOUNT, other]), _interaction()
    await DeckCommands.deck.callback(cog, i, "CODE")
    kwargs = i.response.send_message.await_args.kwargs
    assert kwargs["ephemeral"] is True and kwargs["view"] is not None
    cog.check_text.assert_not_awaited()          # nothing is posted before an account is chosen
    i.edit_original_response.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_failing_collection_lookup_falls_back_to_the_plain_list():
    cog = DeckCommands(MagicMock())
    cog.decoder = MagicMock()
    cog.decoder.decode = AsyncMock(return_value=deck([CardEntry(card("A", "RARE", cost=2), 2)]))
    import bot.commands.deck_commands as dc
    broken = MagicMock(side_effect=RuntimeError("db down"))
    orig, dc.get_db = dc.get_db, broken
    try:
        i = _interaction()
        await DeckCommands.deck.callback(cog, i, "CODE")
    finally:
        dc.get_db = orig
    assert i.edit_original_response.await_args.kwargs["content"].startswith("**Priest deck - Wild**")


@pytest.mark.asyncio
async def test_picker_posts_the_list_publicly_and_keeps_the_choice_private():
    from bot.commands.deck_check_ui import AccountPicker
    other = CollectionAccount(2, "US", "3-4", "Other#1111", ACCOUNT.captured_at, 5, 9)
    check = AsyncMock(return_value="THE LIST")
    picker = AccountPicker(check, "CODE", [ACCOUNT, other])
    i = MagicMock()
    i.data = {"values": ["2"]}
    i.response.edit_message = AsyncMock()
    i.edit_original_response = AsyncMock()
    i.followup.send = AsyncMock()
    await picker._chosen(i)
    check.assert_awaited_once_with("CODE", other)
    i.followup.send.assert_awaited_once_with("THE LIST")          # no ephemeral flag: public
    assert "Other#1111" in i.edit_original_response.await_args.kwargs["content"]


def test_plain_list_has_the_same_layout_as_the_checked_one():
    d = deck([CardEntry(card("A", "EPIC", cost=3), 2)])
    plain = build_deck_text(d, "CODE").splitlines()
    checked = build_check_text(d, check_deck(d, {"A": 2}), "CODE", ACCOUNT).splitlines()
    assert plain[0] == checked[0] == "**Priest deck - Wild**"
    assert plain[1] == "**800** 💠" and checked[1] == "**800/0** 💠"
    assert plain[2:7] == checked[2:7]            # block, card line, separator, code, closing fence
    assert len(plain) == 7 and checked[7].startswith("-#")   # only the checked one has the footer
