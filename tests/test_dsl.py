"""效果 DSL 的表達力缺口：條件讀不到先後攻、排程帶不了條件、perN 的基數只能取自己。

三者看似無關，根因是同一個：取值與判定散成兩套。`round` 在條件裡認得、在 `perN` 裡認不得；
`cond` 只存在於「效果」那一層，排程佇列存的是裸動作所以帶不了條件；先後攻記在 `Game` 上，
而取值函式只拿得到某一方的 `PlayerState`。

補法是收斂成一個入口（`stat_value`）與一個動作包裝（`when`），而不是再多三個特判。
對應 TODO 1.8／1.9／1.12。
"""

from __future__ import annotations

import pytest

from golden.engine.cards import Card
from golden.engine.characters import Character
from golden.engine.deck import DECK_PAGES, Deck, Page
from golden.engine.effects import KNOWN_STATS, stat_value
from golden.engine.engine import legal_picks, new_game, submit_pick

TEST_CHAR = Character(id="t", name_ja="テスト", base_hp=200)


def card(number, atk=10, effects=(), attribute=None, golden=False):
    return Card(number=number, name_ja=number, color="red", atk=atk, rarity="r",
                exclusive=False, character=None, attribute=attribute, effect_ja="",
                effect_icon=None, effects=tuple(effects), golden=golden)


def deck(name, left, right, char=TEST_CHAR):
    return Deck(name, [Page(left, right)] * DECK_PAGES, char, ())


def vanilla(name, atk=10):
    return deck(name, card(f"{name}-L", atk), card(f"{name}-R", atk))


def pages_deck(name, pages):
    """頁數不足 DECK_PAGES 的，用最後一頁補滿。"""
    pages = list(pages)
    return Deck(name, pages + [pages[-1]] * (DECK_PAGES - len(pages)), TEST_CHAR, ())


def one_round(g, pick0=0, pick1=0):
    submit_pick(g, 0, legal_picks(g, 0)[pick0])
    submit_pick(g, 1, legal_picks(g, 1)[pick1])


def attacks(g, attacker=None):
    return [e for e in g.log if e["kind"] == "attack"
            and (attacker is None or e["attacker"] == attacker)]


# ---- 1.12 條件讀得到先攻／後攻 ----

FIRST_PLUS_8 = [{"timing": "onUse",
                 "cond": {"stat": "isFirst", "op": "==", "value": 1},
                 "do": [{"type": "atk", "op": "add", "value": 8, "of": "self"}]}]


@pytest.mark.parametrize("first", [0, 1])
def test_the_first_player_condition_fires_for_whoever_is_first_that_round(first):
    """【先攻のとき】SHALL 看本回合的先後攻，而不是玩家編號。

    雙方都帶同一張卡，所以唯一的差別就是誰先攻；參數化兩種先後攻，確認加成跟著換邊。
    """
    both = deck("both", card("b-L", 10, FIRST_PLUS_8), card("b-R", 10))
    g = new_game(both, both, seed=5)
    g.first = first
    one_round(g)
    by_actor = {e["attacker"]: e["atk"] for e in attacks(g)}
    assert by_actor[first] == 28            # 20 + 8
    assert by_actor[g.opponent(first)] == 20


@pytest.mark.parametrize("first", [0, 1])
def test_the_second_player_condition_is_the_exact_mirror(first):
    """【後攻のとき】＝ 同一個 stat 取 0，不需要第二個名字。"""
    second = [{"timing": "onUse",
               "cond": {"stat": "isFirst", "op": "==", "value": 0},
               "do": [{"type": "shield", "value": 13, "of": "self"}]}]
    both = deck("both", card("b-L", 10, second), card("b-R", 10))
    g = new_game(both, both, seed=5)
    g.first = first
    one_round(g)
    assert [e["shield"] for e in attacks(g) if e["attacker"] == first][0] == 13
    assert [e["shield"] for e in attacks(g) if e["attacker"] == g.opponent(first)][0] == 0


def test_the_buff_follows_the_swap_when_first_alternates():
    """先後攻每回合交替，所以同一張卡該在雙方之間來回生效，不是固定幫同一個人。"""
    both = deck("both", card("b-L", 10, FIRST_PLUS_8), card("b-R", 10))
    g = new_game(both, both, seed=5)
    g.first = 0
    got = []
    for _ in range(3):
        one_round(g)
        got.append({e["attacker"]: e["atk"] for e in attacks(g)[-2:]})
    assert [d[0] for d in got] == [28, 20, 28]
    assert [d[1] for d in got] == [20, 28, 20]


@pytest.mark.parametrize("first", [0, 1])
def test_the_condition_can_ask_about_the_opponent_instead(first):
    """of: opponent 時問的是「對手是不是先攻」——對局層級的 stat 也要吃得下 of。"""
    g = new_game(vanilla("a"), vanilla("b"), seed=5)
    g.first = first
    assert stat_value(g, 0, "isFirst", "self") == (1 if first == 0 else 0)
    assert stat_value(g, 0, "isFirst", "opponent") == (1 if first == 1 else 0)


def test_first_is_still_this_rounds_value_while_the_set_slot_resolves():
    """SET 於回合結束才發動，此時 game.first SHALL 仍是本回合的值。

    下一回合的先後攻在 _start_round 才交換，而 _start_round 排在 resolve_set 之後；
    這條把那個順序釘住——調換了就會讀到下一回合的先後攻，SET 條件靜默反過來。
    """
    set_if_first = [{"timing": "set",
                     "setCond": {"stat": "isFirst", "op": "==", "value": 1},
                     "do": [{"type": "directDamage", "value": 7, "of": "opponent"}]}]
    d = deck("s", card("s-L", 10, set_if_first), card("s-R", 10))
    g = new_game(d, vanilla("b"), seed=5)
    g.first = 0
    one_round(g)
    assert [e["kind"] for e in g.log].count("set_fired") == 1


# ---- 1.8 排程到下一回合的動作帶得了條件 ----

def schedule_when(attribute, value):
    """次のラウンド中 ○見開きの攻+X：排程一個 when，條件下回合才判。"""
    return [{"timing": "onUse", "do": [{"type": "scheduleNextRound", "do": [
        {"type": "when", "cond": {"stat": "pageAttribute", "has": attribute},
         "do": [{"type": "atk", "op": "add", "value": value, "of": "self"}]}]}]}]


def thunder_schedule_deck():
    """第 1 頁排程「下回合雷見開き攻+8」，第 2 頁是雷、第 3 頁不是。"""
    p1 = Page(card("s-L", 10, schedule_when("雷", 8)), card("s-R", 10))
    thunder = Page(card("t-L", 10, attribute="雷"), card("t-R", 10, attribute="雷"))
    other = Page(card("o-L", 10, attribute="重力"), card("o-R", 10, attribute="重力"))
    return pages_deck("sched", [p1, thunder, other])


@pytest.mark.parametrize("pick,want", [(0, 28), (1, 20)])
def test_a_scheduled_buff_tests_the_page_it_actually_lands_on(pick, want):
    """排程的加成 SHALL 在下一回合、對當時打出的那一頁判屬性。

    第 2 回合選雷見開き才 +8，選重力見開き就沒有——條件若在排程當下判（那時還沒選），
    兩種選擇會得到同一個結果。
    """
    g = new_game(thunder_schedule_deck(), vanilla("b"), seed=5)
    one_round(g)                                  # 第 1 回合：打出排程卡
    one_round(g, pick0=pick)                      # 第 2 回合：候選剩下雷頁與重力頁
    assert attacks(g, attacker=0)[1]["atk"] == want


def test_the_scheduled_buff_does_not_carry_into_the_round_after():
    """「次のラウンド中」SHALL 只有那一個回合——佇列取出即清空。"""
    g = new_game(thunder_schedule_deck(), vanilla("b"), seed=5)
    one_round(g)
    one_round(g, pick0=0)                         # 雷頁：+8
    one_round(g, pick0=0)                         # 又一次雷頁：這次不該再 +8
    got = [e["atk"] for e in attacks(g, attacker=0)]
    assert got[1] == 28 and got[2] == 20


def test_the_attribute_of_the_page_that_scheduled_it_is_irrelevant():
    """排程卡自己是什麼屬性不影響判定——01-039L 本身是信愛，加成對象卻是格闘見開き。"""
    p1 = Page(card("s-L", 10, schedule_when("格闘", 20), attribute="信愛"),
              card("s-R", 10, attribute="信愛"))
    fight = Page(card("f-L", 10, attribute="格闘"), card("f-R", 10, attribute="格闘"))
    g = new_game(pages_deck("x", [p1, fight]), vanilla("b"), seed=5)
    one_round(g)
    one_round(g, pick0=0)
    assert attacks(g, attacker=0)[1]["atk"] == 40          # 20 + 20


def test_a_when_with_a_false_condition_runs_nothing_at_all():
    """when 的 cond 不成立時 SHALL 一個動作都不跑，而不是跑一半。"""
    eff = [{"timing": "onUse", "do": [
        {"type": "when", "cond": {"stat": "heart", "op": ">=", "value": 99},
         "do": [{"type": "atk", "op": "add", "value": 5, "of": "self"},
                {"type": "shield", "value": 9, "of": "self"}]}]}]
    d = deck("w", card("w-L", 10, eff), card("w-R", 10))
    g = new_game(d, vanilla("b"), seed=5)
    one_round(g)
    hit = attacks(g, attacker=0)[0]
    assert hit["atk"] == 20
    assert [e["shield"] for e in attacks(g, attacker=1)][0] == 0


# ---- 1.9 perN 的基數：回合數、對手、牌組組成 ----

def test_per_n_can_count_the_current_round():
    """「現在のラウンド数1につき攻+4」。round 原本只有條件認得，perN 認不得。"""
    eff = [{"timing": "onUse", "do": [
        {"type": "perN", "stat": "round", "n": 1,
         "each": {"type": "atk", "op": "add", "value": 4, "of": "self"}}]}]
    d = deck("r", card("r-L", 10, eff), card("r-R", 10))
    g = new_game(d, vanilla("b"), seed=5)
    one_round(g)
    one_round(g)
    assert [e["atk"] for e in attacks(g, attacker=0)] == [24, 28]    # 20+4, 20+8


def test_round_means_the_same_thing_in_a_condition_and_as_a_base():
    """同一個 stat 名字在條件與 perN 基數 SHALL 給同一個值——先前是兩套取值才會不一致。"""
    g = new_game(vanilla("a"), vanilla("b"), seed=5)
    one_round(g)
    assert stat_value(g, 0, "round") == g.round
    assert "round" in KNOWN_STATS


def test_per_n_of_picks_whose_value_is_the_base_not_who_gets_hit():
    """perN 的 of ＝基數取誰的；打在誰身上由 each 自己的 of 決定。兩者獨立。

    這條把 01-079L「相手の心1につき盾+4」釘住：基數取對手、盾加自己。
    同一張卡先把**自己**的心之力墊高，雙方的心之力因此不同——不然取自己或取對手
    算出來同一個數，`of` 失效也測不出來（第一版就是這樣，變異測試才抓到）。
    第 N 回合：自己心 N+5、對手心 N → 盾 4N。
    """
    eff = [{"timing": "onUse", "do": [
        {"type": "heart", "op": "add", "value": 5, "of": "self"},
        {"type": "perN", "stat": "heart", "of": "opponent", "n": 1,
         "each": {"type": "shield", "value": 4, "of": "self"}}]}]
    d = deck("p", card("p-L", 10, eff), card("p-R", 10))
    g = new_game(d, vanilla("b"), seed=5)
    for _ in range(3):
        one_round(g)
    assert [e["shield"] for e in attacks(g, attacker=1)] == [4, 8, 12]


def test_per_n_can_take_the_base_and_the_target_from_the_opponent_at_once():
    """01-099L「相手の心1につき相手の攻-2」：基數與對象都是對手，兩個 of 各寫各的。

    同樣先墊高自己的心之力，好讓「基數取錯邊」看得出來（取自己是 6 → -12）。
    """
    eff = [{"timing": "onUse", "do": [
        {"type": "heart", "op": "add", "value": 5, "of": "self"},
        {"type": "perN", "stat": "heart", "of": "opponent", "n": 1,
         "each": {"type": "atk", "op": "add", "value": -2, "of": "opponent"}}]}]
    d = deck("p", card("p-L", 10, eff), card("p-R", 10))
    g = new_game(d, vanilla("b", atk=20), seed=5)
    one_round(g)                                   # 對手心之力 1 → 攻 -2
    assert attacks(g, attacker=1)[0]["atk"] == 38  # 40 - 2，取錯邊會是 28


@pytest.mark.parametrize("golden", [0, 5, 24])
def test_per_n_counts_the_golden_cards_actually_in_the_deck(golden):
    """「編成された金色メモリー1枚につき攻+1」SHALL 真的去數，不是寫死 24。

    本作全卡固定金色化所以現在恆為 24，但把 24 烤進資料的話，金色化一旦變成可選的
    就會靜默算錯。參數化三種牌組（全不金、5 張金、全金）確認它跟著資料走。
    """
    eff = [{"timing": "onUse", "do": [
        {"type": "perN", "stat": "goldenCards", "n": 1,
         "each": {"type": "atk", "op": "add", "value": 1, "of": "self"}}]}]
    pages = []
    for i in range(DECK_PAGES):
        left_gold = golden > i * 2
        right_gold = golden > i * 2 + 1
        left = card(f"g{i}-L", 10, eff if i == 0 else (), golden=left_gold)
        pages.append(Page(left, card(f"g{i}-R", 10, golden=right_gold)))
    d = Deck("gold", pages, TEST_CHAR, ())
    assert d.golden_cards == golden
    g = new_game(d, vanilla("b"), seed=5)
    one_round(g)
    # 金色化也會讓卡的有效攻擊力 +1，所以基準攻擊力隨 golden 變；只看加成的部分
    base = 20 + (1 if golden > 0 else 0) + (1 if golden > 1 else 0)
    assert attacks(g, attacker=0)[0]["atk"] == base + golden


def test_the_difference_base_still_works_and_ignores_of():
    """diff 是「お互いの○の差」，與 of 無關——改動基數取法時別把它弄壞。"""
    eff = [{"timing": "onUse", "do": [
        {"type": "perN", "stat": "hp", "diff": True, "n": 10,
         "each": {"type": "shield", "value": 1, "of": "self"}}]}]
    d = deck("d", card("d-L", 10, eff), card("d-R", 10))
    other = Deck("o", [Page(card("o-L", 10), card("o-R", 10))] * DECK_PAGES,
                 Character(id="o", name_ja="オ", base_hp=145), ())
    g = new_game(d, other, seed=5)
    one_round(g)
    assert [e["shield"] for e in attacks(g, attacker=1)][0] == 5   # 差 55 → 5


def test_an_unknown_stat_is_rejected_rather_than_silently_zero():
    g = new_game(vanilla("a"), vanilla("b"), seed=5)
    with pytest.raises(ValueError):
        stat_value(g, 0, "nonesuch")
