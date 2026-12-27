"""單人模式 AI 對手。

決策：每回合從 legal_picks 的候選頁面中，以簡單啟發式（該頁實際打出的攻擊力 + 當前心之力
下可發動的效果價值）挑最高分者；非純隨機、決定性（同狀態同選擇），平手取候選中的第一個。
對齊 ../gash_card_battle 的 npc/ 角色（此處為輕量版）。
"""

from __future__ import annotations

from ..engine.deck import Page
from ..engine.effects import eval_cond
from ..engine.engine import legal_picks, page_atk_for, submit_pick
from ..engine.state import Game


def _action_value(act: dict, heart: int) -> float:
    t = act.get("type")
    of = act.get("of", "self")
    sign = 1.0 if of != "opponent" or t in ("atk", "directDamage", "atkDiffDamage") else 1.0
    if t == "atk":
        op = act.get("op")
        if op == "add":
            return act["value"] if of != "opponent" else -act["value"] * 0.5
        if op == "mul":
            return 12.0
        if op == "half":
            return 10.0 if of == "opponent" else -10.0
        if op in ("set", "setEqualOpponent"):
            return 2.0
    if t == "directDamage":
        return act["value"] if of == "opponent" else -act["value"]
    if t == "atkDiffDamage":
        return 8.0
    if t == "shield":
        return act["value"] * 0.5
    if t == "heal":
        return act["value"] * 0.6
    if t == "heart":
        v = act.get("value", 0)
        return (v if of != "opponent" else -v) * 0.8
    if t == "damageCap":
        return 5.0
    if t == "immuneDirectLE":
        return 3.0
    if t == "guaranteeLucky":
        return 4.0
    if t == "perN":
        n = act.get("n", 1)
        return _action_value(act["each"], heart) * max(0, heart // n)
    if t == "scheduleNextRound":
        return sum(_action_value(a, heart) for a in act.get("do", [])) * 0.7
    return 0.0


def _page_score(game: Game, actor: int, page: Page, page_index: int | None = None) -> float:
    """評分一個候選頁。攻擊力取引擎算的實際值（含角色能力對該頁的長期修正），
    不自己拿 base_atk——否則 AI 眼中的盤面會跟引擎不一致。"""
    score = float(page.base_atk if page_index is None
                  else page_atk_for(game, actor, page_index))
    heart = game.players[actor].effective_heart
    for eff in page.effects:
        if eff.get("timing") == "set":
            score += 3.0
            continue
        # 以目前狀態粗估條件是否成立（current_atk 尚未定，故 atk 類條件保守視為可能成立）
        cond = eff.get("cond")
        activatable = True
        if cond and cond.get("stat") == "heart" and "op" in cond:
            activatable = eval_cond(cond, game, actor)
        if not activatable:
            continue
        for act in eff.get("do", []):
            score += _action_value(act, heart)
    return score


def decide(game: Game, actor: int) -> int | None:
    """回傳選定的頁面 index（legal_picks 之一），無合法頁回傳 None。"""
    cands = legal_picks(game, actor)
    if not cands:
        return None
    best, best_score = cands[0], None
    for idx in cands:
        s = _page_score(game, actor, game.players[actor].deck.pages[idx], idx)
        if best_score is None or s > best_score:
            best, best_score = idx, s
    return best


def take_turn(game: Game, actor: int) -> None:
    """替 actor 做本回合選頁並送出。"""
    submit_pick(game, actor, decide(game, actor))
