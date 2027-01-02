"""Task 4.8：為每張非香草真實卡寫「依日文效果文」的行為測試（直接驅動效果解讀器）。

以可觀察結果驗證（心之力/HP/攻擊力/盾/排程/SET），並覆蓋條件成立/不成立。
"""

from __future__ import annotations

import random

from golden.engine.cards import card_db
from golden.engine.characters import character_db
from golden.engine.deck import Deck, Page, is_consecutive
from golden.engine.effects import resolve_set, run_use_effect
from golden.engine.state import Game, PlayerState

DB = card_db()
CHAR = character_db()["gash"]


def mkgame(heart=(1, 1), hp=(180, 180), atk=(0, 0), seed=0, lucky0=False):
    p0 = PlayerState(name="p0", deck=None, hp=hp[0], heart=heart[0])
    p1 = PlayerState(name="p1", deck=None, hp=hp[1], heart=heart[1])
    p0.current_atk, p1.current_atk = atk
    p0.guarantee_lucky = lucky0
    g = Game(players=[p0, p1], rng=random.Random(seed))
    g.round = 1
    return g


def run_card(g, number, actor=0):
    for eff in DB[number].effects:
        run_use_effect(g, actor, eff)


def test_001L_heart_double_and_schedule_zero():
    g = mkgame(heart=(10, 1))
    run_card(g, "01-001L")
    assert g.players[0].heart == 20
    assert g.players[0].pending_start  # 次のラウンド開始時 心を0
    # 條件不成立：心9 不發動
    g2 = mkgame(heart=(9, 1))
    run_card(g2, "01-001L")
    assert g2.players[0].heart == 9


def test_002R_per_heart_atk():
    g = mkgame(heart=(10, 1), atk=(10, 0))
    run_card(g, "01-002R")
    assert g.players[0].current_atk == 10 + 3 * 10
    assert scheduled(g, 0)  # 次のラウンド中 相手の攻+20


def test_019L_cost_and_half_opponent_atk():
    g = mkgame(heart=(7, 1), atk=(0, 20))
    run_card(g, "01-019L")
    assert g.players[0].heart == 5          # 心-2 的代價
    assert g.players[1].current_atk == 10
    # 條件不成立 → 連代價都不付
    g2 = mkgame(heart=(6, 1), atk=(0, 20))
    run_card(g2, "01-019L")
    assert g2.players[0].heart == 6 and g2.players[1].current_atk == 20


def test_020R_atk_diff_direct_damage():
    g = mkgame(heart=(1, 1), atk=(30, 10), hp=(180, 180))
    run_card(g, "01-020R")
    assert g.players[1].hp == 180 - 20  # 攻差 20 直接傷害
    # 攻不高於對手 → 不發動
    g2 = mkgame(atk=(10, 30), hp=(180, 180))
    run_card(g2, "01-020R")
    assert g2.players[1].hp == 180


def test_020R_shield_minus_four_per_heart():
    """心1につき相手の盾-4：心 3 → 盾 -12，且盾不會變成負數。"""
    g = mkgame(heart=(3, 1), atk=(30, 10))
    g.players[1].shield = 20
    run_card(g, "01-020R")
    assert g.players[1].shield == 20 - 12
    # 盾不足以扣完 → 夾在 0，不得為負（否則攻擊傷害會超過攻擊力）
    g2 = mkgame(heart=(3, 1), atk=(30, 10))
    g2.players[1].shield = 5
    run_card(g2, "01-020R")
    assert g2.players[1].shield == 0
    # 條件不成立（攻不高於對手）→ 盾不動
    g3 = mkgame(heart=(3, 1), atk=(10, 30))
    g3.players[1].shield = 20
    run_card(g3, "01-020R")
    assert g3.players[1].shield == 20


def test_037L_atk_per_two_atk():
    """攻2につき攻+1：倍數取自結算前的攻擊力，不會自我疊加。"""
    g = mkgame(heart=(7, 1), atk=(8, 0))
    run_card(g, "01-037L")
    assert g.players[0].current_atk == 8 + 8 // 2
    assert g.players[0].heart == 7            # 心之力不動
    # 條件不成立 → 不發動
    g2 = mkgame(heart=(6, 1), atk=(8, 0))
    run_card(g2, "01-037L")
    assert g2.players[0].current_atk == 8


def test_038R_schedule_scaled_by_atk():
    """攻3につき 次のラウンド中 攻+1：倍數取自攻擊力而非心之力。"""
    g = mkgame(heart=(9, 1), atk=(30, 0))
    run_card(g, "01-038R")
    assert len(scheduled(g, 0)) == 30 // 3   # 攻3につき → 10 份排程
    assert g.players[0].current_atk == 30               # 本回合不變，是下一回合才加
    # 心之力高但攻擊力低時只排得出少少幾份（確認看的不是心）
    g2 = mkgame(heart=(12, 1), atk=(6, 0))
    run_card(g2, "01-038R")
    assert len(scheduled(g2, 0)) == 6 // 3


def test_055L_guarantee_lucky():
    g = mkgame(heart=(7, 1))
    run_card(g, "01-055L")
    assert g.players[0].guarantee_lucky is True


def test_056R_lucky_branch_when_guaranteed():
    g = mkgame(heart=(1, 1), hp=(180, 100), atk=(20, 0), lucky0=True)  # hp self>opp 且常幸運
    run_card(g, "01-056R")
    assert g.players[0].current_atk == 20 + 80   # 幸運：お互いの♡の差(80)1につき攻+1
    assert g.players[0].heart == 1               # 心之力不動


def test_056R_unlucky_branch_costs_hp():
    g = mkgame(heart=(1, 1), hp=(180, 100), atk=(20, 0), seed=0)
    # 不運時走自傷 30；用固定種子抓到不運的那一局
    for seed in range(8):
        g = mkgame(heart=(1, 1), hp=(180, 100), atk=(20, 0), seed=seed)
        run_card(g, "01-056R")
        if g.players[0].hp != 180:
            assert g.players[0].hp == 180 - 30 and g.players[0].current_atk == 20
            break
    else:
        raise AssertionError("8 個種子都沒抽到不運")


def test_056R_not_triggered_when_behind_on_hp():
    g = mkgame(heart=(1, 1), hp=(100, 180), atk=(20, 0), lucky0=True)
    run_card(g, "01-056R")
    assert g.players[0].current_atk == 20 and g.players[0].hp == 100


def test_073L_shield_per_heart_and_immunity():
    g = mkgame(heart=(7, 1))
    run_card(g, "01-073L")
    assert g.players[0].shield == 10 * 7
    assert g.players[0].immune_direct_le == 30


def test_074R_set_fires_when_low_damage_taken():
    g = mkgame()
    run_card(g, "01-074R")                 # 登錄 SET
    assert g.players[0].set_slot is not None
    g.players[0].dmg_taken_attack = 10     # <=15
    resolve_set(g, 0)
    assert scheduled(g, 0)       # 次ラウンドの攻+50 已排程
    assert g.players[0].set_slot is None


def test_074R_set_not_fire_when_high_damage():
    g = mkgame()
    run_card(g, "01-074R")
    g.players[0].dmg_taken_attack = 30      # >15 不發動
    resolve_set(g, 0)
    assert g.players[0].set_slot is not None


def test_091L_atk_equal_opponent():
    g = mkgame(atk=(0, 25))
    run_card(g, "01-091L")
    assert g.players[0].current_atk == 25      # 凍結不擋複製本身：複製排在前面


def test_091L_freezes_my_attack_for_the_rest_of_the_round():
    """「このラウンド中 自分の攻は変化しない」詮釋為全面凍結（design 決策 20）。

    對手的調降要擋，自己的加攻一樣要擋——原文沒寫「相手の効果で」，
    這是它與 01-164R 那種單向防護的分界。
    """
    g = mkgame(atk=(0, 25))
    run_card(g, "01-091L")
    apply_action(g, 1, {"type": "atk", "op": "add", "value": -10, "of": "opponent"})
    assert g.players[0].current_atk == 25
    apply_action(g, 0, {"type": "atk", "op": "add", "value": 10, "of": "self"})
    assert g.players[0].current_atk == 25
    assert len([e for e in g.log if e["kind"] == "atk_change_blocked"]) == 2


def test_091L_does_not_freeze_the_opponent():
    """凍結是 of: self。對手的攻擊力照樣能動。"""
    g = mkgame(atk=(0, 25))
    run_card(g, "01-091L")
    apply_action(g, 0, {"type": "atk", "op": "add", "value": -5, "of": "opponent"})
    assert g.players[1].current_atk == 20


def test_091L_a_frozen_change_is_not_recorded_as_a_cut():
    """被凍結擋下來的調降等於沒發生過，不該讓 01-162R 的 SET 發動。"""
    g = mkgame(atk=(0, 25))
    run_card(g, "01-091L")
    apply_action(g, 1, {"type": "atk", "op": "add", "value": -10, "of": "opponent"})
    assert stat_value(g, 0, "atkCutByOpponent") == 0


def test_092R_set_on_big_hit():
    """SET：♡+20 心+1 當場生效，攻+15 排到下一回合；造成 40 以上攻擊傷害時發動。"""
    g = mkgame(hp=(100, 180))
    run_card(g, "01-092R")
    g.players[0].dmg_dealt_attack = 40
    resolve_set(g, 0)
    assert g.players[0].hp == 100 + 20       # ♡+20
    assert g.players[0].heart == 1 + 1       # 心+1
    assert scheduled(g, 0)        # 次のラウンド中 攻+15


def test_092R_set_not_fire_below_threshold():
    g = mkgame(hp=(100, 180))
    run_card(g, "01-092R")
    g.players[0].dmg_dealt_attack = 39
    resolve_set(g, 0)
    assert g.players[0].hp == 100 and g.players[0].heart == 1
    assert not scheduled(g, 0)


def test_093L_both_heart_set_five():
    """お互いの心を5にする：歸 5 的是心之力，攻擊力不動。"""
    g = mkgame(hp=(50, 180), heart=(1, 12), atk=(30, 40))
    run_card(g, "01-093L")
    assert g.players[0].heart == 5 and g.players[1].heart == 5
    assert g.players[0].current_atk == 30 and g.players[1].current_atk == 40
    # ♡ 高於 50 → 不發動
    g2 = mkgame(hp=(51, 180), heart=(1, 12))
    run_card(g2, "01-093L")
    assert g2.players[0].heart == 1 and g2.players[1].heart == 12


def test_094R_damage_cap():
    g = mkgame(heart=(12, 1))
    run_card(g, "01-094R")
    assert g.players[0].damage_cap == 40


def test_088R_heal_when_prev_low_damage():
    g = mkgame(hp=(100, 180))
    g.players[0].prev_dmg_taken_attack = 10
    run_card(g, "01-088R")
    assert g.players[0].hp == 115


def test_137R_cost_and_debuff():
    g = mkgame(heart=(5, 5), atk=(0, 30))
    run_card(g, "01-137R")
    assert g.players[0].heart == 4
    assert g.players[1].current_atk == 20


def test_178R_cost_and_shield():
    g = mkgame(heart=(5, 5))
    run_card(g, "01-178R")
    assert g.players[0].heart == 3
    assert g.players[0].shield == 30


def test_179L_schedule_both_atk():
    g = mkgame()
    run_card(g, "01-179L")
    assert len(scheduled(g, 0)) == 1


def test_180R_set_on_big_hit_taken():
    g = mkgame()
    run_card(g, "01-180R")
    g.players[0].dmg_taken_attack = 40
    resolve_set(g, 0)
    assert scheduled(g, 0)


def test_140L_heart_both():
    g = mkgame(heart=(2, 2))
    run_card(g, "01-140L")
    assert g.players[0].heart == 3 and g.players[1].heart == 4


# ---- 效果 DSL 原語：perN 的「お互いの○の差」----

def _per_n_diff(stat, n=1):
    return {"type": "perN", "stat": stat, "diff": True, "n": n,
            "each": {"type": "atk", "op": "add", "value": 1, "of": "self"}}


def test_per_n_diff_uses_the_gap_between_both_players():
    """「お互いの○の差1につき」取雙方差額，且落後時也算得出來（取絕對值）。"""
    for hp, want in (((180, 100), 80), ((100, 180), 80), ((150, 150), 0)):
        g = mkgame(hp=hp, atk=(0, 0))
        run_use_effect(g, 0, {"timing": "onUse", "do": [_per_n_diff("hp")]})
        assert g.players[0].current_atk == want, f"hp={hp}"


def test_per_n_diff_divides_by_n():
    g = mkgame(hp=(180, 100), atk=(0, 0))
    run_use_effect(g, 0, {"timing": "onUse", "do": [_per_n_diff("hp", n=10)]})
    assert g.players[0].current_atk == 8            # 差 80，每 10 點 +1


def test_per_n_without_diff_still_uses_own_stat():
    g = mkgame(heart=(5, 9), atk=(0, 0))
    run_use_effect(g, 0, {"timing": "onUse", "do": [
        {"type": "perN", "stat": "heart", "n": 1,
         "each": {"type": "atk", "op": "add", "value": 1, "of": "self"}}]})
    assert g.players[0].current_atk == 5            # 自己的心，不是差額 4


# ================================================================================
# TODO 1.8／1.9／1.12 解封的 24 張（design 決策 14）。
# 這一批的動作全是引擎早就有的，所以測試盯的是**條件與基數有沒有讀對東西**：
# 排程的加成在下一回合對「當時那一頁」判屬性、perN 的基數取誰的、先後攻讀的是 Game.first。
# ================================================================================

import pytest

from golden.engine.cards import Card
from golden.engine.characters import Character
from golden.engine.deck import DECK_PAGES, Deck, Page
from golden.engine.effects import apply_action, stat_value


def _card(number, attribute=None, golden=False):
    return Card(number=number, name_ja=number, color="red", atk=0, rarity="r",
                exclusive=False, character=None, attribute=attribute, effect_ja="",
                effect_icon=None, effects=(), golden=golden)


def page_of(attribute):
    return Page(_card("x-L", attribute), _card("x-R", attribute))


def scheduled(g, actor):
    """排程佇列裡的動作，攤平成一個清單。

    佇列以**絕對回合數**為 key（見 PlayerState.pending_round），因為
    「ラウンド7の攻+10」要排到第 7 回合、不是下一回合。這些測試只在意「排了幾份、
    排了什麼」，不在意排到哪一回合，故攤平比對。
    """
    return [a for acts in g.players[actor].pending_round.values() for a in acts]


def fire_pending_round(g, actor, page):
    """把排程的動作跑掉，模擬 engine._apply_pending_round（開牌後、卡片效果前）。"""
    p = g.players[actor]
    p.current_page = page
    pend, p.pending_round = scheduled(g, actor), {}
    for act in pend:
        apply_action(g, actor, act)


def golden_deck(n_golden):
    """前 n_golden 張金色化、其餘不金的 12 頁牌組。"""
    pages = []
    for i in range(DECK_PAGES):
        pages.append(Page(_card(f"g{i}-L", golden=n_golden > i * 2),
                          _card(f"g{i}-R", golden=n_golden > i * 2 + 1)))
    return Deck("gold", pages, Character(id="t", name_ja="テスト", base_hp=100), ())


# ---- 1.8 次のラウンド中 ○見開きの攻+X ----

SCHEDULED = [
    ("01-017L", "雷", 8, None),
    ("01-035L", "重力", 5, None),
    ("01-039L", "格闘", 20, 5),
    ("01-040R", "格闘", 10, 5),
    ("01-047L", "格闘", 12, 3),
    ("01-048R", "格闘", 5, 3),
    ("01-051L", "格闘", 7, None),
    ("01-053L", "格闘", 10, None),
    ("01-057L", "幻惑", 15, 3),
]


@pytest.mark.parametrize("number,attribute,value,need_heart", SCHEDULED)
def test_scheduled_attribute_buff_only_pays_out_on_a_matching_page(
        number, attribute, value, need_heart):
    """排程的加成只在下一回合打出該屬性見開き時生效，打別的屬性就沒有。"""
    g = mkgame(heart=(10, 1), atk=(0, 0))
    run_card(g, number)
    assert scheduled(g, 0), f"{number} 沒排程"
    fire_pending_round(g, 0, page_of(attribute))
    assert g.players[0].current_atk == value

    g2 = mkgame(heart=(10, 1), atk=(0, 0))
    run_card(g2, number)
    fire_pending_round(g2, 0, page_of("斬撃"))
    assert g2.players[0].current_atk == 0


@pytest.mark.parametrize("number,attribute,value,need_heart",
                         [t for t in SCHEDULED if t[3]])
def test_scheduled_attribute_buff_needs_its_heart_at_use_time(
        number, attribute, value, need_heart):
    """【心N以上のとき】是**打出當下**判的，心不夠就連排程都不該發生。"""
    g = mkgame(heart=(need_heart - 1, 1), atk=(0, 0))
    run_card(g, number)
    assert not scheduled(g, 0)


def test_031L_self_damage_now_and_gravity_buff_next_round():
    """01-031L：自傷 5 是當下的代價，重力加成是下一回合的事——兩件事分開發生。"""
    g = mkgame(hp=(180, 180), heart=(1, 1), atk=(0, 0))
    run_card(g, "01-031L")
    assert g.players[0].hp == 175
    assert g.players[0].current_atk == 0            # 加成還沒到
    fire_pending_round(g, 0, page_of("重力"))
    assert g.players[0].current_atk == 10


# ---- 1.9 perN 的基數：回合數 ----

@pytest.mark.parametrize("number,per_round,unlucky_dmg,need_heart",
                         [("01-059L", 4, 20, 10), ("01-061L", 3, 12, 5)])
def test_round_count_scales_the_lucky_branch(number, per_round, unlucky_dmg, need_heart):
    for rnd in (1, 4, 7):
        g = mkgame(heart=(need_heart, 1), atk=(0, 0), lucky0=True)
        g.round = rnd
        run_card(g, number)
        assert g.players[0].current_atk == per_round * rnd, f"{number} R{rnd}"


@pytest.mark.parametrize("number,unlucky_dmg,need_heart",
                         [("01-059L", 20, 10), ("01-061L", 12, 5)])
def test_the_unlucky_branch_is_a_flat_self_hit(number, unlucky_dmg, need_heart):
    """不運側不隨回合數變——只有幸運側是「ラウンド数1につき」。"""
    g = mkgame(heart=(need_heart, 1), hp=(180, 180), atk=(0, 0), seed=1)
    g.round = 7
    g.players[0].guarantee_lucky = False
    run_card(g, number)
    # 不用 skip：種子擲到幸運就讓這條紅掉，換一顆種子，而不是靜悄悄地什麼都沒驗
    assert [e for e in g.log if e["kind"] == "luck"][0]["lucky"] is False, "換一顆種子"
    assert g.players[0].hp == 180 - unlucky_dmg


def test_102R_heals_per_round_on_the_lucky_branch():
    g = mkgame(heart=(3, 1), hp=(100, 180), atk=(0, 0), lucky0=True)
    g.round = 6
    run_card(g, "01-102R")
    assert g.players[0].hp == 112                    # ♡+2 × 6 回合


# ---- 1.9 perN 的基數：對手的數值 ----

def test_079L_takes_the_opponents_heart_and_shields_itself():
    """基數取對手、效果打自己——兩個 of 指的不是同一件事。"""
    g = mkgame(heart=(3, 7))
    run_card(g, "01-079L")
    assert g.players[0].shield == 28                 # 對手心 7 × 4
    assert g.players[1].shield == 0


def test_099L_takes_the_opponents_heart_and_hits_the_opponent():
    g = mkgame(heart=(8, 5), atk=(0, 30))
    run_card(g, "01-099L")
    assert g.players[1].current_atk == 20            # 30 − 5×2
    assert g.players[0].current_atk == 0


def test_099L_does_nothing_when_its_own_heart_is_short():
    g = mkgame(heart=(7, 5), atk=(0, 30))
    run_card(g, "01-099L")
    assert g.players[1].current_atk == 30


# ---- 1.9 perN 的基數：牌組裡金色化的卡 ----

@pytest.mark.parametrize("n_golden", [0, 5, 24])
def test_165R_scales_with_the_golden_cards_actually_in_the_deck(n_golden):
    g = mkgame(heart=(8, 1), atk=(0, 0))
    g.players[0].deck = golden_deck(n_golden)
    run_card(g, "01-165R")
    assert g.players[0].current_atk == n_golden      # 1枚につき攻+1


def test_166L_is_the_shield_half_of_the_same_pair():
    g = mkgame(heart=(8, 1))
    g.players[0].deck = golden_deck(24)
    run_card(g, "01-166L")
    assert g.players[0].shield == 24


def test_155L_counts_every_two_cards():
    """「2枚につき攻+1」＝ n=2，24 張金色化只加 12。"""
    g = mkgame(atk=(0, 0))
    g.players[0].deck = golden_deck(24)
    run_card(g, "01-155L")
    assert g.players[0].current_atk == 12


def test_095L_heals_two_per_golden_card_but_only_when_low():
    g = mkgame(hp=(70, 180))
    g.players[0].deck = golden_deck(24)
    run_card(g, "01-095L")
    assert g.players[0].hp == 70 + 48

    g2 = mkgame(hp=(76, 180))                        # ♡76 > 75，不發動
    g2.players[0].deck = golden_deck(24)
    run_card(g2, "01-095L")
    assert g2.players[0].hp == 76


def test_172L_schedules_one_point_per_golden_card_to_next_round():
    """加成排到下一回合，當下不動。each 沒有 value 可放大，故排了 24 個 +1。"""
    g = mkgame(heart=(8, 1), atk=(0, 0))
    g.players[0].deck = golden_deck(24)
    run_card(g, "01-172L")
    assert g.players[0].current_atk == 0
    assert len(scheduled(g, 0)) == 24
    fire_pending_round(g, 0, page_of(None))
    assert g.players[0].current_atk == 24


# ---- 1.12 先攻／後攻 ----

@pytest.mark.parametrize("number,threshold", [("01-107R", 40), ("01-118R", 20)])
def test_direct_damage_immunity_only_while_going_first(number, threshold):
    g = mkgame()
    g.first = 0
    run_card(g, number)
    assert g.players[0].immune_direct_le == threshold

    g2 = mkgame()
    g2.first = 1                                     # 自己是後攻
    run_card(g2, number)
    assert g2.players[0].immune_direct_le == 0


def test_142L_adds_attack_only_while_going_first():
    g = mkgame(atk=(10, 0))
    g.first = 0
    run_card(g, "01-142L")
    assert g.players[0].current_atk == 18

    g2 = mkgame(atk=(10, 0))
    g2.first = 1
    run_card(g2, "01-142L")
    assert g2.players[0].current_atk == 10


def test_143R_is_the_second_player_mirror():
    g = mkgame()
    g.first = 1                                      # 玩家 0 是後攻
    run_card(g, "01-143R")
    assert g.players[0].shield == 13

    g2 = mkgame()
    g2.first = 0
    run_card(g2, "01-143R")
    assert g2.players[0].shield == 0


# ================================================================================
# TODO 1.7／1.10〜1.21 解封的 28 張（design 決策 17〜19）。
# 這一批缺的多半是「引擎少記了一件事」——盾讀不到、先後攻動不了、攻擊力的來歷沒留底，
# 所以測試盯的是**那件事有沒有被記對**，以及條件不成立時不會發動。
# ================================================================================

def set_of(number):
    """取一張 SET 卡的那條效果（timing: set）。"""
    for eff in DB[number].effects:
        if eff.get("timing") == "set":
            return eff
    raise AssertionError(f"{number} 沒有 SET 效果")


# ---- 1.7 「ラウンドNの攻+X」排程到那一回合 ----

def test_005L_books_its_ten_attack_for_round_seven_not_for_now():
    """01-005L【心3以上のとき】ラウンド7の攻+10：條件當下判、加成第 7 回合才到。"""
    g = mkgame(heart=(3, 1), atk=(12, 0))
    run_card(g, "01-005L")
    assert g.players[0].current_atk == 12                 # 當下不加
    assert list(g.players[0].pending_round) == [7]
    assert g.players[0].pending_round[7] == [
        {"type": "atk", "op": "add", "value": 10, "of": "self"}]


def test_005L_does_nothing_below_three_hearts():
    g = mkgame(heart=(2, 1), atk=(12, 0))
    run_card(g, "01-005L")
    assert not g.players[0].pending_round


def test_006R_books_one_point_per_heart_held_when_it_was_played():
    """01-006R 心1につきラウンド7の攻+1：心之力在**打出的當下**換算。"""
    g = mkgame(heart=(5, 1), atk=(14, 0))
    run_card(g, "01-006R")
    assert len(g.players[0].pending_round[7]) == 5
    g.players[0].heart = 99                               # 之後心之力再變也不影響已排的份量
    assert len(g.players[0].pending_round[7]) == 5


def test_098R_fires_on_the_spot_when_round_seven_is_already_here():
    """01-098R【心8以上のとき】ラウンド7の攻+20：心8 最早就在第 7 回合，那時即為當下。"""
    g = mkgame(heart=(8, 1), atk=(8, 0))
    g.round = 7
    run_card(g, "01-098R")
    assert g.players[0].current_atk == 8 + 20
    assert not g.players[0].pending_round


def test_098R_misses_when_round_seven_has_already_gone_by():
    """第 7 回合過了才打出來就發不出來了——靜默吃掉會讓人以為生效，故留一筆紀錄。"""
    g = mkgame(heart=(9, 1), atk=(8, 0))
    g.round = 9
    run_card(g, "01-098R")
    assert g.players[0].current_atk == 8
    assert [e for e in g.log if e["kind"] == "schedule_missed"]


def test_104R_pays_twenty_now_and_books_fifteen_for_round_six():
    g = mkgame(hp=(180, 180), atk=(5, 0))
    run_card(g, "01-104R")
    assert g.players[0].hp == 160                         # 自分に直接ダメージ20
    assert g.players[0].pending_round[6] == [
        {"type": "atk", "op": "add", "value": 15, "of": "self"}]


# ---- 1.10 單回合的幸運状態 ----

def test_063L_grants_luck_for_one_round_only():
    """01-063L 次のラウンド中 幸運状態になる：下一回合保證幸運，再下一回合就沒了。"""
    g = mkgame(heart=(6, 1))
    run_card(g, "01-063L")
    p = g.players[0]
    assert not p.guarantee_lucky and not p.guarantee_lucky_round
    for act in p.pending_start:                            # 模擬下一回合開始
        apply_action(g, 0, act)
    assert p.guarantee_lucky_round and not p.guarantee_lucky
    p.reset_round_transient()                              # 再下一回合
    assert not p.guarantee_lucky_round


def test_round_scoped_luck_forces_the_lucky_branch():
    g = mkgame(heart=(6, 1))
    g.players[0].guarantee_lucky_round = True
    run_use_effect(g, 0, {"timing": "onUse", "do": [{"type": "luck",
        "lucky": [{"type": "heal", "value": 7, "of": "self"}],
        "unlucky": [{"type": "directDamage", "value": 7, "of": "self"}]}]})
    assert g.players[0].hp == 187
    assert [e for e in g.log if e["kind"] == "luck"][0]["forced"] is True


def test_101L_heals_five_and_books_next_round_luck():
    g = mkgame()
    run_card(g, "01-101L")
    assert g.players[0].hp == 185
    assert g.players[0].pending_start == [
        {"type": "guaranteeLucky", "scope": "round", "of": "self"}]


def test_an_unknown_lucky_scope_is_refused_rather_than_silently_meaning_battle():
    """scope 先前沒被讀，寫 round 也會靜默變整場——現在不認得的值要當場紅掉。"""
    g = mkgame()
    with pytest.raises(ValueError):
        apply_action(g, 0, {"type": "guaranteeLucky", "scope": "forever"})


# ---- 1.11 SET「N ラウンド経過」 ----

def test_068R_waits_one_full_round_before_it_fires():
    g = mkgame()
    g.round = 3
    run_card(g, "01-068R")
    assert g.players[0].set_slot.registered_round == 3
    resolve_set(g, 0)                                      # 登記當回合的結束：還不行
    assert g.players[0].set_slot is not None
    g.round = 4
    resolve_set(g, 0)
    assert g.players[0].set_slot is None
    assert g.players[0].pending_start == [
        {"type": "guaranteeLucky", "scope": "round", "of": "self"}]


def test_124R_fires_at_the_end_of_the_third_round_after_it_was_set():
    g = mkgame(heart=(1, 9))
    g.round = 2
    run_card(g, "01-124R")
    for r in (2, 3, 4):
        g.round = r
        resolve_set(g, 0)
        assert g.players[0].set_slot is not None, f"第 {r} 回合不該發動"
    g.round = 5                                            # 登記後第 3 個回合
    resolve_set(g, 0)
    assert g.players[0].set_slot is None
    assert g.players[1].heart == 7                         # 相手の心-2


def test_rounds_since_set_is_zero_when_there_is_no_set():
    """沒有 SET 時回 0，這樣「經過 N 回合」(N>=1) 不會意外成立。"""
    g = mkgame()
    g.round = 9
    assert stat_value(g, 0, "roundsSinceSet") == 0


# ---- 1.13 HP 變成一半 ----

def test_109L_halves_its_owner_hp_and_gives_two_hearts():
    g = mkgame(hp=(151, 180), heart=(4, 1))
    run_card(g, "01-109L")
    assert g.players[0].hp == 75                           # 無條件捨去
    assert g.players[0].heart == 6


def test_halving_hp_is_not_damage_so_direct_immunity_cannot_stop_it():
    """用 perN 湊成直接傷害的數字一樣，但會被免疫擋掉——那是另一件事（TODO 1.13）。"""
    g = mkgame(hp=(100, 180))
    g.players[0].immune_direct_le = 60
    run_card(g, "01-109L")
    assert g.players[0].hp == 50
    assert not [e for e in g.log if e["kind"] == "direct_immune"]


# ---- 1.14 盾 ----

def test_012R_turns_its_own_shield_into_direct_damage():
    g = mkgame(hp=(180, 180))
    g.players[0].shield = 14
    run_card(g, "01-012R")
    assert g.players[1].hp == 180 - 14


def test_012R_does_nothing_without_a_shield():
    g = mkgame(hp=(180, 180))
    run_card(g, "01-012R")
    assert g.players[1].hp == 180


def test_112R_only_strips_a_shield_that_is_actually_there():
    g = mkgame(atk=(0, 0))
    g.players[1].shield = 20
    run_card(g, "01-112R")
    assert g.players[1].shield == 5 and g.players[0].current_atk == 10
    g2 = mkgame(atk=(0, 0))
    run_card(g2, "01-112R")
    assert g2.players[1].shield == 0 and g2.players[0].current_atk == 0


@pytest.mark.parametrize("number, gate, damage", [("01-130R", 60, 30),
                                                  ("01-131L", 30, 20),
                                                  ("01-146R", 1, 20)])
def test_shield_gated_cards_read_the_opponent_shield(number, gate, damage):
    """【相手の盾がN以上のとき】：差一點就不發動，剛好到門檻就發動。"""
    g = mkgame(hp=(180, 180))
    g.players[1].shield = gate - 1
    run_card(g, number)
    assert g.players[1].hp == 180, f"{number} 不該發動"
    g2 = mkgame(hp=(180, 180))
    g2.players[1].shield = gate
    run_card(g2, number)
    assert g2.players[1].hp == 180 - damage


# ---- 1.15 封鎖回復 ----

def test_119L_stops_both_sides_healing_for_the_round():
    """01-119L お互いの♡は回復しない：連自己的回血一起封，那是這張卡的代價。"""
    g = mkgame(hp=(100, 100))
    g.first = 0
    run_card(g, "01-119L")
    apply_action(g, 0, {"type": "heal", "value": 30, "of": "both"})
    assert g.players[0].hp == 100 and g.players[1].hp == 100
    assert len([e for e in g.log if e["kind"] == "heal_blocked"]) == 2


def test_119L_does_nothing_when_it_is_played_second():
    g = mkgame(hp=(100, 100))
    g.first = 1
    run_card(g, "01-119L")
    apply_action(g, 0, {"type": "heal", "value": 30, "of": "both"})
    assert g.players[0].hp == 130 and g.players[1].hp == 130


def test_147L_blocks_only_the_opponent_healing():
    g = mkgame(hp=(100, 100))
    g.first = 0
    run_card(g, "01-147L")
    assert g.players[1].hp == 95                           # 相手に直接ダメージ5
    apply_action(g, 0, {"type": "heal", "value": 30, "of": "both"})
    assert g.players[0].hp == 130 and g.players[1].hp == 95


def test_the_heal_block_is_gone_next_round():
    g = mkgame(hp=(100, 100))
    g.first = 0
    run_card(g, "01-119L")
    for p in g.players:
        p.reset_round_transient()
    apply_action(g, 0, {"type": "heal", "value": 30, "of": "both"})
    assert g.players[0].hp == 130 and g.players[1].hp == 130


# ---- 1.15 同族：封鎖對手扣我的心之力 ----

def test_154L_keeps_the_opponent_from_draining_its_hearts():
    g = mkgame(heart=(6, 3), atk=(0, 0))
    g.first = 0
    run_card(g, "01-154L")
    apply_action(g, 1, {"type": "heart", "op": "add", "value": -4, "of": "opponent"})
    assert g.players[0].heart == 6
    assert [e for e in g.log if e["kind"] == "heart_down_blocked"]


def test_154L_books_one_attack_per_heart_for_next_round():
    g = mkgame(heart=(6, 3), atk=(0, 0))
    g.first = 0
    g.round = 2
    run_card(g, "01-154L")
    assert len(g.players[0].pending_round[3]) == 6


def test_the_heart_block_does_not_stop_me_paying_my_own_hearts():
    """「相手の効果で」＝只有別人動我才算；自己付代價降心照樣成立。"""
    g = mkgame(heart=(6, 3), atk=(0, 0))
    g.first = 0
    run_card(g, "01-154L")
    apply_action(g, 0, {"type": "heart", "op": "add", "value": -4, "of": "self"})
    assert g.players[0].heart == 2


# ---- 1.16 單回合的心之力增減 ----

def test_003L_lifts_its_hearts_for_this_round_only():
    g = mkgame(heart=(8, 1))
    run_card(g, "01-003L")
    assert stat_value(g, 0, "heart") == 13                 # 條件看得到
    assert g.players[0].heart == 8                         # 持久值沒動
    g.players[0].reset_round_transient()
    assert stat_value(g, 0, "heart") == 8


def test_003L_needs_eight_hearts():
    g = mkgame(heart=(7, 1))
    run_card(g, "01-003L")
    assert stat_value(g, 0, "heart") == 7


def test_122R_presses_the_opponent_hearts_down_for_the_round_then_lets_go():
    g = mkgame(heart=(1, 9))
    g.first = 0
    run_card(g, "01-122R")
    assert stat_value(g, 0, "heart", "opponent") == 7
    assert g.players[1].heart == 9
    g.players[1].reset_round_transient()
    assert stat_value(g, 0, "heart", "opponent") == 9


def test_122R_does_nothing_when_played_second():
    g = mkgame(heart=(1, 9))
    g.first = 1
    run_card(g, "01-122R")
    assert stat_value(g, 0, "heart", "opponent") == 9


# ---- 1.19 心之力的天花板 ----

def test_144R_caps_the_opponent_hearts_at_fifteen_for_the_round():
    g = mkgame(heart=(1, 22))
    g.first = 0
    run_card(g, "01-144R")
    assert stat_value(g, 0, "heart", "opponent") == 15
    assert g.players[1].heart == 22                        # 持久值不動
    g.players[1].reset_round_transient()
    assert stat_value(g, 0, "heart", "opponent") == 22     # 壓住的心之力原樣回來


def test_a_heart_cap_does_not_lift_hearts_that_are_already_below_it():
    g = mkgame(heart=(1, 9))
    g.first = 0
    run_card(g, "01-144R")
    assert stat_value(g, 0, "heart", "opponent") == 9


def test_two_heart_caps_keep_the_tighter_one():
    g = mkgame(heart=(1, 30))
    apply_action(g, 0, {"type": "heartCap", "value": 15, "of": "opponent"})
    apply_action(g, 0, {"type": "heartCap", "value": 8, "of": "opponent"})
    apply_action(g, 0, {"type": "heartCap", "value": 20, "of": "opponent"})
    assert stat_value(g, 0, "heart", "opponent") == 8


# ---- 1.17 破壞 SET ----

def _give_set(g, actor, source="x"):
    run_use_effect(g, actor, {"timing": "set", "setCond": None, "_source": source,
                              "do": [{"type": "heal", "value": 5, "of": "self"}]})


def test_133L_trades_its_own_set_to_take_out_the_other_one():
    """01-133L【SETがあるとき】：無指名＝自分（對照 01-174L 特地寫了「相手に」）。"""
    g = mkgame(hp=(100, 100))
    _give_set(g, 0)
    _give_set(g, 1)
    run_card(g, "01-133L")
    assert g.players[0].set_slot is None and g.players[1].set_slot is None
    assert g.players[0].hp == 110


def test_133L_does_nothing_when_only_the_opponent_has_a_set():
    g = mkgame(hp=(100, 100))
    _give_set(g, 1)
    run_card(g, "01-133L")
    assert g.players[1].set_slot is not None and g.players[0].hp == 100


def test_145R_pays_ten_of_its_own_hp_to_destroy_the_opponent_set():
    g = mkgame(hp=(100, 100))
    _give_set(g, 1)
    run_card(g, "01-145R")
    assert g.players[0].hp == 90 and g.players[1].set_slot is None


def test_174L_needs_the_opponent_to_have_a_set():
    g = mkgame(hp=(100, 100))
    run_card(g, "01-174L")
    assert g.players[1].hp == 100                          # 沒 SET 就整條不發動
    g2 = mkgame(hp=(100, 100))
    _give_set(g2, 1)
    run_card(g2, "01-174L")
    assert g2.players[1].set_slot is None and g2.players[1].hp == 90


def test_a_destroyed_set_never_fires():
    g = mkgame(hp=(100, 100))
    _give_set(g, 1, source="01-xxx")
    run_card(g, "01-145R")
    resolve_set(g, 1)
    assert g.players[1].hp == 100                          # 那 5 點回血沒發生
    assert [e for e in g.log if e["kind"] == "set_destroyed"]


# ---- 1.20 攻擊力被對手扣過 ----

def test_162R_fires_only_after_the_opponent_cut_my_attack():
    g = mkgame(atk=(20, 0))
    g.round = 2
    run_card(g, "01-162R")
    resolve_set(g, 0)
    assert g.players[0].set_slot is not None                # 沒被扣過，不發動
    apply_action(g, 1, {"type": "atk", "op": "add", "value": -5, "of": "opponent"})
    resolve_set(g, 0)
    assert g.players[0].set_slot is None
    assert g.players[0].pending_round[3] == [
        {"type": "atk", "op": "add", "value": 20, "of": "self"}]


def test_162R_is_not_fooled_by_my_own_cost():
    """自分の攻-X（自己付的代價）不是「相手の効果で攻が下がった」。"""
    g = mkgame(atk=(20, 0))
    run_card(g, "01-162R")
    apply_action(g, 0, {"type": "atk", "op": "add", "value": -5, "of": "self"})
    resolve_set(g, 0)
    assert g.players[0].set_slot is not None


def test_164R_adds_six_and_then_refuses_to_be_cut():
    g = mkgame(atk=(7, 0))
    g.first = 0
    run_card(g, "01-164R")
    assert g.players[0].current_atk == 13
    apply_action(g, 1, {"type": "atk", "op": "add", "value": -10, "of": "opponent"})
    assert g.players[0].current_atk == 13
    assert [e for e in g.log if e["kind"] == "atk_down_blocked"]


def test_164R_still_lets_the_opponent_raise_my_attack():
    """擋的是「下がる」，不是所有改動。"""
    g = mkgame(atk=(7, 0))
    g.first = 0
    run_card(g, "01-164R")
    apply_action(g, 1, {"type": "atk", "op": "add", "value": 4, "of": "opponent"})
    assert g.players[0].current_atk == 17


def test_a_blocked_cut_is_not_recorded_as_a_cut():
    """擋下來的扣攻等於沒發生過，不該讓 01-162R 的 SET 發動。"""
    g = mkgame(atk=(7, 0))
    g.first = 0
    run_card(g, "01-164R")
    apply_action(g, 1, {"type": "atk", "op": "add", "value": -10, "of": "opponent"})
    assert stat_value(g, 0, "atkCutByOpponent") == 0


# ---- 1.21 開牌當下的攻擊力 ----

def test_177L_only_pays_out_when_the_attack_dropped_below_its_opening_value():
    g = mkgame(atk=(30, 0))
    g.players[0].round_initial_atk = 30
    run_card(g, "01-177L")
    assert g.players[0].current_atk == 30                   # 沒低於初期值
    apply_action(g, 1, {"type": "atk", "op": "add", "value": -8, "of": "opponent"})
    run_card(g, "01-177L")
    assert g.players[0].current_atk == 22 + 15


def test_177L_does_not_care_who_lowered_it():
    """與 01-162R 不同：這張問的是「比開場低了嗎」，不問是誰弄低的。"""
    g = mkgame(atk=(30, 0))
    g.players[0].round_initial_atk = 30
    apply_action(g, 0, {"type": "atk", "op": "add", "value": -8, "of": "self"})
    run_card(g, "01-177L")
    assert g.players[0].current_atk == 22 + 15


def test_177L_reads_an_opening_value_that_still_includes_the_consecutive_bonus():
    """開牌當下的攻擊力 SHALL 含連號的 +2——這張卡讀的就是它，扣掉會改變它發不發動。

    釘這一條是因為**呈現**那邊另有一個「扣掉連號 +2」的基準：合計攻擊力的顏色拿它來
    比，好讓連號的一頁看得出來是加成過的（polish-battle-readout）。那個值只供畫面用，
    不能回流到引擎。若哪天有人把 round_initial_atk 也一起扣掉，下面這一場就會從
    「低於初期值、發動」變成「等於初期值、不發動」，差 15 點攻擊力。
    """
    from golden.engine.deck import CONSECUTIVE_BONUS
    from golden.engine.engine import legal_picks, new_game, submit_pick

    # 全卡池唯一一對「連號且兩張都沒有效果」的搭檔——沒有效果才量得到純粹的開牌值。
    a, b = DB["01-015L"], DB["01-016R"]
    assert is_consecutive(a.number, b.number)
    opening = a.effective_atk + b.effective_atk + CONSECUTIVE_BONUS
    # 對手那一副也挑沒有效果的卡：對手的效果會動到這一邊的攻擊力，就量不準了。
    g = new_game(Deck("consec", [Page(a, b)] * 12, CHAR),
                 Deck("plain", [Page(DB["01-045L"], DB["01-034R"])] * 12, CHAR), seed=8)
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    # 回合結束時 round_initial_atk 會歸零，所以向引擎自己留下的那一則事件要這個值。
    engine_opening = [e for e in g.log if e["kind"] == "reveal"][0]["base_atks"][0]
    assert engine_opening == opening, (
        f"開牌當下的攻擊力是 {engine_opening}，連號的 +{CONSECUTIVE_BONUS} 沒算進去")

    # 拿引擎記下的那個值重建局面，問 01-177L：攻擊力正好掉 CONSECUTIVE_BONUS 這麼多。
    # 初期值含 +2 時這算「低於初期值」、發動；扣掉就變成「等於初期值」、不發動。
    g2 = mkgame(atk=(engine_opening - CONSECUTIVE_BONUS, 0))
    g2.players[0].round_initial_atk = engine_opening
    run_card(g2, "01-177L")
    assert g2.players[0].current_atk == engine_opening - CONSECUTIVE_BONUS + 15, (
        "攻擊力只比開牌當下低了連號那 2 點，01-177L 仍應發動——"
        "沒發動就表示引擎讀的初期值被扣掉了連號加成")
