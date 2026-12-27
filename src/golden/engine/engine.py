"""對戰流程狀態機：唯一規則權威。

對外介面：
- new_game(deck0, deck1, seed) -> Game      建立並進入第 1 回合 await_pick
- legal_picks(game, actor) -> list[int]      該方本回合可選的頁面 index（候選，最多 3）
- submit_pick(game, actor, page_index)        記錄選頁；雙方都選好即結算該回合
所有隨機經 game.rng 與 game.combat_rng（兩條流都由同一個 seed 決定，見 new_game）；
同 deck+seed+相同操作序列 → 完全相同的結果（可重放）。
"""

from __future__ import annotations

import random

from .deck import CANDIDATES_PER_ROUND, MAX_ROUNDS, Deck
from .effects import apply_action, resolve_set, run_skills, run_use_effect
from .issues import RuleError
from .rules import HouseRules, house_rules
from .state import GAME_OVER, HEART_PER_ROUND, Game, PlayerState


class IllegalCommand(RuleError):
    """非法指令（非候選頁、非該方回合、對局已結束等）。

    理由的形式見 `issues.Issue`：帶 `code` 與具名值，不是某一種語言的句子——
    它會經 API 送到玩家眼前，而介面有三種語言（見 add-trilingual-ui design 決策 4）。
    """


#: 会心／回避那條 RNG 流的 seed 偏移。與 game.rng 同源但不同流——見 state.Game.combat_rng。
COMBAT_RNG_OFFSET = 0x63726974  # b"crit"


def new_game(deck0: Deck, deck1: Deck, seed: int = 0, names: tuple[str, str] = ("you", "ai"),
             rules: HouseRules | None = None) -> Game:
    """`rules` 為自訂規則數值（会心率、倍率、回避率）；不給則讀 data/house-rules.json。"""
    rng = random.Random(seed)
    players = []
    for name, deck in zip(names, (deck0, deck1)):
        # 依牌組順序抽牌（不洗牌）：開局手上為前 3 對頁，每回合打出後依序補下一對頁，
        # 固定 12 對頁即可讓 10 回合全程維持 3 個候選（見 deck.py DECK_PAGES）。
        pool = list(range(len(deck.pages)))
        players.append(PlayerState(name=name, deck=deck, hp=deck.base_hp, pool=pool))
    game = Game(players=players, seed=seed, rng=rng,
                combat_rng=random.Random(seed ^ COMBAT_RNG_OFFSET),
                rules=rules if rules is not None else house_rules())
    game.first = -1  # 由 _start_round 決定（第 1 回合隨機）
    # 角色能力「バトル開始時…」：第 1 回合開始之前，依玩家順序 0 → 1
    # （此時尚未決定先後攻，故以 index 為序；能力多為對自己牌組的長期加值，順序不影響結果）
    for i in (0, 1):
        run_skills(game, i, "battleStart")
    _start_round(game)
    return game


def page_atk_for(game: Game, actor: int, page_index: int) -> int:
    """這一頁現在打出來的攻擊力：頁面基礎攻擊力 + 角色能力對該頁的長期修正，夾 0。

    規則只有這一份：`_apply_pick` 開牌時用它，AI 評估候選時也用它，兩邊不會各算各的。
    """
    p = game.players[actor]
    return max(0, p.deck.pages[page_index].base_atk + p.page_atk_mod.get(page_index, 0))


def page_atk_parts(game: Game, actor: int, page_index: int) -> list[dict]:
    """這一頁攻擊力的組成，每一項帶上套用後的值。

    與 `page_atk_for` 是同一條規則的兩種說法，最後一項的 after 必定等於它的回傳值
    ——呼叫端會斷言這件事。組成與加總各算各的，正是這個功能要防的事。
    """
    p = game.players[actor]
    page = p.deck.pages[page_index]
    parts: list[dict] = []
    running = 0
    for part in page.atk_parts:
        running += part["value"]
        parts.append({**part, "op": "add", "after": running})

    sources = p.page_atk_sources.get(page_index, [])
    for src in sources:
        running += src["value"]
        parts.append({"kind": "page_mod", "op": "add", "after": running,
                      **{k: v for k, v in src.items() if k != "value"},
                      "value": src["value"]})
    missing = p.page_atk_mod.get(page_index, 0) - sum(x["value"] for x in sources)
    if missing:
        # 有人直接寫了 page_atk_mod 而沒經過 _act_page_atk（測試會這麼做）。差額照樣
        # 進推導，只是說不出來源——寧可有一項沒有出處，不可少一項讓總和對不上。
        running += missing
        parts.append({"kind": "page_mod", "op": "add", "value": missing, "after": running})

    if running < 0:
        parts.append({"kind": "clamp0", "op": "clamp0", "after": 0})
    return parts


def _start_round(game: Game) -> None:
    game.round += 1
    # 先後攻：第 1 回合隨機，之後交替——除非上一回合有卡把「不換邊」的旗標立起來
    # （「次のラウンド開始時 先攻後攻は入れ替わらない」：01-139R、01-173R）。
    # 旗標在這裡消耗掉，只擋一次換邊。
    if game.round == 1:
        game.first = game.rng.randint(0, 1)
    elif game.keep_turn_order_next:
        game.keep_turn_order_next = False
        game.emit("turn_order_kept", first=game.first)
    else:
        game.first = game.opponent(game.first)
    for i, p in enumerate(game.players):
        p.prev_dmg_taken_attack = p.dmg_taken_attack  # 收尾上一回合的受擊量，供「前のラウンド」條件用
        p.prev_crit_landed = p.crit_landed            # 同理，供「会心が発生した次のラウンド」條件用
        p.reset_round_transient()
        p.heart += HEART_PER_ROUND
        # 下一回合開始時執行的延遲效果（如「次のラウンド開始時 心を0にする」），在心之力+1 之後
        pend, p.pending_start = p.pending_start, []
        for act in pend:
            apply_action(game, i, act)
        p.current_page = None
        p.current_atk = 0
    game.picks = [None, None]
    game.phase = "await_pick"
    game.emit("round_start", first=game.first,
              hearts=[p.effective_heart for p in game.players],
              hps=[p.hp for p in game.players])
    # 角色能力「ラウンド開始時…」：心之力+1、回合暫時狀態重置與延遲效果之後，先攻方 → 後攻方
    for idx in (game.first, game.opponent(game.first)):
        run_skills(game, idx, "roundStart")


def legal_picks(game: Game, actor: int) -> list[int]:
    """本回合可選頁面 index（候選，最多 CANDIDATES_PER_ROUND）。無合法頁回傳空清單（引擎以空頁進行）。

    指定頁面（page_lock）在這裡不過濾：它是組牌期的位置規則（R{n} 須放在第 n 回合抽到的
    那一對頁），牌組合法時該頁自然在第 n 回合進手牌。見 deck.validate_deck 與 design 決策 10。
    """
    if game.phase == GAME_OVER:
        return []
    return game.players[actor].pool[:CANDIDATES_PER_ROUND]


def submit_pick(game: Game, actor: int, page_index: int | None) -> None:
    if game.phase == GAME_OVER:
        raise IllegalCommand("match_over")
    if game.picks[actor] is not None:
        raise IllegalCommand("already_picked", actor=actor)
    candidates = legal_picks(game, actor)
    if page_index is None:
        if candidates:
            raise IllegalCommand("pass_not_allowed")
    elif page_index not in candidates:
        raise IllegalCommand("page_not_a_candidate", page=page_index, candidates=list(candidates))
    game.picks[actor] = page_index if page_index is not None else -1  # -1 代表空頁
    if all(x is not None for x in game.picks):
        _resolve_round(game)


def _apply_pick(game: Game, actor: int) -> None:
    p = game.players[actor]
    pick = game.picks[actor]
    if pick is None or pick == -1:
        p.current_page = None
        p.current_atk = 0
    else:
        page = p.deck.pages[pick]
        p.current_page = page
        # 角色能力對「尚未打出的見開き」的長期加值在此計入（見 effects._act_page_atk）
        p.current_atk = page_atk_for(game, actor, pick)
        p.atk_base_parts = page_atk_parts(game, actor, pick)
        assert not p.atk_base_parts or p.atk_base_parts[-1]["after"] == p.current_atk, (
            "攻擊力的組成與加總對不上：推導會說出一個與傷害不符的故事")
        # 開牌當下的攻擊力留底，供「【攻が初期値より低いとき】」（01-177L）比對。
        # 留的是含長期加值之後的值——那是這一頁「本來就該有」的攻擊力，
        # 本回合的效果（自己的代價、對手的減攻）才是會讓它低於初期值的東西。
        p.round_initial_atk = p.current_atk
        p.pool.remove(pick)


def _apply_pending_round(game: Game, actor: int) -> None:
    """排程到本回合的效果（多為攻擊力加成），在開牌後、卡片效果前套用。

    佇列以**絕對回合數**為 key，所以「次のラウンド中 攻+20」與「ラウンド7の攻+10」
    （01-005L 在第 3 回合打出）走的是同一條路，不是兩套機制。

    必須等**雙方**都開完牌才跑：`_apply_pick` 會把 current_atk 整個設成該頁的攻擊力，
    所以在對手開牌之前對他做「相手の攻-10」（如 01-013L、01-025L），加完就被覆寫掉。
    放在 _apply_pick 裡時，效果只在排程者是玩家 1 時生效——照玩家編號決定成敗，
    連先後攻都不是。見 tests/test_engine.py 的
    test_a_scheduled_debuff_on_the_opponent_survives_their_reveal。
    """
    p = game.players[actor]
    for act in p.pending_round.pop(game.round, []):
        apply_action(game, actor, act)


def _roll(game: Game, rate_percent: int) -> bool:
    """以百分點擲骰。rate 為 0 時**不擲**——否則「回避率 0」這種確定結果也會消耗亂數，
    把後續擲骰整串位移，同一場的重放就得連「有沒有擲過」都記住。"""
    if rate_percent <= 0:
        return False
    return game.combat_rng.randrange(100) < rate_percent


def _damage_breakdown(game: Game, attacker: int, defender: int, *, evaded: bool,
                      crit: bool, atk_after_crit: int) -> list[dict]:
    """這一次攻擊的完整推導：從兩張卡的卡面攻擊力，到最後扣掉的 HP。

    每一項形如 `{kind, op, value?, after, card?/skill?}`，`after` 是套用該項之後的值。
    沒發生的事不佔位——沒有会心就沒有会心那一項，不是留一個 ×1.0。

    推導是**說明**，不是第二套算法：這裡不做任何會改變結果的運算，每一步都照著
    `_do_attack` 已經算完的東西複述。呼叫端會斷言最後一項等於實際傷害。
    """
    ap, dp = game.players[attacker], game.players[defender]
    parts: list[dict] = [*ap.atk_base_parts, *ap.atk_trace]

    if evaded:
        # 被回避的攻擊根本沒有結算。列出攻擊力再硬減到 0 是假的——直接說為什麼是 0。
        parts.append({"kind": "evaded", "op": "zero", "after": 0, "house_rule": True})
        return parts

    running = ap.current_atk
    if crit:
        parts.append({"kind": "crit", "op": "mulPercent",
                      "value": game.rules.crit_damage_percent,
                      "after": atk_after_crit, "house_rule": True})
        running = atk_after_crit

    if dp.shield:
        running -= dp.shield
        parts.append({"kind": "shield", "op": "sub", "value": dp.shield, "after": running})

    if running < 0:
        parts.append({"kind": "clamp0", "op": "clamp0", "after": 0})
        running = 0

    if dp.damage_cap is not None and running > dp.damage_cap:
        running = dp.damage_cap
        parts.append({"kind": "cap", "op": "min", "value": dp.damage_cap, "after": running})

    return parts


def _do_attack(game: Game, attacker: int) -> bool:
    """回傳是否造成對局結束。

    回避 → 会心 的順序：躲掉的攻擊不必再問它會不會会心。兩者的觸發率與倍率都是本專案
    自訂的（原作查不到），見 rules.py 與 data/house-rules.json。
    """
    defender = game.opponent(attacker)
    ap = game.players[attacker]
    dp = game.players[defender]
    atk = ap.current_atk

    # 回避：守方躲掉整次攻擊（傷害 0，攻擊傷害統計也不計）
    if _roll(game, game.rules.evasion_rate(dp.evasion_zeroed)):
        game.emit("attack", attacker=attacker, atk=atk, shield=dp.shield, damage=0,
                  hp=dp.hp, evaded=True, crit=False,
                  breakdown=_damage_breakdown(game, attacker, defender, evaded=True,
                                              crit=False, atk_after_crit=atk))
        return False

    # 会心：放大攻方的攻擊力。乘在**盾之前**——会心是「這一擊更重」，盾照樣先擋它該擋的量。
    # （詮釋，見 design 決策 13。乘在盾之後會讓盾等比放大，反而變成盾愈高会心愈不划算。）
    crit = _roll(game, game.rules.crit_rate(ap.crit_rate_mod, ap.crit_zeroed))
    if crit:
        atk = game.rules.crit_atk(atk)
        ap.crit_landed = True

    dmg = max(0, atk - dp.shield)
    if dp.damage_cap is not None:
        dmg = min(dmg, dp.damage_cap)
    dp.lose_hp(dmg)
    dp.dmg_taken_attack += dmg
    ap.dmg_dealt_attack += dmg
    breakdown = _damage_breakdown(game, attacker, defender, evaded=False, crit=crit,
                                  atk_after_crit=atk)
    assert not breakdown or breakdown[-1]["after"] == dmg, (
        f"推導對不上實際傷害：{breakdown[-1]['after'] if breakdown else None} != {dmg}")
    game.emit("attack", attacker=attacker, atk=atk, shield=dp.shield, damage=dmg, hp=dp.hp,
              evaded=False, crit=crit, breakdown=breakdown)
    if dp.hp <= 0:
        _end_game(game, winner=attacker)
        return True
    return False


def _resolve_round(game: Game) -> None:
    for i in (0, 1):
        _apply_pick(game, i)
    order = [game.first, game.opponent(game.first)]
    # 雙方都開完牌之後才跑排程效果，且照先攻→後攻（見 _apply_pending_round）
    for idx in order:
        _apply_pending_round(game, idx)
    game.emit("reveal", order=order,
              pages=[[p.current_page.left.number, p.current_page.right.number]
                     if p.current_page else None for p in game.players],
              # 連号加成是規則判定，一併帶給前端，前端不自行重算（引擎為唯一規則權威）
              consecutives=[bool(p.current_page and p.current_page.consecutive)
                            for p in game.players],
              atks=[p.current_atk for p in game.players])

    # 角色能力「ラウンドN の…」等開牌後才判定得了的：在卡片效果之前，先攻方 → 後攻方
    for idx in order:
        run_skills(game, idx, "onReveal")

    # 使用效果：先攻方(左→右) → 後攻方(左→右)
    for idx in order:
        page = game.players[idx].current_page
        if page is None:
            continue
        for eff in page.effects:
            run_use_effect(game, idx, eff)

    # 攻擊：先攻方 → 後攻方（任一步造成敗北即中止後續）
    for idx in order:
        if _do_attack(game, idx):
            return

    # SET 結算：先攻方 → 後攻方
    for idx in order:
        resolve_set(game, idx)
        if game.players[game.opponent(idx)].hp <= 0:
            _end_game(game, winner=idx)
            return

    # 回合收尾
    if game.round >= MAX_ROUNDS:
        _end_by_hp(game)
    else:
        _start_round(game)


def _end_game(game: Game, winner: int) -> None:
    game.phase = GAME_OVER
    game.winner = winner
    game.draw = False
    game.emit("game_over", winner=winner, hps=[p.hp for p in game.players])


def _end_by_hp(game: Game) -> None:
    h0, h1 = game.players[0].hp, game.players[1].hp
    game.phase = GAME_OVER
    if h0 == h1:
        game.winner = None
        game.draw = True
    else:
        game.winner = 0 if h0 > h1 else 1
        game.draw = False
    game.emit("game_over", winner=game.winner, draw=game.draw,
              hps=[game.players[0].hp, game.players[1].hp])
