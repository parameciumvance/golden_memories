"""Task 5.1 / 5.2：AI 合法且非純隨機選牌；對 AI 可跑完整場。"""

from __future__ import annotations

from golden.engine.cards import Card
from golden.engine.characters import Character
from golden.engine.deck import Deck, Page, load_deck
from golden.engine.engine import legal_picks, new_game, submit_pick
from golden.engine.state import GAME_OVER
import pytest

from golden import npc
from golden.npc import decide, take_turn

TEST_CHAR = Character(id="t", name_ja="テスト", base_hp=100)


def _card(number, atk, effects=()):
    return Card(number=number, name_ja=number, color="red", atk=atk, rarity="r",
                exclusive=False, character=None, attribute=None, effect_ja="", effect_icon=None,
                effects=tuple(effects))


def test_decide_returns_legal():
    g = new_game(load_deck("gash"), load_deck("tio"), seed=1)
    idx = decide(g, 0)
    assert idx in legal_picks(g, 0)


def test_decide_prefers_beneficial_effect_over_vanilla():
    # 候選：一個純攻10頁，一個攻10且心之力足以發動 攻+100 的頁 → AI 應選後者
    buff = [{"timing": "onUse", "cond": {"stat": "heart", "op": ">=", "value": 1},
             "do": [{"type": "atk", "op": "add", "value": 100, "of": "self"}]}]
    strong = Page(_card("S-L", 10, buff), _card("S-R", 10))
    plain = Page(_card("P-L", 10), _card("P-R", 10))
    # 牌組前三頁即候選（pool 洗牌，但兩頁都在前面時 AI 會比較分數）
    deck = Deck("t", [strong, plain] * 6, TEST_CHAR)
    g = new_game(deck, Deck("o", [plain] * 12, TEST_CHAR), seed=0)
    chosen = decide(g, 0)
    assert g.players[0].deck.pages[chosen] is strong or \
        g.players[0].deck.pages[chosen].effects  # 選到帶有利效果的頁


def test_full_match_vs_ai_completes():
    for seed in range(8):
        g = new_game(load_deck("gash"), load_deck("tio"), seed=seed)
        guard = 0
        while g.phase != GAME_OVER and guard < 500:
            # 玩家側也用簡單策略（選第一個候選），AI 用 npc
            if g.picks[0] is None:
                c = legal_picks(g, 0)
                submit_pick(g, 0, c[0] if c else None)
            if g.phase != GAME_OVER and g.picks[1] is None:
                take_turn(g, 1)
            guard += 1
        assert g.phase == GAME_OVER
        assert g.winner in (0, 1) or g.draw
        assert 1 <= g.round <= 10


def test_ai_scores_the_attack_the_engine_will_actually_use():
    """AI 眼中的攻擊力＝引擎實際會用的值（含角色能力對該頁的長期修正）。

    不然對手的「相手の手札・山札の攻-1」或自己的「手札の雷見開きの攻+5」這類能力一上，
    AI 就會照一組不存在的數字做決策。
    """
    from golden.engine.effects import apply_action
    from golden.engine.engine import page_atk_for

    g = new_game(load_deck("gash"), load_deck("tio"), seed=5)
    # 給自己前 3 頁（手札）一個大到足以翻動排序的加值（ガッシュ 的能力本來就已給雷頁 +2）
    apply_action(g, 0, {"type": "pageAtk", "scope": "hand", "attribute": None, "value": 40})
    mods = g.players[0].page_atk_mod
    for idx in legal_picks(g, 0):
        page = g.players[0].deck.pages[idx]
        assert page_atk_for(g, 0, idx) == page.base_atk + mods[idx]
        # 帶 index 的評分比「只看 base_atk」高出的，正好是引擎會計入的那份修正
        delta = npc._page_score(g, 0, page, idx) - npc._page_score(g, 0, page)
        assert delta == pytest.approx(mods[idx])


def test_ai_picks_the_page_that_the_modifier_made_strongest():
    from golden.engine.effects import apply_action
    g = new_game(load_deck("gash"), load_deck("tio"), seed=5)
    weakest = min(legal_picks(g, 0), key=lambda i: g.players[0].deck.pages[i].base_atk)
    assert npc.decide(g, 0) != weakest
    apply_action(g, 0, {"type": "pageAtk", "scope": "both", "attribute": None,
                        "value": 0})          # 其餘頁不動
    g.players[0].page_atk_mod[weakest] = 200   # 只把最弱那頁灌大
    assert npc.decide(g, 0) == weakest
