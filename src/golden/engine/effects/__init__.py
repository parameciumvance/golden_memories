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
from contextlib import contextmanager

from ..deck import CANDIDATES_PER_ROUND, MAX_ROUNDS
from ..state import Game, PlayerState, SetSlot

_OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt,
        "<": operator.lt, "==": operator.eq}

# 肉体強化Lv 的上限（卡面寫「Lv 0〜5」）。
BODY_LEVEL_MAX = 5

# 各動作收得了哪些值。集中在這裡只有一個理由：資料檢查（tests/test_content.py）要讀得到
# 同一份清單——先前 guaranteeLucky 的 scope 根本沒被讀，寫什麼都不會有人抗議（見 TODO 1.10）。
HEART_OPS = ("add", "mul", "set")
ATK_OPS = ("add", "mul", "half", "set", "setEqualOpponent")
HP_OPS = ("half",)
#: 心之力修正的效期：battle＝改持久值，round＝只有這一回合（「このラウンド中」）。
DURATIONS = ("battle", "round")
#: 幸運状態的效期：battle＝這場（01-055L），round＝只有這一回合（「次のラウンド中」）。
LUCKY_SCOPES = ("battle", "round")
#: pageAtk 作用的範圍：手札／山札／兩者。
PAGE_ATK_SCOPES = ("hand", "deck", "both")
#: 排程落在回合的哪個時點。
SCHEDULE_PHASES = ("start", "round")


def _targets(game: Game, actor: int, of: str) -> list[int]:
    if of == "opponent":
        return [game.opponent(actor)]
    if of == "both":
        return [actor, game.opponent(actor)]
    return [actor]


def _rounds_since_set(game: Game, idx: int) -> int:
    slot = game.players[idx].set_slot
    if slot is None or not slot.registered_round:
        return 0
    return game.round - slot.registered_round


# 取值表。分兩層只因為資料從哪裡來不同：一層在某一方的狀態上，一層在對局上。
# 兩層共用同一個入口 stat_value，所以同一個 stat 名字在「條件」與「perN 的基數」
# 永遠是同一個意思——先前 round 只在條件裡認得、perN 裡認不得，就是因為有兩套取值。
_PLAYER_STATS = {
    # 心之力讀的是「本回合實際算數的值」＝持久值 + 單回合修正 + 天花板（見 PlayerState.effective_heart）。
    "heart": lambda p: p.effective_heart,
    "hp": lambda p: p.hp,
    "atk": lambda p: p.current_atk,
    # 盾：當條件（「【相手に盾があるとき】」01-112R、「【相手の盾が60以上のとき】」01-130R）
    # 與當 perN 的基數（「盾1につき」01-012R）都走這裡。
    # **讀的是效果階段當下的盾**：盾每回合從 0 重算，攻擊步驟排在所有效果之後，所以效果
    # 跑的時候盾還沒被消耗掉；但它會被同回合更早跑的效果改動，故同一張卡在先攻與後攻
    # 讀到的對手盾可以不同（先攻時對手的加盾卡還沒跑）。這與 atk 的條件本來就是同一回事
    # （見 _apply_pending_round 的註解），不另立一套時點。
    "shield": lambda p: p.shield,
    "dmgTakenAttack": lambda p: p.dmg_taken_attack,
    "dmgDealtAttack": lambda p: p.dmg_dealt_attack,
    "prevDmgTakenAttack": lambda p: p.prev_dmg_taken_attack,
    "bodyLevel": lambda p: p.body_level,
    # 布林當 0/1 用，好讓它跟其他 stat 共用同一組 _OPS，不必為它另開一種條件語法。
    "prevCritLanded": lambda p: 1 if p.prev_crit_landed else 0,
    # 「編成された金色メモリー1枚につき」：數該方牌組裡金色化的卡。本作全卡固定金色化，
    # 現在恆為 24，但不寫死——哪天金色化變成可選的，這裡自動跟著變，資料不必動。
    "goldenCards": lambda p: p.deck.golden_cards,
    # 「【SETがあるとき】」（01-133L）、「【相手にSETがあるとき】」（01-174L）：
    # 問的是「某一方的 SET 格現在有沒有東西」，布林當 0/1 用。
    "hasSet": lambda p: 1 if p.set_slot is not None else 0,
    # 「【攻が初期値より低いとき】」（01-177L）：比開牌當下低了多少（不低則 0）。
    # 刻意只暴露「低了多少」而不是初期值本身——要比的是兩個同一方的 stat，而 cmp 只比得了
    # 自己與對手，與其為此把條件語法撐大，不如把這個比較做成一個讀得到的量。
    # 不問是誰弄低的，那是 atkCutByOpponent 的事（見 TODO 1.20 vs 1.21）。
    "atkDownFromInitial": lambda p: max(0, p.round_initial_atk - p.current_atk),
    # 「相手の効果で攻が下がったとき発動」（01-162R 的 SET 條件）：本回合被對手的效果扣過攻。
    "atkCutByOpponent": lambda p: 1 if p.atk_cut_by_opponent else 0,
}
_GAME_STATS = {
    "round": lambda game, idx: game.round,
    # 「【先攻のとき】」：本回合誰先攻記在 Game 上，不在任何一方的狀態裡，故走對局層。
    # of="opponent" 時問的就是「對手是不是先攻」，語意自然成立。
    "isFirst": lambda game, idx: 1 if game.first == idx else 0,
    # 「1ラウンド経過すると発動」（01-068R）、「3ラウンド経過したとき発動」（01-124R）：
    # SET 登記之後過了幾回合。走對局層是因為算式要用 game.round；沒有 SET 時回 0，
    # 這樣「沒 SET」不會意外滿足「經過 N 回合」（N >= 1）。
    "roundsSinceSet": _rounds_since_set,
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

    `duration: "round"` 的加成（「このラウンド中 心+5」，01-003L）也不計：它只在打出的
    那一回合算數，回合結束就沒了，幫不了排在後面的頁。
    """
    total = 0

    def walk(actions):
        nonlocal total
        for act in actions or ():
            if (act.get("type") == "heart" and act.get("op") == "add"
                    and act.get("duration", "battle") == "battle"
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

def _by_opponent(actor: int, target: int) -> bool:
    """這次改動算不算「相手の効果」。

    只有「別人動我」才算：自己付代價降自己的攻或心（如 01-025L、01-092R）既不該被
    「相手の効果で…は下がらない」擋下，也不該被「相手の効果で攻が下がったとき」偵測到。
    `of: both` 時兩個目標各自判斷，所以同一個動作對自己不算、對對手算。
    """
    return target != actor


def _act_heart(game, actor, a):
    """心之力增減。

    `duration: "round"` ＝「このラウンド中」（01-003L 的心+5、01-122R 的相手の心-2）：
    記在 heart_round_mod，回合結束清掉；不給則改持久值 heart。兩者都由
    PlayerState.effective_heart 合流，所以條件讀到的永遠是合流後的值。

    會調降對方心之力時要看對方有沒有「相手の効果で心は下がらない」（01-154L）。
    判斷的做法是**先寫進去、再看 effective_heart，不成立就原樣還原**——這樣
    effective_heart 的算式只有一份，不必在這裡抄第二份出來預測結果。
    """
    op = a["op"]
    duration = a.get("duration", "battle")
    if duration not in DURATIONS:
        raise ValueError(f"未知 duration: {duration}")
    if duration == "round" and op != "add":
        raise ValueError("單回合的心之力修正只支援 op=add")
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        before = p.effective_heart
        keep = (p.heart, p.heart_round_mod)
        if duration == "round":
            p.heart_round_mod += a["value"]
        elif op == "add":
            p.heart += a["value"]
        elif op == "mul":
            p.heart *= a["value"]
        elif op == "set":
            p.heart = a["value"]
        elif op not in HEART_OPS:
            raise ValueError(f"未知 heart op: {op}")
        p.heart = max(0, p.heart)
        if (p.effective_heart < before and p.no_heart_down_by_opponent
                and _by_opponent(actor, i)):
            p.heart, p.heart_round_mod = keep
            game.emit("heart_down_blocked", target=i, by=actor)


def _act_heart_cap(game, actor, a):
    """「このラウンド中 相手の心の最大値は15になる」（01-144R）：本回合的心之力天花板。

    與 _act_heart 的 duration=round 是同一族（單回合的心之力修正）但形狀不同：那邊加減一個量、
    這邊套一個上限。兩個都只影響 effective_heart，持久值不動——回合結束天花板消失，
    被壓住的心之力就原樣回來，不會憑空蒸發。
    多張卡疊加時取最嚴的那個。
    """
    for i in _targets(game, actor, a.get("of", "opponent")):
        p = game.players[i]
        cap = a["value"]
        p.heart_round_cap = cap if p.heart_round_cap is None else min(p.heart_round_cap, cap)
        game.emit("heart_cap", target=i, cap=p.heart_round_cap)


def _act_atk(game, actor, a):
    """攻擊力增減。

    兩種封鎖，範圍不同，判斷的時機也不同：
    - no_atk_change（01-091L「このラウンド中 自分の攻は変化しない」）是全面凍結：從它
      生效起到回合結束，任何來源的任何變動都不准（自己右頁的加攻也算），在算之前就擋掉。
      本回合的排程加成不受影響——那是在開牌後、卡片效果前就套用完的（見 engine）。
    - no_atk_down_by_opponent（01-164R「相手の効果で攻は下がらない」）只擋對手造成的
      調降，要先算出結果才知道算不算「下がった」。

    調降**對手**的攻擊力時另外記一筆 atk_cut_by_opponent，供「相手の効果で攻が下がった
    とき発動」（01-162R）偵測。被擋下來的不記——封鎖是「不准發生」，不是「發生了再還原」。
    """
    op = a["op"]
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        if p.no_atk_change:
            game.emit("atk_change_blocked", target=i, by=actor)
            continue
        before = p.current_atk
        if op == "add":
            value = p.current_atk + a["value"]
        elif op == "mul":
            value = p.current_atk * a["value"]
        elif op == "half":
            value = p.current_atk // 2
        elif op == "set":
            value = a["value"]
        elif op == "setEqualOpponent":
            value = game.players[game.opponent(i)].current_atk
        elif op not in ATK_OPS:
            raise ValueError(f"未知 atk op: {op}")
        else:                                   # pragma: no cover - ATK_OPS 與上面的分支同步
            raise AssertionError(op)
        raw = value
        value = max(0, value)
        if value < before and _by_opponent(actor, i):
            if p.no_atk_down_by_opponent:
                game.emit("atk_down_blocked", target=i, by=actor)
                continue
            p.atk_cut_by_opponent = True
        p.current_atk = value
        if value == before:
            # 跑了但沒改到數字——它不是這個數字的來歷，不進推導也不報。
            continue
        item = {"kind": "effect", "op": op, "before": before, "after": value,
                **source_fields(game)}
        if op not in ("half",):
            item["value"] = a["value"] if op in ("add", "mul", "set") else value
        if raw != value:
            # 夾 0 真的動到了結果（如「攻-100」打在攻 12 上）。不講的話，
            # 推導會顯示一個算不出 after 的減法。
            item["clamped"] = True
        p.atk_trace.append(item)
        game.emit("atk_change", target=i, by=actor, op=op,
                  before=before, after=value, **source_fields(game))


def _act_direct(game, actor, a):
    for i in _targets(game, actor, a.get("of", "opponent")):
        p = game.players[i]
        value = a["value"]
        if value <= p.immune_direct_le:
            game.emit("direct_immune", target=i, value=value)
            continue
        p.lose_hp(value)
        game.emit("direct_damage", target=i, value=value, hp=p.hp)


def _act_shield(game, actor, a):
    """盾增減。value 可為負（如「相手の盾-4」）；盾不得為負，否則 _do_attack 的
    max(0, atk - shield) 會讓傷害反而超過攻擊力。"""
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        p.shield = max(0, p.shield + a["value"])


def _act_heal(game, actor, a):
    """♡回復。本回合被封鎖（「お互いの♡は回復しない」01-119L、「相手は♡を回復できない」
    01-147L）時整個不發生，並 emit 一筆讓對戰紀錄看得見為什麼沒回血。

    封鎖的是「這個人回復不了」，不分是誰的效果讓他回復的——卡面寫的是
    「♡は回復しない」，不是「相手の効果では回復しない」。
    """
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        if p.no_heal:
            game.emit("heal_blocked", target=i, value=a["value"])
            continue
        p.hp += a["value"]
        game.emit("heal", target=i, value=a["value"], hp=p.hp)


def _act_hp(game, actor, a):
    """HP 的比例運算。目前只有 half（「♡を半分にする」01-109L）。

    **這不是傷害**：不經 immuneDirectLE、不計入攻擊傷害統計。用
    perN(stat=hp, n=2, each=directDamage 1) 硬湊出來的數字一樣，但那會被
    「N 以下的直接ダメージを受けない」整個擋掉，也會被別張卡的直傷判定看見——
    「把 HP 變成一半」是狀態變更，不是傷害，兩者不是同一件事（見 TODO 1.13）。
    """
    op = a["op"]
    if op not in HP_OPS:
        raise ValueError(f"未知 hp op: {op}")
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        p.hp = p.hp // 2
        game.emit("hp_scaled", target=i, op=op, hp=p.hp)


def _act_damage_cap(game, actor, a):
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        p.damage_cap = a["value"] if p.damage_cap is None else min(p.damage_cap, a["value"])


def _act_immune_direct_le(game, actor, a):
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        p.immune_direct_le = max(p.immune_direct_le, a["value"])


def _act_guarantee_lucky(game, actor, a):
    """幸運状態を保証する。

    scope: "battle"（預設；這場都保證，01-055L 的「幸運状態になる」）
         / "round"（只有這一回合，01-063L／01-068R／01-101L 的「次のラウンド中」——
           資料上是 scheduleNextRound(phase=start) 包著這個動作，由下一回合開始時設上去，
           那時 reset_round_transient 已經跑過，所以設的就是那一回合）。
    無法辨識的 scope **報錯**：這個參數先前根本沒被讀，寫 "round" 也會靜默當成整場，
    卡面寫一回合、實際整場（見 TODO 1.10）。
    """
    scope = a.get("scope", "battle")
    if scope not in LUCKY_SCOPES:
        raise ValueError(f"未知 guaranteeLucky scope: {scope}")
    for i in _targets(game, actor, a.get("of", "self")):
        p = game.players[i]
        if scope == "round":
            p.guarantee_lucky_round = True
        else:
            p.guarantee_lucky = True


#: block 的對象 → PlayerState 上那個單回合旗標。
#: 全部由 reset_round_transient 清掉，全部由被封鎖的那個動作自己檢查——
#: 封鎖狀態只有這一套，不讓「不能回復」與「攻不能被扣」各長一套（見 TODO 1.15／1.20）。
_BLOCKS = {
    "heal": "no_heal",                          # ♡は回復しない
    "heartDown": "no_heart_down_by_opponent",   # 相手の効果で心は下がらない
    "atkDown": "no_atk_down_by_opponent",       # 相手の効果で攻は下がらない
    "atkChange": "no_atk_change",               # このラウンド中 自分の攻は変化しない
}


def _act_block(game, actor, a):
    """單回合的「這件事不准發生」。of 指的是**被保護／被限制的那一方**。

    01-119L「お互いの♡は回復しない」＝ what: heal, of: both；
    01-147L「相手は♡を回復できない」＝ what: heal, of: opponent；
    01-164R「相手の効果で攻は下がらない」＝ what: atkDown, of: self。
    """
    what = a["what"]
    flag = _BLOCKS.get(what)
    if flag is None:
        raise ValueError(f"未知 block 對象: {what}")
    for i in _targets(game, actor, a.get("of", "self")):
        setattr(game.players[i], flag, True)
        game.emit("blocked", target=i, what=what)


def _act_destroy_set(game, actor, a):
    """SETを破壊する（01-133L、01-145R、01-174L）。

    SET 格被清空，裡面的效果就再也不會發動。演出上這件事玩家要看得見，故 emit——
    被打掉的是什麼卡也一併帶出去，不然紀錄上只會看到「SET 不見了」。
    """
    for i in _targets(game, actor, a.get("of", "opponent")):
        p = game.players[i]
        if p.set_slot is None:
            continue
        source = p.set_slot.source
        p.set_slot = None
        game.emit("set_destroyed", target=i, source=source)


def _act_keep_turn_order(game, actor, a):
    """次のラウンド開始時 先攻後攻は入れ替わらない（01-139R、01-173R）。

    先後攻是對局層級的東西，不屬於任何一方，所以旗標記在 Game 上；
    由 _start_round 在換邊之前檢查並消耗掉。雙方都設也只是同一個旗標，不會互相抵消。
    """
    game.keep_turn_order_next = True
    game.emit("keep_turn_order", actor=actor)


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
        target.lose_hp(diff)
        game.emit("direct_damage", target=i, value=diff, hp=target.hp, kind2="atkdiff")


def _act_page_atk(game, actor, a):
    """對「還沒打出的見開き」加／減攻擊力（角色能力用）。

    對應「バトル開始時、手札・山札の雷見開きの攻+2」這類寫法：
      scope: "hand"（手札＝候選的前 3 頁）/ "deck"（山札＝其餘未抽頁）/ "both"（預設，兩者）
      attribute: 只對該屬性的見開き生效；null＝不分屬性
    修正寫進 PlayerState.page_atk_mod，整場有效，打出該頁時由 engine._apply_pick 計入。
    """
    scope = a.get("scope", "both")
    if scope not in PAGE_ATK_SCOPES:
        raise ValueError(f"未知 pageAtk scope: {scope}")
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
            p.page_atk_sources.setdefault(idx, []).append(
                {"value": value, **source_fields(game)})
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


def _carry_source(game, actions):
    """替每個要排程的動作黏上「是誰排的」。

    每個動作淺複製一份再加欄位——直接改原 dict 會汙染卡片資料本身（同一份 effects
    被每一場對局共用）。回傳的仍是一個一個的動作，不是包起來的一包：佇列的長度
    與內容形狀都不變，既有測試數的「排了幾份」還是同一個意思。
    """
    carried = []
    for act in actions:
        item = dict(act)
        if game.source_card:
            item["_src_card"] = game.source_card
        elif game.source_skill:
            item["_src_skill"] = game.source_skill
        carried.append(item)
    return carried


def _schedule(game, actor, a, target_round: int) -> None:
    """把 do 排到某一回合。排程的 do 以「原動作」保存，屆時對同一個 actor 施放；
    of 保留在內層 action 上，所以這裡只決定由誰的佇列承載（永遠是 actor）。

    phase: "start"（那一回合開始時、心之力+1 之後）/ "round"（預設，開牌後、效果前）。
    "start" 只用得到「下一回合」，故不吃 target_round。
    """
    phase = a.get("phase", "round")
    if phase not in SCHEDULE_PHASES:
        raise ValueError(f"未知排程 phase: {phase}")
    p = game.players[actor]
    if phase == "start":
        p.pending_start.extend(_carry_source(game, a["do"]))
        return
    if target_round == game.round:
        # 指定的就是現在這一回合：當場執行。01-098R 要心8，最早也要第 7 回合才湊得出來，
        # 那時「ラウンド7の攻+20」指的就是當下這一回合，不是排到未來。
        for act in a["do"]:
            apply_action(game, actor, act)
        return
    if target_round < game.round:
        # 指定的回合已經過去，這張卡這場是發不出來了。靜默吃掉會讓人以為生效了，故留一筆。
        game.emit("schedule_missed", actor=actor, round_wanted=target_round)
        return
    p.pending_round.setdefault(target_round, []).extend(_carry_source(game, a["do"]))


def _act_schedule_next_round(game, actor, a):
    """次のラウンド…：排到下一回合。"""
    if "round" in a:
        raise ValueError("scheduleNextRound 不收 round；要指定回合請用 scheduleRound")
    _schedule(game, actor, a, game.round + 1)


def _act_schedule_round(game, actor, a):
    """ラウンドNの…：排到指定的那一回合（絕對回合數）。

    01-005L 卡面標 R3（第 3 回合抽到）、效果寫「ラウンド7の攻+10」——條件
    【心3以上のとき】在打出的當下判定，加成則要到第 7 回合才生效，所以它不是
    「第 7 回合時判條件」，也不是「替牌組第 N 對頁加攻」，而是**排程到第 7 回合**。
    這與角色能力「ラウンド7の雷見開きの⚡+10」是同一個語意（那邊整場有效，
    寫成 cond round==7 即可；卡片只有打出那一瞬間，才需要排程）。
    """
    if not isinstance(a.get("round"), int):
        raise ValueError("scheduleRound 需要 round（絕對回合數）")
    _schedule(game, actor, a, a["round"])


def _act_luck(game, actor, a):
    p = game.players[actor]
    forced = p.guarantee_lucky or p.guarantee_lucky_round
    lucky = forced or bool(game.rng.getrandbits(1))
    game.emit("luck", actor=actor, lucky=lucky, forced=forced)
    for act in (a["lucky"] if lucky else a["unlucky"]):
        apply_action(game, actor, act)


_ACTIONS = {
    "heart": _act_heart,
    "heartCap": _act_heart_cap,
    "atk": _act_atk,
    "hp": _act_hp,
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
    "block": _act_block,
    "destroySet": _act_destroy_set,
    "keepTurnOrder": _act_keep_turn_order,
    "perN": _act_per_n,
    "when": _act_when,
    "scheduleNextRound": _act_schedule_next_round,
    "scheduleRound": _act_schedule_round,
    "luck": _act_luck,
    "pageAtk": _act_page_atk,
    "bodyLevel": _act_body_level,
}


@contextmanager
def sourced(game: Game, *, card: str | None = None, skill: str | None = None):
    """在這個區塊內，`game.source_card`／`source_skill` 指向正在跑的效果來源。

    傷害推導要說得出「是哪張卡把攻擊力乘以 2」，而 action 函式只拿得到 action dict。
    以 try/finally 還原前一份來源，巢狀（如 luck 的分支、排程展開）才不會互相汙染。
    """
    prev = (game.source_card, game.source_skill)
    game.source_card, game.source_skill = card, skill
    try:
        yield
    finally:
        game.source_card, game.source_skill = prev


def source_fields(game: Game) -> dict:
    """當下來源，攤成可直接併進推導項目的欄位。沒有來源時回傳空 dict——
    推導裡不留「來源：無」這種條目。"""
    if game.source_card:
        return {"card": game.source_card}
    if game.source_skill:
        return {"skill": game.source_skill}
    return {}


def apply_action(game: Game, actor: int, action: dict) -> None:
    fn = _ACTIONS.get(action["type"])
    if fn is None:
        raise ValueError(f"未知 action 型別: {action['type']}")
    # 排程的動作黏著當初是誰排的（見 _schedule）：執行時已經離開那個效果，
    # 不還原來源的話，推導會把它算到此刻正在跑的別張卡頭上。
    if "_src_card" in action or "_src_skill" in action:
        with sourced(game, card=action.get("_src_card"), skill=action.get("_src_skill")):
            fn(game, actor, action)
        return
    fn(game, actor, action)


def run_use_effect(game: Game, actor: int, effect: dict) -> None:
    """onUse 或 set 效果：由引擎在『使用效果』階段對 actor 呼叫。"""
    timing = effect.get("timing", "onUse")
    if timing == "set":
        game.players[actor].set_slot = SetSlot(
            do=effect.get("do", []),
            set_cond=effect.get("setCond"),
            source=effect.get("_source", ""),
            # 登記回合，供 setCond 的 roundsSinceSet 用（「1ラウンド経過すると発動」）
            registered_round=game.round,
        )
        game.emit("set_registered", actor=actor, source=effect.get("_source", ""))
        return
    if not eval_cond(effect.get("cond"), game, actor):
        game.emit("effect_skipped", actor=actor, source=effect.get("_source", ""))
        return
    with sourced(game, card=effect.get("_source") or None):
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
            with sourced(game, skill=skill.name_ja):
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
        with sourced(game, card=slot.source or None):
            for action in slot.do:
                apply_action(game, actor, action)
        game.emit("set_fired", actor=actor, source=slot.source)
        p.set_slot = None
