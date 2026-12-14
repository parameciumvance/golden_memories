"""Task 3.1 / 3.3 驗證：真實起始卡池涵蓋度、卡圖關聯、預設牌組合法。"""

from __future__ import annotations

from golden.engine.cards import Card, card_db
from golden.engine.deck import (
    CANDIDATES_PER_ROUND, DECK_PAGES, MAX_ROUNDS, Deck, Page,
    list_decks, load_deck, validate_deck,
)
from golden.engine.engine import legal_picks, new_game, submit_pick


def _all_action_types(card):
    types = set()

    def walk(effs):
        for eff in effs:
            if eff.get("timing") == "set":
                types.add("set")
            for act in eff.get("do", []):
                types.add(act["type"])
                if "each" in act:
                    types.add(act["each"]["type"])
    walk(card.effects)
    return types


def test_at_least_20_cards():
    assert len(card_db()) >= 20


def test_covers_five_effect_categories():
    seen = set()
    for card in card_db().values():
        seen |= _all_action_types(card)
    # 攻擊力增減 / 心之力增減 / 直接傷害 / 盾 / SET
    assert "atk" in seen
    assert "heart" in seen
    assert ("directDamage" in seen) or ("atkDiffDamage" in seen)
    assert "shield" in seen
    assert "set" in seen


def test_preset_decks_exist_and_valid():
    names = list_decks()
    assert len(names) >= 2, f"至少兩套預設牌組，目前：{names}"
    for name in names:
        deck = load_deck(name)
        errs = validate_deck(deck)
        assert not errs, f"牌組 {name} 不合法：{errs}"


def test_decks_are_fixed_twelve_pages():
    for name in list_decks():
        deck = load_deck(name)
        assert len(deck.pages) == DECK_PAGES == 12, f"{name} 須固定 12 對頁"


def _vanilla_deck(name):
    def c(no):
        return Card(number=no, name_ja="v", color="red", atk=0, rarity="c",
                    exclusive=False, character=None, attribute=None, effect_ja="", effect_icon=None)
    page = Page(c("V-L"), c("V-R"))   # 左頁 L 卡、右頁 R 卡（卡號尾碼決定位置）
    return Deck(name, [page for _ in range(DECK_PAGES)])


def test_three_candidates_maintained_all_ten_rounds():
    """固定 12 對頁、依序抽：10 回合開始時都應有 3 個候選。用 0 攻牌組避免提早 KO。"""
    g = new_game(_vanilla_deck("a"), _vanilla_deck("b"), seed=3)
    seen_rounds = 0
    while g.phase != "over":
        seen_rounds += 1
        for actor in (0, 1):
            assert len(legal_picks(g, actor)) == CANDIDATES_PER_ROUND, \
                f"第 {g.round} 回合玩家 {actor} 候選應為 {CANDIDATES_PER_ROUND}"
        submit_pick(g, 0, legal_picks(g, 0)[0])
        submit_pick(g, 1, legal_picks(g, 1)[0])
    assert seen_rounds == MAX_ROUNDS == 10
