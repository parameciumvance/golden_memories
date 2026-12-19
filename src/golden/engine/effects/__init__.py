"""效果 DSL 解讀器。

效果（effect）= dict：
  {"timing": "onUse"|"set", "cond": <cond|null>, "do": [<action>...], "setCond": <cond|null>}
  - onUse：cond 滿足時立即依序執行 do（左→右由頁面/引擎決定）。
  - set：把 {do, setCond} 登錄到 SET 格，滿足 setCond 的回合結束才發動，覆蓋舊的。

角色能力（見 characters.Skill）另有三個 timing，由引擎在對應時點呼叫 run_skill_effect：
  - battleStart：開場一次（new_game，玩家 0 → 1）。
  - roundStart：每回合開始（心之力+1、延遲效果之後；先攻方 → 後攻方）。
  - onReveal：雙方開牌後、卡片效果之前（先攻方 → 後攻方），此時 current_page 已知。

條件（cond）= dict：
  {"stat":"heart","op":">=","value":10[,"of":"self"]}
  {"stat":"hp","cmp":"self_gt_opp"}            # 相手より♡が多いとき
  {"stat":"hp","op":"<=","value":50,"of":"self"}
  {"stat":"atk","cmp":"self_gt_opp"}           # 相手より攻が高いとき
  {"stat":"round","op":"==","value":7}         # ラウンド7（value 可為 "final"＝最終回合）
  {"stat":"isFirst","op":"==","value":1}       # 【先攻のとき】（後攻則 value 0）
  {"stat":"pageAttribute","has":"雷"}          # 自分が開いた見開きが「雷見開き」のとき
  {"stat":"prevCritLanded","op":">=","value":1}  # 会心が発生した次のラウンド（0/1）
  {"stat":"goldenCards",...}                   # 編成された金色メモリーの枚数
SET 條件另有：{"stat":"dmgTakenAttack","op":"<=","value":15}、{"stat":"dmgDealtAttack","op":">=","value":40}

stat 的取值只有一個入口 stat_value，條件與 perN 的基數共用，所以同一個名字在兩邊
意思相同；玩家身上的、對局層級的（round／isFirst）都走它，不另開特判。

動作（action）= dict，型別見下方 _ACTIONS。of ∈ {self,opponent,both}（預設 self）。
  perN 的 of 決定「基數取誰的」，效果打在誰身上由 each 自己的 of 決定；
  加 "diff": true 則改用雙方該 stat 的差額（絕對值），對應「お互いの♡の差1につき」。
  when 是帶條件的動作包裝（{"type":"when","cond":…,"do":[…]}），讓排程到下一回合的
  動作也能附帶條件——「次のラウンド中 雷見開きの攻+8」就是排程 + when。
權威來源為日文效果文；無法 1:1 對應時取可結算詮釋並於卡片 notes / design 記錄（見 AGENTS 風格）。
"""

from __future__ import annotations

import operator

from ..deck import CANDIDATES_PER_ROUND, MAX_ROUNDS
from ..state import Game, PlayerState, SetSlot

_OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt,
        "<": operator.lt, "==": operator.eq}

# 肉体強化Lv 的上限（卡面寫「Lv 0〜5」）。
BODY_LEVEL_MAX = 5


def _targets(game: Game, actor: int, of: str) -> list[int]:
    if of == "opponent":
        return [game.opponent(actor)]
    if of == "both":
        return [actor, game.opponent(actor)]
    return [actor]


# 取值表。分兩層只因為資料從哪裡來不同：一層在某一方的狀態上，一層在對局上。
# 兩層共用同一個入口 stat_value，所以同一個 stat 名字在「條件」與「perN 的基數」
# 永遠是同一個意思——先前 round 只在條件裡認得、perN 裡認不得，就是因為有兩套取值。
_PLAYER_STATS = {
    "heart": lambda p: p.heart,
    "hp": lambda p: p.hp,
    "atk": lambda p: p.current_atk,
    "dmgTakenAttack": lambda p: p.dmg_taken_attack,
    "dmgDealtAttack": lambda p: p.dmg_dealt_attack,
    "prevDmgTakenAttack": lambda p: p.prev_dmg_taken_attack,
    "bodyLevel": lambda p: p.body_level,
    # 布林當 0/1 用，好讓它跟其他 stat 共用同一組 _OPS，不必為它另開一種條件語法。
    "prevCritLanded": lambda p: 1 if p.prev_crit_landed else 0,
    # 「編成された金色メモリー1枚につき」：數該方牌組裡金色化的卡。本作全卡固定金色化，
    # 現在恆為 24，但不寫死——哪天金色化變成可選的，這裡自動跟著變，資料不必動。
    "goldenCards": lambda p: p.deck.golden_cards,
}
_GAME_STATS = {
    "round": lambda game, idx: game.round,
    # 「【先攻のとき】」：本回合誰先攻記在 Game 上，不在任何一方的狀態裡，故走對局層。
    # of="opponent" 時問的就是「對手是不是先攻」，語意自然成立。
    "isFirst": lambda game, idx: 1 if game.first == idx else 0,
}
# pageAttribute 不是數值而是述詞（問「有沒有這個屬性」），取值表裡沒有它，
# 但它仍是合法的 stat 名字，故資料檢查用的名單要含它。
KNOWN_STATS = frozenset(_PLAYER_STATS) | frozenset(_GAME_STATS) | {"pageAttribute"}


def _stat_at(game: Game, idx: int, stat: str) -> int:
    fn = _GAME_STATS.get(stat)
    if fn is not None:
        return fn(game, idx)
    fn = _PLAYER_STATS.get(stat)
    if fn is None:
        raise ValueError(f"未知 stat: {stat}")
    return fn(game.players[idx])


def stat_value(game: Game, actor: int, stat: str, of: str = "self") -> int:
    """取一個 stat 的值。條件與 perN 的基數都只走這一個入口。

    of ∈ {self, opponent}（"both" 在取值上沒有意義，照 _targets 取第一個，即 actor）。
    """
    return _stat_at(game, _targets(game, actor, of)[0], stat)


def heart_gate(effects) -> int:
    """這組效果要發動，最少需要自己的心之力幾點（條件裡最高的那個門檻；沒有則 0）。

    心之力每回合開始 +1，所以這個數字約等於「最早第幾回合才用得出來」。
    組牌時有用：不洗牌依序抽，位置決定抽到的回合，門檻比回合高的頁放在前面等於白放。
    只看自己的心之力——`of: opponent` 的門檻由對手決定，組牌時算不出來。
    """
    gates: list[int] = []

    def walk(cond):
        if not cond:
            return
        for key in ("all", "any"):
            for sub in cond.get(key, []):
                walk(sub)
        if (cond.get("stat") == "heart" and cond.get("of", "self") == "self"
                and cond.get("op") in (">=", ">") and isinstance(cond.get("value"), int)):
            gates.append(cond["value"] + (1 if cond["op"] == ">" else 0))

    for eff in effects or ():
        walk(eff.get("cond"))
    return max(gates, default=0)


def heart_gain(effects) -> int:
    """這組效果固定會替自己加多少心之力（抓不準的不算）。

    `perN` 換算出來的量要看當下盤面，`heart` 的 mul／set 也不是加法，一律不計——
    這個數字是給組牌介面用的保守下限：「排在高門檻那頁前面的加成，至少有這麼多」。
    """
    total = 0

    def walk(actions):
        nonlocal total
        for act in actions or ():
            if (act.get("type") == "heart" and act.get("op") == "add"
                    and act.get("of", "self") in ("self", "both")
                    and isinstance(act.get("value"), int) and act["value"] > 0):
                total += act["value"]
            walk(act.get("do"))          # when／scheduleNextRound 包著的動作
    for eff in effects or ():
        walk(eff.get("do"))
    return total


def page_attributes(page) -> set[str]:
    """一個見開き算哪些屬性：左右兩卡的屬性集合（None 不算）。

    「雷見開き」等寫法在原作只見於角色能力，未見到左右屬性不同時的判例；本實作採
    「左右任一張是該屬性就算」（見 design 決策 12）。實際卡池中成對的專用卡左右同屬性，
    混搭頁才可能同時算兩種屬性。
    """
    if page is None:
        return set()
    return {c.attribute for c in page.cards if c.attribute}


def eval_cond(cond: dict | None, game: Game, actor: int) -> bool:
    if not cond:
        return True
    # 複合條件：{"all":[...]} / {"any":[...]}，對應「ラウンド7の雷見開きの」這種雙重限定
    if "all" in cond:
        return all(eval_cond(c, game, actor) for c in cond["all"])
    if "any" in cond:
        return any(eval_cond(c, game, actor) for c in cond["any"])
    of = cond.get("of", "self")
    idx = _targets(game, actor, of)[0]
    stat = cond["stat"]
    if stat == "pageAttribute":
        return cond["has"] in page_attributes(game.players[idx].current_page)
    cmp = cond.get("cmp")
    if cmp in ("self_gt_opp", "self_lt_opp"):
        mine = _stat_at(game, idx, stat)
        theirs = _stat_at(game, game.opponent(idx), stat)
        return mine > theirs if cmp == "self_gt_opp" else mine < theirs
    value = cond["value"]
    if stat == "round" and value == "final":
        value = MAX_ROUNDS                                  # ファイナルラウンド
    return _OPS[cond["op"]](_stat_at(game, idx, stat), value)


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


def _act_crit_rate(game, actor, a):
    """会心率+X%（百分點累加，本回合有效）。

    卡面寫的是百分比，但加法的語意是「加幾個百分點」——基礎 10% 配「会心率+30%」得 40%，
    不是 13%。三張卡（01-084R +30、01-108R +50、01-117L +20）都是這個寫法。
    夾限在擲骰時才做（rules.crit_rate），這裡只累加，才看得出資料原本寫了多少。
    """
    for i in _targets(game, actor, a.get("of", "self")):
        game.players[i].crit_rate_mod += a["value"]


def _act_zero_crit_rate(game, actor, a):
    """相手の会心率を0にする（01-178R）。

    詮釋（見 design 決策 13）：這是**整個回合的壓制**，不是「當下把數值設成 0」。
    後者會讓結果取決於先後攻與左右卡順序——對手的「会心率+50%」若排在這張之後就蓋回去，
    排在之前就被清掉，同一組牌打出來兩種結果。本專案已經為這類順序問題出過一次 bug
    （見 engine._apply_pending_round 的註解），不重蹈。
    """
    for i in _targets(game, actor, a.get("of", "opponent")):
        game.players[i].crit_zeroed = True
        game.emit("crit_zeroed", target=i)


def _act_zero_evasion(game, actor, a):
    """相手の回避率を0にする（01-128R）。整回合壓制，理由同 _act_zero_crit_rate。"""
    for i in _targets(game, actor, a.get("of", "opponent")):
        game.players[i].evasion_zeroed = True
        game.emit("evasion_zeroed", target=i)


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


def _act_page_atk(game, actor, a):
    """對「還沒打出的見開き」加／減攻擊力（角色能力用）。

    對應「バトル開始時、手札・山札の雷見開きの攻+2」這類寫法：
      scope: "hand"（手札＝候選的前 3 頁）/ "deck"（山札＝其餘未抽頁）/ "both"（預設，兩者）
      attribute: 只對該屬性的見開き生效；null＝不分屬性
    修正寫進 PlayerState.page_atk_mod，整場有效，打出該頁時由 engine._apply_pick 計入。
    """
    scope = a.get("scope", "both")
    attribute = a.get("attribute")
    value = a["value"]
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        if scope == "hand":
            indices = p.pool[:CANDIDATES_PER_ROUND]
        elif scope == "deck":
            indices = p.pool[CANDIDATES_PER_ROUND:]
        else:
            indices = list(p.pool)
        hit = 0
        for idx in indices:
            if attribute and attribute not in page_attributes(p.deck.pages[idx]):
                continue
            p.page_atk_mod[idx] = p.page_atk_mod.get(idx, 0) + value
            hit += 1
        game.emit("page_atk_mod", target=i, scope=scope, attribute=attribute,
                  value=value, pages=hit)


def _act_body_level(game, actor, a):
    """肉体強化Lv 增減（0〜BODY_LEVEL_MAX，整場累積）。"""
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        op = a.get("op", "add")
        level = p.body_level + a["value"] if op == "add" else a["value"]
        p.body_level = max(0, min(BODY_LEVEL_MAX, level))
        game.emit("body_level", target=i, level=p.body_level)


def _act_per_n(game, actor, a):
    """○N につき … ：用一個 stat 算出倍數，再把 each 放大那麼多倍。

    `of` 決定**基數取誰的**，不是效果打在誰身上——效果打誰由 each 自己的 of 決定。
    兩者是獨立的，01-099L「相手の心1につき相手の攻-2」就要兩個都寫 opponent，
    而 01-079L「相手の心1につき盾+4」是基數取對手、盾加自己。
    `diff: true` 則改用「お互いの○の差」——雙方該 stat 的差額（取絕對值，如 01-056R 的
    「お互いの♡の差1につき」）；此時 of 不適用。
    基數也可以是對局層級的值（如「現在のラウンド数1につき」＝ stat: round），
    走的是與條件同一個 stat_value，不另開特判。
    each 有 value → 放大 value；each 無 value（如 scheduleNextRound）→ 重複套用 scale 次。
    """
    stat = a.get("stat", "heart")
    n = a.get("n", 1)
    if a.get("diff"):
        base = abs(stat_value(game, actor, stat, "self")
                   - stat_value(game, actor, stat, "opponent"))
    else:
        base = stat_value(game, actor, stat, a.get("of", "self"))
    scale = base // n
    if scale <= 0:
        return
    each = a["each"]
    if "value" in each:
        apply_action(game, actor, {**each, "value": each["value"] * scale})
    else:
        for _ in range(scale):
            apply_action(game, actor, each)


def _act_when(game, actor, a):
    """條件包裝：cond 成立才跑 do。

    動作層需要條件，是因為排程佇列（scheduleNextRound）存的是裸動作，而 cond 原本只存在於
    「效果」那一層——所以「次のラウンド中 雷見開きの攻+8」這種「排到下回合、屆時才判屬性」
    表達不出來。把條件做成動作，排程佇列不必認得 cond，照樣存一個 action 就好。
    判定時點就是動作被執行的時點：排程的在下一回合開牌後（_apply_pending_round），
    直接寫在效果裡的則是當下。
    """
    if not eval_cond(a.get("cond"), game, actor):
        return
    for act in a["do"]:
        apply_action(game, actor, act)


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
    "critRate": _act_crit_rate,
    "zeroCritRate": _act_zero_crit_rate,
    "zeroEvasion": _act_zero_evasion,
    "perN": _act_per_n,
    "when": _act_when,
    "scheduleNextRound": _act_schedule,
    "luck": _act_luck,
    "pageAtk": _act_page_atk,
    "bodyLevel": _act_body_level,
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


def run_skills(game: Game, actor: int, timing: str) -> None:
    """跑 actor 掛在牌組上的角色能力中、timing 相符且條件滿足的那些。

    角色能力與卡片效果共用同一套 cond/action；差別只在誰在什麼時點呼叫。
    """
    for skill in game.players[actor].deck.skills:
        for effect in skill.effects:
            if effect.get("timing") != timing:
                continue
            if not eval_cond(effect.get("cond"), game, actor):
                continue
            for action in effect.get("do", []):
                apply_action(game, actor, action)
            game.emit("skill_applied", actor=actor, skill=skill.name_ja,
                      side=skill.side, timing=timing)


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
