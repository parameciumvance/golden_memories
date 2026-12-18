"""對戰流程狀態機：唯一規則權威。

對外介面：
- new_game(deck0, deck1, seed) -> Game      建立並進入第 1 回合 await_pick
- legal_picks(game, actor) -> list[int]      該方本回合可選的頁面 index（候選，最多 3）
- submit_pick(game, actor, page_index)        記錄選頁；雙方都選好即結算該回合
所有隨機經 game.rng（seeded）；同 deck+seed+相同操作序列 → 完全相同的結果（可重放）。
"""

from __future__ import annotations

import random

from .deck import CANDIDATES_PER_ROUND, MAX_ROUNDS, Deck
from .effects import apply_action, resolve_set, run_skills, run_use_effect
from .state import GAME_OVER, Game, PlayerState


class IllegalCommand(ValueError):
    """非法指令（非候選頁、非該方回合、對局已結束等）。"""


def new_game(deck0: Deck, deck1: Deck, seed: int = 0, names: tuple[str, str] = ("you", "ai")) -> Game:
    rng = random.Random(seed)
    players = []
    for name, deck in zip(names, (deck0, deck1)):
        # 依牌組順序抽牌（不洗牌）：開局手上為前 3 對頁，每回合打出後依序補下一對頁，
        # 固定 12 對頁即可讓 10 回合全程維持 3 個候選（見 deck.py DECK_PAGES）。
        pool = list(range(len(deck.pages)))
        players.append(PlayerState(name=name, deck=deck, hp=deck.base_hp, pool=pool))
    game = Game(players=players, seed=seed, rng=rng)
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


def _start_round(game: Game) -> None:
    game.round += 1
    # 先後攻：第 1 回合隨機，之後交替
    game.first = game.rng.randint(0, 1) if game.round == 1 else game.opponent(game.first)
    for i, p in enumerate(game.players):
        p.prev_dmg_taken_attack = p.dmg_taken_attack  # 收尾上一回合的受擊量，供「前のラウンド」條件用
        p.reset_round_transient()
        p.heart += 1
        # 下一回合開始時執行的延遲效果（如「次のラウンド開始時 心を0にする」），在心之力+1 之後
        pend, p.pending_start = p.pending_start, []
        for act in pend:
            apply_action(game, i, act)
        p.current_page = None
        p.current_atk = 0
    game.picks = [None, None]
    game.phase = "await_pick"
    game.emit("round_start", first=game.first,
              hearts=[p.heart for p in game.players], hps=[p.hp for p in game.players])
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
        raise IllegalCommand("對局已結束")
    if game.picks[actor] is not None:
        raise IllegalCommand(f"玩家 {actor} 本回合已選頁")
    candidates = legal_picks(game, actor)
    if page_index is None:
        if candidates:
            raise IllegalCommand("尚有可選頁面，不可空過")
    elif page_index not in candidates:
        raise IllegalCommand(f"頁面 {page_index} 不在候選 {candidates} 內")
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
        p.pool.remove(pick)


def _apply_pending_round(game: Game, actor: int) -> None:
    """上一回合排程到本回合的效果（多為攻擊力加成），在開牌後、卡片效果前套用。

    必須等**雙方**都開完牌才跑：`_apply_pick` 會把 current_atk 整個設成該頁的攻擊力，
    所以在對手開牌之前對他做「相手の攻-10」（如 01-013L、01-025L），加完就被覆寫掉。
    放在 _apply_pick 裡時，效果只在排程者是玩家 1 時生效——照玩家編號決定成敗，
    連先後攻都不是。見 tests/test_engine.py 的
    test_a_scheduled_debuff_on_the_opponent_survives_their_reveal。
    """
    p = game.players[actor]
    pend, p.pending_round = p.pending_round, []
    for act in pend:
        apply_action(game, actor, act)


def _do_attack(game: Game, attacker: int) -> bool:
    """回傳是否造成對局結束。"""
    defender = game.opponent(attacker)
    atk = game.players[attacker].current_atk
    dp = game.players[defender]
    dmg = max(0, atk - dp.shield)
    if dp.damage_cap is not None:
        dmg = min(dmg, dp.damage_cap)
    dp.hp -= dmg
    dp.dmg_taken_attack += dmg
    game.players[attacker].dmg_dealt_attack += dmg
    game.emit("attack", attacker=attacker, atk=atk, shield=dp.shield, damage=dmg, hp=dp.hp)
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
