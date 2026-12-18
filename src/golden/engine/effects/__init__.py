"""效果 DSL 解讀器。

效果（effect）= dict：
  {"timing": "onUse"|"set", "cond": <cond|null>, "do": [<action>...], "setCond": <cond|null>}
  - onUse：cond 滿足時立即依序執行 do（左→右由頁面/引擎決定）。
  - set：把 {do, setCond} 登錄到 SET 格，滿足 setCond 的回合結束才發動，覆蓋舊的。

條件（cond）= dict：
  {"stat":"heart","op":">=","value":10[,"of":"self"]}
  {"stat":"hp","cmp":"self_gt_opp"}            # 相手より♡が多いとき
  {"stat":"hp","op":"<=","value":50,"of":"self"}
  {"stat":"atk","cmp":"self_gt_opp"}           # 相手より攻が高いとき
SET 條件另有：{"stat":"dmgTakenAttack","op":"<=","value":15}、{"stat":"dmgDealtAttack","op":">=","value":40}

動作（action）= dict，型別見下方 _ACTIONS。of ∈ {self,opponent,both}（預設 self）。
  perN 預設以 actor 自己的 stat 計算倍數；加 "diff": true 則改用雙方該 stat 的差額
  （絕對值），對應「お互いの♡の差1につき」這類寫法。
權威來源為日文效果文；無法 1:1 對應時取可結算詮釋並於卡片 notes / design 記錄（見 AGENTS 風格）。
"""

from __future__ import annotations

import operator

from ..state import Game, PlayerState, SetSlot

_OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt,
        "<": operator.lt, "==": operator.eq}


def _targets(game: Game, actor: int, of: str) -> list[int]:
    if of == "opponent":
        return [game.opponent(actor)]
    if of == "both":
        return [actor, game.opponent(actor)]
    return [actor]


def _stat_value(p: PlayerState, stat: str) -> int:
    if stat == "heart":
        return p.heart
    if stat == "hp":
        return p.hp
    if stat == "atk":
        return p.current_atk
    if stat == "dmgTakenAttack":
        return p.dmg_taken_attack
    if stat == "dmgDealtAttack":
        return p.dmg_dealt_attack
    if stat == "prevDmgTakenAttack":
        return p.prev_dmg_taken_attack
    raise ValueError(f"未知 stat: {stat}")


def eval_cond(cond: dict | None, game: Game, actor: int) -> bool:
    if not cond:
        return True
    of = cond.get("of", "self")
    idx = _targets(game, actor, of)[0]
    p = game.players[idx]
    stat = cond["stat"]
    cmp = cond.get("cmp")
    if cmp == "self_gt_opp":
        opp = game.players[game.opponent(idx)]
        return _stat_value(p, stat) > _stat_value(opp, stat)
    if cmp == "self_lt_opp":
        opp = game.players[game.opponent(idx)]
        return _stat_value(p, stat) < _stat_value(opp, stat)
    op = _OPS[cond["op"]]
    return op(_stat_value(p, stat), cond["value"])


# ---- actions ----

def _act_heart(game, actor, a):
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        op = a["op"]
        if op == "add":
            p.heart += a["value"]
        elif op == "mul":
            p.heart *= a["value"]
        elif op == "set":
            p.heart = a["value"]
        p.heart = max(0, p.heart)


def _act_atk(game, actor, a):
    op = a["op"]
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        if op == "add":
            p.current_atk += a["value"]
        elif op == "mul":
            p.current_atk *= a["value"]
        elif op == "half":
            p.current_atk //= 2
        elif op == "set":
            p.current_atk = a["value"]
        elif op == "setEqualOpponent":
            p.current_atk = game.players[game.opponent(i)].current_atk
        p.current_atk = max(0, p.current_atk)


def _act_direct(game, actor, a):
    for i in _targets(game, actor, a.get("of", "opponent")):
        p = game.players[i]
        value = a["value"]
        if value <= p.immune_direct_le:
            game.emit("direct_immune", target=i, value=value)
            continue
        p.hp -= value
        game.emit("direct_damage", target=i, value=value, hp=p.hp)


def _act_shield(game, actor, a):
    """盾增減。value 可為負（如「相手の盾-4」）；盾不得為負，否則 _do_attack 的
    max(0, atk - shield) 會讓傷害反而超過攻擊力。"""
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        p.shield = max(0, p.shield + a["value"])


def _act_heal(game, actor, a):
    for i in _targets(game, actor, a.get("of", "self")):
        game.players[i].hp += a["value"]
        game.emit("heal", target=i, value=a["value"], hp=game.players[i].hp)


def _act_damage_cap(game, actor, a):
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        p.damage_cap = a["value"] if p.damage_cap is None else min(p.damage_cap, a["value"])


def _act_immune_direct_le(game, actor, a):
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        p.immune_direct_le = max(p.immune_direct_le, a["value"])


def _act_guarantee_lucky(game, actor, a):
    for i in _targets(game, actor, a.get("of", "self")):
        game.players[i].guarantee_lucky = True


def _act_atk_diff_damage(game, actor, a):
    """自分の攻が相手を上回っている分、相手に直接ダメージ（直接傷害，無視盾）。"""
    for i in _targets(game, actor, a.get("of", "opponent")):
        target = game.players[i]
        diff = max(0, game.players[actor].current_atk - target.current_atk)
        if diff <= 0:
            continue
        if diff <= target.immune_direct_le:
            game.emit("direct_immune", target=i, value=diff)
            continue
        target.hp -= diff
        game.emit("direct_damage", target=i, value=diff, hp=target.hp, kind2="atkdiff")


def _act_per_n(game, actor, a):
    """心/攻 N につき … ：以 actor 的 stat 計算倍數。

    `diff: true` 則改用「お互いの○の差」——雙方該 stat 的差額（取絕對值，如 01-056R 的
    「お互いの♡の差1につき」）。
    each 有 value → 放大 value；each 無 value（如 scheduleNextRound）→ 重複套用 scale 次。
    """
    stat = a.get("stat", "heart")
    n = a.get("n", 1)
    me = game.players[actor]
    if a.get("diff"):
        opp = game.players[game.opponent(actor)]
        base = abs(_stat_value(me, stat) - _stat_value(opp, stat))
    else:
        base = _stat_value(me, stat)
    scale = base // n
    if scale <= 0:
        return
    each = a["each"]
    if "value" in each:
        apply_action(game, actor, {**each, "value": each["value"] * scale})
    else:
        for _ in range(scale):
            apply_action(game, actor, each)


def _act_schedule(game, actor, a):
    phase = a.get("phase", "round")
    target_list = _targets(game, actor, a.get("of", "self"))
    # scheduleNextRound 的 do 以「原動作」保存，於下一回合對同一 actor 施放；
    # of 保留在內層 action 上，故這裡只決定由誰的 pending 佇列承載（預設 actor）。
    bucket = "pending_start" if phase == "start" else "pending_round"
    for act in a["do"]:
        getattr(game.players[actor], bucket).append(act)
    _ = target_list


def _act_luck(game, actor, a):
    p = game.players[actor]
    lucky = p.guarantee_lucky or bool(game.rng.getrandbits(1))
    game.emit("luck", actor=actor, lucky=lucky, forced=p.guarantee_lucky)
    for act in (a["lucky"] if lucky else a["unlucky"]):
        apply_action(game, actor, act)


_ACTIONS = {
    "heart": _act_heart,
    "atk": _act_atk,
    "directDamage": _act_direct,
    "atkDiffDamage": _act_atk_diff_damage,
    "shield": _act_shield,
    "heal": _act_heal,
    "damageCap": _act_damage_cap,
    "immuneDirectLE": _act_immune_direct_le,
    "guaranteeLucky": _act_guarantee_lucky,
    "perN": _act_per_n,
    "scheduleNextRound": _act_schedule,
    "luck": _act_luck,
}


def apply_action(game: Game, actor: int, action: dict) -> None:
    fn = _ACTIONS.get(action["type"])
    if fn is None:
        raise ValueError(f"未知 action 型別: {action['type']}")
    fn(game, actor, action)


def run_use_effect(game: Game, actor: int, effect: dict) -> None:
    """onUse 或 set 效果：由引擎在『使用效果』階段對 actor 呼叫。"""
    timing = effect.get("timing", "onUse")
    if timing == "set":
        game.players[actor].set_slot = SetSlot(
            do=effect.get("do", []),
            set_cond=effect.get("setCond"),
            source=effect.get("_source", ""),
        )
        game.emit("set_registered", actor=actor, source=effect.get("_source", ""))
        return
    if not eval_cond(effect.get("cond"), game, actor):
        game.emit("effect_skipped", actor=actor, source=effect.get("_source", ""))
        return
    for action in effect.get("do", []):
        apply_action(game, actor, action)
    game.emit("effect_applied", actor=actor, source=effect.get("_source", ""))


def resolve_set(game: Game, actor: int) -> None:
    """回合結束：若 SET 格存在且 setCond 滿足則發動並清除。"""
    p = game.players[actor]
    slot = p.set_slot
    if slot is None:
        return
    if eval_cond(slot.set_cond, game, actor):
        for action in slot.do:
            apply_action(game, actor, action)
        game.emit("set_fired", actor=actor, source=slot.source)
        p.set_slot = None
