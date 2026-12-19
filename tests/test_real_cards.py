"""Task 4.8：為每張非香草真實卡寫「依日文效果文」的行為測試（直接驅動效果解讀器）。

以可觀察結果驗證（心之力/HP/攻擊力/盾/排程/SET），並覆蓋條件成立/不成立。
"""

from __future__ import annotations

import random

from golden.engine.cards import card_db
from golden.engine.effects import resolve_set, run_use_effect
from golden.engine.state import Game, PlayerState

DB = card_db()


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
    assert g.players[0].pending_round  # 次のラウンド中 相手の攻+20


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
    assert len(g.players[0].pending_round) == 30 // 3   # 攻3につき → 10 份排程
    assert g.players[0].current_atk == 30               # 本回合不變，是下一回合才加
    # 心之力高但攻擊力低時只排得出少少幾份（確認看的不是心）
    g2 = mkgame(heart=(12, 1), atk=(6, 0))
    run_card(g2, "01-038R")
    assert len(g2.players[0].pending_round) == 6 // 3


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
    assert g.players[0].pending_round       # 次ラウンドの攻+50 已排程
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
    assert g.players[0].current_atk == 25


def test_092R_set_on_big_hit():
    """SET：♡+20 心+1 當場生效，攻+15 排到下一回合；造成 40 以上攻擊傷害時發動。"""
    g = mkgame(hp=(100, 180))
    run_card(g, "01-092R")
    g.players[0].dmg_dealt_attack = 40
    resolve_set(g, 0)
    assert g.players[0].hp == 100 + 20       # ♡+20
    assert g.players[0].heart == 1 + 1       # 心+1
    assert g.players[0].pending_round        # 次のラウンド中 攻+15


def test_092R_set_not_fire_below_threshold():
    g = mkgame(hp=(100, 180))
    run_card(g, "01-092R")
    g.players[0].dmg_dealt_attack = 39
    resolve_set(g, 0)
    assert g.players[0].hp == 100 and g.players[0].heart == 1
    assert not g.players[0].pending_round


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
    assert len(g.players[0].pending_round) == 1


def test_180R_set_on_big_hit_taken():
    g = mkgame()
    run_card(g, "01-180R")
    g.players[0].dmg_taken_attack = 40
    resolve_set(g, 0)
    assert g.players[0].pending_round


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
from golden.engine.effects import apply_action


def _card(number, attribute=None, golden=False):
    return Card(number=number, name_ja=number, color="red", atk=0, rarity="r",
                exclusive=False, character=None, attribute=attribute, effect_ja="",
                effect_icon=None, effects=(), golden=golden)


def page_of(attribute):
    return Page(_card("x-L", attribute), _card("x-R", attribute))


def fire_pending_round(g, actor, page):
    """把排到本回合的動作跑掉，模擬 engine._apply_pending_round（開牌後、卡片效果前）。"""
    p = g.players[actor]
    p.current_page = page
    pend, p.pending_round = p.pending_round, []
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
    assert g.players[0].pending_round, f"{number} 沒排程"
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
    assert not g.players[0].pending_round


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
    assert len(g.players[0].pending_round) == 24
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
