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
