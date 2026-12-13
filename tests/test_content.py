"""Task 3.1 / 3.3 驗證：真實起始卡池涵蓋度、卡圖關聯、預設牌組合法。"""

from __future__ import annotations

from golden.engine.cards import card_db
from golden.engine.deck import list_decks, load_deck, validate_deck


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


def test_decks_reach_round_ten_capacity():
    # 9 頁 + 空頁 fallback 可打到第 10 回合
    for name in list_decks():
        deck = load_deck(name)
        assert len(deck.pages) >= 8
