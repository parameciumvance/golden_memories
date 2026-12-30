"""Task 4.x 驗證：引擎初始化/決定性、回合推進、效果結算順序、傷害/盾、SET、勝負。

用合成卡精確控制；不依賴真實卡池。驅動方式：每回合雙方都選 legal_picks()[0]。
"""

from __future__ import annotations

import pytest

from golden.engine.cards import Card
from golden.engine.characters import Character
from golden.engine.deck import Deck, Page
from golden.engine.engine import (IllegalCommand, legal_picks, new_game, submit_pick)
from golden.engine.state import GAME_OVER

# 測試用角色：基本 HP 100，與真實角色表解耦。
TEST_CHAR = Character(id="t", name_ja="テスト", base_hp=100)


def card(number, color="red", atk=10, effects=(), rarity="r"):
    """合成卡。刻意 golden=False，讓 atk 就是帳面數字（金色化本身另有測試）。"""
    return Card(number=number, name_ja=number, color=color, atk=atk, rarity=rarity,
                exclusive=False, character=None, attribute=None, effect_ja="", effect_icon=None,
                effects=tuple(effects), golden=False)


def page(left, right):
    return Page(left, right)


def deck(name, a_card, b_card, n=12):
    """n 個相同頁面的牌組（便於決定論驅動）。頁面左右同色。"""
    pages = [page(a_card, b_card) for _ in range(n)]
    return Deck(name, pages, TEST_CHAR)


def vanilla_deck(name, atk=10, color="red", n=12):
    return deck(name, card(name + "-L", color, atk), card(name + "-R", color, atk), n)


def play_out(game, max_iter=200):
    for _ in range(max_iter):
        if game.phase == GAME_OVER:
            break
        for actor in (0, 1):
            if game.phase == GAME_OVER:
                break
            if game.picks[actor] is None:
                cand = legal_picks(game, actor)
                submit_pick(game, actor, cand[0] if cand else None)
    return game


# ---- 4.1 init + determinism ----

def test_initial_state():
    g = new_game(vanilla_deck("a", atk=10), vanilla_deck("b", atk=10), seed=1)
    assert g.round == 1
    assert g.phase == "await_pick"
    assert all(p.heart == 1 for p in g.players)          # 第 1 回合開始 心+1
    assert all(p.hp == p.deck.base_hp for p in g.players)
    assert g.first in (0, 1)


def test_determinism_same_seed():
    g1 = play_out(new_game(vanilla_deck("a", 7), vanilla_deck("b", 9), seed=123))
    g2 = play_out(new_game(vanilla_deck("a", 7), vanilla_deck("b", 9), seed=123))
    assert g1.winner == g2.winner and g1.draw == g2.draw
    assert [p.hp for p in g1.players] == [p.hp for p in g2.players]
    assert g1.log == g2.log


# ---- 4.2 round progression ----

def test_heart_increments_and_first_alternates():
    # 0 攻互毆 → 不會提早結束，可觀察 10 回合
    g = new_game(vanilla_deck("a", 0), vanilla_deck("b", 0), seed=5)
    firsts = []
    hearts = []
    for _ in range(3):
        firsts.append(g.first)
        hearts.append(g.players[0].heart)
        for actor in (0, 1):
            submit_pick(game=g, actor=actor, page_index=legal_picks(g, actor)[0])
    assert hearts == [1, 2, 3]
    assert firsts[1] == 1 - firsts[0] and firsts[2] == firsts[0]  # 交替


# ---- 4.3 effects ----

def test_condition_gates_effect():
    # heart>=10 才 +攻；第1回合 heart=1 不發動
    eff = [{"timing": "onUse", "cond": {"stat": "heart", "op": ">=", "value": 10},
            "do": [{"type": "atk", "op": "add", "value": 100, "of": "self"}]}]
    d0 = Deck("x", [page(card("x-L", "red", 10, eff), card("x-R", "red", 10))] * 12, TEST_CHAR)
    g = new_game(d0, vanilla_deck("b", 10), seed=2)
    # 強制 p0 心之力不足：直接檢查第一回合 reveal 時 atk 未暴衝
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    reveal = [e for e in g.log if e["kind"] == "reveal"][0]
    assert reveal["atks"][0] == 20  # 10+10，效果未發動（+100 沒生效）


def test_shield_blocks_attack_and_clears():
    shield_eff = [{"timing": "onUse", "do": [{"type": "shield", "value": 8, "of": "self"}]}]
    d_def = Deck("def", [page(card("d-L", "red", 0, shield_eff), card("d-R", "red", 0))] * 12, TEST_CHAR)
    d_atk = vanilla_deck("atk", atk=10)  # 每頁 20 攻
    g = new_game(d_atk, d_def, seed=3)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    atk_events = [e for e in g.log if e["kind"] == "attack"]
    # 攻方(20) 對有 8 盾的守方 → 12 傷害
    hit_on_def = [e for e in atk_events if e["attacker"] == 0][0]
    assert hit_on_def["damage"] == 12
    # 盾回合結束清除：第 2 回合開始守方 shield==0
    assert g.players[1].shield == 0


def test_shield_applies_before_damage_cap():
    """盾先抵銷，傷害上限約束的是抵銷後的攻擊傷害：min(max(0, M-N), C)。

    攻 100、盾 20、上限 40 → 40（若順序反過來會是 20）。
    """
    guard = [{"timing": "onUse", "do": [{"type": "shield", "value": 20, "of": "self"},
                                        {"type": "damageCap", "value": 40, "of": "self"}]}]
    d_def = Deck("def", [page(card("d-L", "red", 0, guard), card("d-R", "red", 0))] * 12, TEST_CHAR)
    d_atk = vanilla_deck("atk", atk=50)          # 每頁 100 攻
    g = new_game(d_atk, d_def, seed=3)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][0]
    assert hit["atk"] == 100 and hit["shield"] == 20
    assert hit["damage"] == 40


@pytest.mark.parametrize("first,want_shield", [(0, 5), (1, 0)])
def test_shield_strip_depends_on_who_acts_first(first, want_shield):
    """削盾在「該方的效果步」執行，所以先後攻會改變結果。

    規格的結算順序是「先攻方效果全部 → 後攻方效果全部」。削盾方若為先攻，
    對手的盾此時還沒生成，這一削就落空；若為後攻，盾已在場才削得到。
    削到負數時一律夾 0，攻擊傷害因此不會超過攻擊力。
    """
    strip = [{"timing": "onUse", "do": [{"type": "shield", "op": "add", "value": -99,
                                         "of": "opponent"}]}]
    d_atk = Deck("atk", [page(card("a-L", "red", 10, strip), card("a-R", "red", 10))] * 12, TEST_CHAR)
    guard = [{"timing": "onUse", "do": [{"type": "shield", "value": 5, "of": "self"}]}]
    d_def = Deck("def", [page(card("d-L", "red", 0, guard), card("d-R", "red", 0))] * 12, TEST_CHAR)
    g = new_game(d_atk, d_def, seed=3)
    g.first = first                                   # 第 1 回合先後攻由 seed 決定，這裡固定
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][0]
    assert hit["atk"] == 20
    assert hit["shield"] == want_shield               # 盾絕不為負
    assert hit["damage"] == 20 - want_shield <= hit["atk"]


def test_shield_is_not_consumed_by_blocking():
    """教學1+：盾是「減少該回合相應數值的攻擊傷害」，回合結束才消失，不是被打掉。

    `attack` 事件在扣血之後才發出，所以事件裡的 shield 就是抵銷過後的盾值。
    """
    guard = [{"timing": "onUse", "do": [{"type": "shield", "value": 20, "of": "self"}]}]
    d_def = Deck("def", [page(card("d-L", "red", 0, guard), card("d-R", "red", 0))] * 12, TEST_CHAR)
    g = new_game(vanilla_deck("atk", atk=5), d_def, seed=3)   # 每頁 10 攻，打不穿 20 盾
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][0]
    assert hit["damage"] == 0
    assert hit["shield"] == 20, "抵銷攻擊不該消耗盾值"


def test_direct_damage_bypasses_shield():
    both = [{"timing": "onUse", "do": [{"type": "shield", "value": 50, "of": "self"},
                                       {"type": "directDamage", "value": 7, "of": "self"}]}]
    # 自己給自己 50 盾 + 對自己 7 直接傷害：直接傷害不被盾擋
    d = Deck("s", [page(card("s-L", "red", 0, both), card("s-R", "red", 0))] * 12, TEST_CHAR)
    g = new_game(d, vanilla_deck("b", 0), seed=4)
    hp0 = g.players[0].hp
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    assert g.players[0].hp == hp0 - 7


# ---- 4.5 SET ----

def test_set_delayed_then_fires_at_round_end():
    set_eff = [{"timing": "set", "setCond": None,
                "do": [{"type": "heart", "op": "add", "value": 10, "of": "self"}]}]
    d = Deck("set", [page(card("se-L", "red", 0, set_eff), card("se-R", "red", 0))] * 12, TEST_CHAR)
    g = new_game(d, vanilla_deck("b", 0), seed=6)
    h_before = g.players[0].heart
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    # 使用當回合 set 不立即發動；回合結束時 setCond(None→恆真) 發動 心+10
    fired = [e for e in g.log if e["kind"] == "set_fired"]
    assert fired, "SET 應於回合結束發動"
    # 新回合心之力 = (h_before 使用回合 +10) 再 +1
    assert g.players[0].heart >= h_before + 10


def test_set_override():
    set10 = {"timing": "set", "setCond": None, "do": [{"type": "heart", "op": "add", "value": 10, "of": "self"}]}
    set1 = {"timing": "set", "setCond": None, "do": [{"type": "heart", "op": "add", "value": 1, "of": "self"}]}
    # 一頁內兩張都登錄 SET：右卡覆蓋左卡，回合結束只發動 +1
    d = Deck("ov", [page(card("o-L", "red", 0, [set10]), card("o-R", "red", 0, [set1]))] * 12, TEST_CHAR)
    g = new_game(d, vanilla_deck("b", 0), seed=7)
    h0 = g.players[0].heart
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    # +1 覆蓋 +10：心之力增加 1（再 +1 進下一回合）
    assert g.players[0].heart == h0 + 1 + 1


@pytest.mark.parametrize("opponent_attribute,should_fire", [("格闘", True), ("雷", False)])
def test_a_set_condition_can_read_the_opponents_page(opponent_attribute, should_fire):
    """setCond 帶 `of: opponent` SHALL 看對手開的那一頁，不是自己的。

    第 1 彈有一整組「相手が○○見開きを使用したとき発動」的 SET 卡（01-150R、01-151R、
    01-152R），全靠這個讀法。SET 在雙方都開完牌之後才結算（engine._resolve_round 末尾），
    所以那時對手的 current_page 已經有值——這條測試把那個時序一起釘住。
    """
    trap = [{"timing": "set",
             "setCond": {"stat": "pageAttribute", "has": "格闘", "of": "opponent"},
             "do": [{"type": "directDamage", "value": 20, "of": "opponent"}]}]
    def attributed(number):
        c = card(number, "red", 0)
        return Card(number=c.number, name_ja=c.name_ja, color=c.color, atk=c.atk,
                    rarity=c.rarity, exclusive=False, character=None,
                    attribute=opponent_attribute, effect_ja="", effect_icon=None,
                    effects=(), golden=False)
    setter = Deck("set", [page(card("t-L", "red", 0, trap), card("t-R", "red", 0))] * 12, TEST_CHAR)
    victim = Deck("vic", [page(attributed("v-L"), attributed("v-R"))] * 12, TEST_CHAR)
    g = new_game(setter, victim, seed=11)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hits = [e for e in g.log if e["kind"] == "direct_damage" and e["target"] == 1]
    assert bool(hits) is should_fire, (
        f"對手開 {opponent_attribute} 見開き時，SET 應{'' if should_fire else '不'}發動：{hits}")


def test_attack_damage_counters_are_measured_after_the_shield():
    """原作教學圖定義「攻撃ダメージ＝被盾抵銷後，實際受到的傷害」。

    SET 條件裡的 dmgDealtAttack／dmgTakenAttack 讀的就是這個盾後數值，
    不是帳面攻擊力。攻 100、盾 20 → 兩邊都該記 80；用 == 80 才能把
    盾前(100)與盾後(80)區分開。
    """
    def watch(stat):
        return {"timing": "set",
                "setCond": {"stat": stat, "op": "==", "value": 80},
                "do": [{"type": "heart", "op": "add", "value": 10, "of": "self"}]}

    d_atk = Deck("atk", [page(card("a-L", "red", 50, [watch("dmgDealtAttack")]),
                              card("a-R", "red", 50))] * 12, TEST_CHAR)
    guard = [{"timing": "onUse", "do": [{"type": "shield", "value": 20, "of": "self"}]},
             watch("dmgTakenAttack")]
    d_def = Deck("def", [page(card("d-L", "red", 0, guard), card("d-R", "red", 0))] * 12, TEST_CHAR)

    g = new_game(d_atk, d_def, seed=3)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])

    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][0]
    assert (hit["atk"], hit["shield"], hit["damage"]) == (100, 20, 80)
    fired = {e["actor"] for e in g.log if e["kind"] == "set_fired"}
    assert fired == {0, 1}, "造成方與受擊方記的都該是盾抵銷後的 80"


# ---- 4.6 win conditions ----

def test_hp_zero_immediate_loss():
    # 巨攻 vs 0 攻：第一回合即秒殺
    g = new_game(vanilla_deck("big", atk=500), vanilla_deck("weak", atk=0), seed=8)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    assert g.phase == GAME_OVER
    assert g.winner is not None


def test_draw_after_ten_rounds():
    g = play_out(new_game(vanilla_deck("a", 0), vanilla_deck("b", 0), seed=9))
    assert g.phase == GAME_OVER
    assert g.round == 10
    assert g.draw is True and g.winner is None


# ---- 4.7 interface ----

def test_illegal_pick_rejected():
    g = new_game(vanilla_deck("a", 10), vanilla_deck("b", 10), seed=10)
    with pytest.raises(IllegalCommand):
        submit_pick(g, 0, 999)  # 非候選


# ---- 指定頁面（page_lock）----

def test_candidates_are_the_first_three_remaining_pages():
    """候選就是剩餘牌組的前 3 對頁；打出一頁後依序補 1 頁（不洗牌）。"""
    g = new_game(vanilla_deck("a", 0), vanilla_deck("b", 0), seed=3)
    assert legal_picks(g, 0) == [0, 1, 2]
    submit_pick(g, 0, 1)
    submit_pick(g, 1, legal_picks(g, 1)[0])
    assert legal_picks(g, 0) == [0, 2, 3]          # 被選走的 1 讓位給 3


def test_page_lock_has_no_runtime_effect():
    """指定頁面是組牌期的位置規則，執行期不再過濾候選（見 design 決策 10）。

    牌組合法時該頁本來就在指定回合進手牌，不需要引擎另外攔。
    """
    pages = [page(card("f-L"), card("f-R")) for _ in range(12)]
    locked = card("k-L")
    object.__setattr__(locked, "page_lock", "R7")
    pages[8] = page(locked, card("k-R"))           # 第 9 對頁 = 合法位置
    g = new_game(Deck("locked", pages, TEST_CHAR), vanilla_deck("b", 0), seed=3)
    # 第 7 回合才抽到（純粹因為位置），抽到後不會再被鎖走
    for rnd, want in ((6, False), (7, True), (8, True)):
        g.round = rnd
        g.players[0].pool = list(range(rnd - 1, 12))   # 模擬已依序打掉前 rnd-1 頁
        assert (8 in legal_picks(g, 0)) is want, f"第 {rnd} 回合"


def test_event_log_emitted():
    g = new_game(vanilla_deck("a", 10), vanilla_deck("b", 10), seed=11)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    kinds = {e["kind"] for e in g.log}
    assert {"round_start", "reveal", "attack"} <= kinds


@pytest.mark.parametrize("scheduler", [0, 1])
def test_a_scheduled_debuff_on_the_opponent_survives_their_reveal(scheduler):
    """排到下一回合的「相手の攻-X」SHALL 不因對手開牌而被抹掉。

    `_apply_pick` 把 current_atk 整個設成該頁的攻擊力。排程效果一度跟著 `_apply_pick`
    跑，於是玩家 0 的扣攻會在玩家 1 開牌前套用、接著被覆寫，而玩家 1 的不會——
    同一張卡的成敗取決於玩家編號，連先後攻都不是。01-013L 與 01-025L 都是這個寫法。
    """
    debuff = [{"timing": "onUse", "do": [
        {"type": "scheduleNextRound", "phase": "round",
         "do": [{"type": "atk", "op": "add", "value": -10, "of": "opponent"}]}]}]
    decks = [
        Deck(n, [page(card(f"{n}-L", "red", 0, debuff if i == scheduler else ()),
                      card(f"{n}-R", "red", 10))] * 12, TEST_CHAR)
        for i, n in enumerate(("a", "b"))
    ]
    g = new_game(decks[0], decks[1], seed=3)
    for _ in range(2):
        submit_pick(g, 0, legal_picks(g, 0)[0])
        submit_pick(g, 1, legal_picks(g, 1)[0])

    victim = 1 - scheduler
    atks = [e["atk"] for e in g.log if e["kind"] == "attack" and e["attacker"] == victim]
    # 見開き基礎 0+10＝10（合成卡 golden=False、卡號不連号）。
    # 第 1 回合還沒有人排程，第 2 回合應少 10。
    assert atks == [10, 0], f"排程者為玩家 {scheduler} 時扣攻失效：{atks}"


# ---- 先後攻的順序（TODO 1.18）：01-139R／01-173R 的 SET 動作 ----

def test_turn_order_alternates_every_round_by_default():
    g = new_game(vanilla_deck("a", atk=1), vanilla_deck("b", atk=1), seed=0)
    firsts = []
    for _ in range(4):
        firsts.append(g.first)
        for actor in (0, 1):
            submit_pick(g, actor, legal_picks(g, actor)[0])
    assert firsts == [firsts[0], 1 - firsts[0], firsts[0], 1 - firsts[0]]


def test_keep_turn_order_stops_exactly_one_swap():
    """「次のラウンド開始時 先攻後攻は入れ替わらない」只擋一次換邊，之後照常交替。"""
    keep = [{"timing": "onUse", "do": [{"type": "keepTurnOrder"}]}]
    d0 = deck("k", card("k-L", atk=1, effects=keep), card("k-R", atk=1))
    g = new_game(d0, vanilla_deck("b", atk=1), seed=0)
    first_r1 = g.first
    for actor in (0, 1):
        submit_pick(g, actor, legal_picks(g, actor)[0])
    assert g.round == 2 and g.first == first_r1            # 第 2 回合沒換邊
    assert [e for e in g.log if e["kind"] == "turn_order_kept"]
    for actor in (0, 1):                                   # 第 3 回合：旗標又立起來了（同一張卡）
        submit_pick(g, actor, legal_picks(g, actor)[0])
    assert g.first == first_r1


def test_without_the_flag_the_swap_happens_again():
    once = [{"timing": "onUse", "cond": {"stat": "round", "op": "==", "value": 1},
             "do": [{"type": "keepTurnOrder"}]}]
    d0 = deck("k", card("k-L", atk=1, effects=once), card("k-R", atk=1))
    g = new_game(d0, vanilla_deck("b", atk=1), seed=0)
    first_r1 = g.first
    for actor in (0, 1):
        submit_pick(g, actor, legal_picks(g, actor)[0])
    assert g.first == first_r1                             # 第 2 回合被擋住
    for actor in (0, 1):
        submit_pick(g, actor, legal_picks(g, actor)[0])
    assert g.first == 1 - first_r1                         # 第 3 回合照常換回來


def test_139R_keeps_the_order_only_after_a_big_hit():
    """SET 的條件是「25以上の攻撃ダメージを与えたとき」，所以打不夠痛就不生效。"""
    from golden.engine.cards import card_db
    set_eff = [e for e in card_db()["01-139R"].effects if e.get("timing") == "set"]
    for atk_value, kept in ((30, True), (10, False)):
        d0 = deck("s", card("s-L", atk=atk_value, effects=set_eff), card("s-R", atk=0))
        g = new_game(d0, vanilla_deck("b", atk=1), seed=0)
        first_r1 = g.first
        for actor in (0, 1):
            submit_pick(g, actor, legal_picks(g, actor)[0])
        assert (g.first == first_r1) is kept, f"攻{atk_value}"


def test_173R_keeps_the_order_when_it_out_damaged_the_opponent():
    """01-173R 的條件是「相手より多く攻撃ダメージを与えた」，比的是雙方本回合的輸出。"""
    from golden.engine.cards import card_db
    set_eff = [e for e in card_db()["01-173R"].effects if e.get("timing") == "set"]
    for mine, theirs, kept in ((30, 10, True), (10, 30, False), (10, 10, False)):
        d0 = deck("s", card("s-L", atk=mine, effects=set_eff), card("s-R", atk=0))
        g = new_game(d0, vanilla_deck("b", atk=theirs), seed=0)
        first_r1 = g.first
        for actor in (0, 1):
            submit_pick(g, actor, legal_picks(g, actor)[0])
        assert (g.first == first_r1) is kept, f"{mine} vs {theirs}"


def test_the_opening_attack_is_recorded_when_the_page_is_revealed():
    """開牌當下的攻擊力留底（供 01-177L 的「攻が初期値より低いとき」用），回合結束清掉。"""
    cut = [{"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": -4, "of": "self"}]}]
    d0 = deck("c", card("c-L", atk=12, effects=cut), card("c-R", atk=0))
    g = new_game(d0, vanilla_deck("b", atk=1), seed=0)
    for actor in (0, 1):
        submit_pick(g, actor, legal_picks(g, actor)[0])
    reveal = [e for e in g.log if e["kind"] == "reveal"][0]
    assert reveal["atks"][0] == 12                          # 開牌時 12
    # 回合跑完後進入下一回合，留底已清
    assert g.players[0].round_initial_atk == 0


def test_091L_freezing_costs_me_the_right_hand_page():
    """01-091L 的凍結在真實回合裡會吃掉同一見開き右頁的加攻（左頁先結算）。

    這是把後半句讀成「全面凍結」的代價，也是這個詮釋唯一看得見的地方：
    左頁複製對手整副見開きの 50 攻（25+25）並凍結，右頁的攻+10 就落空，打出去的仍是 50。
    """
    from golden.engine.cards import card_db
    up = [{"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": 10, "of": "self"}]}]
    d0 = deck("y", card("y-L", atk=0, effects=card_db()["01-091L"].effects),
              card("y-R", atk=0, effects=up))
    g = new_game(d0, vanilla_deck("b", atk=25), seed=0)
    for actor in (0, 1):
        submit_pick(g, actor, legal_picks(g, actor)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][0]
    assert hit["atk"] == 50
    assert [e for e in g.log if e["kind"] == "atk_change_blocked"]
    assert g.players[0].no_atk_change is False      # 回合結束解凍


def test_177L_reads_the_opening_attack_that_the_engine_recorded():
    """01-177L 要的留底是**引擎在開牌時寫的**，不是測試自己塞的。

    一頁 20 攻：左卡自減 8（代價）→ 12，右卡【攻が初期値より低いとき】攻+15 → 27。
    引擎若沒在 _apply_pick 記下 20，右卡就比不出「低於初期值」，傷害會停在 12。
    """
    from golden.engine.cards import card_db
    cut = [{"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": -8, "of": "self"}]}]
    d0 = deck("i", card("i-L", atk=20, effects=cut),
              card("i-R", atk=0, effects=card_db()["01-177L"].effects))
    g = new_game(d0, vanilla_deck("b", atk=0), seed=0)
    for actor in (0, 1):
        submit_pick(g, actor, legal_picks(g, actor)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][0]
    assert hit["atk"] == 20 - 8 + 15


def test_hp_never_shows_below_zero():
    """致命一擊後 HP SHALL 停在 0，不往下走。

    HP 低於 0 在規則裡沒有意義，而且它會跟著事件的 `hps` 盤面一路出現在對戰紀錄上
    ——只擋畫面擋不住。
    """
    g = new_game(vanilla_deck("big", atk=500), vanilla_deck("weak", atk=0), seed=8)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    assert g.phase == GAME_OVER
    assert min(p.hp for p in g.players) == 0, [p.hp for p in g.players]
    assert all(min(e["hps"]) >= 0 for e in g.log), "事件盤面裡出現負 HP"


def test_hp_never_shows_below_zero_from_direct_damage():
    """直接傷害走的是另一條路（不經盾、不經攻擊結算），同樣要夾。"""
    nuke = card("nuke-L", atk=0, effects=[
        {"timing": "onUse", "do": [{"type": "directDamage", "value": 999, "of": "opponent"}]}])
    g = new_game(deck("nuke", nuke, card("nuke-R", atk=0), 12),
                 vanilla_deck("weak", atk=0), seed=8)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    assert g.players[1].hp == 0
    assert all(min(e["hps"]) >= 0 for e in g.log)


def test_lethal_damage_still_counts_in_full_for_effect_conditions():
    """夾的是 HP，不是傷害值：「受到 N 以上的攻擊傷害時」在致命一擊上仍須成立。"""
    g = new_game(vanilla_deck("big", atk=500), vanilla_deck("weak", atk=0), seed=8)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hit = g.players[1] if g.players[1].hp == 0 else g.players[0]
    assert hit.hp == 0
    assert hit.dmg_taken_attack == 1000, "名目傷害被夾成剩餘 HP 了"   # 見開き左右各 500


# ---------- 事件快照帶基準攻擊力 ----------

def test_every_event_carries_the_attack_the_page_opened_with():
    """事件快照 SHALL 同時帶當前攻擊力與開牌時的基準（`battle-api`〈事件自帶盤面快照〉）。

    讀取方要能判斷「這一頁的攻擊力是被調高還是調低」。只給 atks 的話，讀取方得自己
    記住開牌那一則事件的值——那是一份得跟著事件順序維護的狀態，而重連的客戶端
    根本沒有那一則事件可記。
    """
    buff = card("buff-L", atk=10, effects=[
        {"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": 7, "of": "self"}]}])
    g = new_game(deck("buff", buff, card("buff-R", atk=10), 12),
                 vanilla_deck("plain", atk=10), seed=8)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])

    assert all("base_atks" in e for e in g.log), "有事件沒帶基準攻擊力"

    start = [e for e in g.log if e["kind"] == "round_start"][0]
    assert start["atks"] == start["base_atks"] == [0, 0], \
        "尚未開牌時基準與當前應同為歸零後的值，不該另立特例"

    reveal = [e for e in g.log if e["kind"] == "reveal"][0]
    assert reveal["base_atks"][0] == reveal["atks"][0] == 20, "開牌當下兩者應相同"

    after = [e for e in g.log if e["kind"] == "effect_applied"][-1]
    assert after["base_atks"][0] == 20, "基準不該被效果改動"
    assert after["atks"][0] == 27, "當前攻擊力應已被效果調高"
    assert after["atks"][0] > after["base_atks"][0], \
        "讀取方要能只看這一則事件就判定攻擊力被調高"


def test_the_baseline_attack_includes_the_consecutive_bonus():
    """基準 SHALL 是「這一頁本來就該有的攻擊力」，含金色化與連號——否則連號頁一開牌
    就會被讀成「攻擊力被調高了」。"""
    from golden.engine.deck import CONSECUTIVE_BONUS
    a = card("01-001L", atk=10)
    b = card("01-002R", atk=10)   # 連號
    g = new_game(deck("consec", a, b, 12), vanilla_deck("plain", atk=10), seed=8)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    reveal = [e for e in g.log if e["kind"] == "reveal"][0]
    assert reveal["base_atks"][0] == 20 + CONSECUTIVE_BONUS, \
        "連號加成應已算進基準，否則開牌本身會被讀成攻擊力變化"
    assert reveal["atks"][0] == reveal["base_atks"][0]
