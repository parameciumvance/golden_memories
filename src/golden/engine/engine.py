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
from .effects import resolve_set, run_use_effect, apply_action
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
    _start_round(game)
    return game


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


def _lock_allows(lock: str | None, round_no: int) -> bool:
    """指定頁面（R{n}=第 n 回合、FR=最後一回合）是否允許在本回合打出。

    這裡是指定頁面規則的唯一判定處：牌組位置不參與（見 deck.py 與 design 決策 10）。
    """
    if lock is None:
        return True
    if lock == "FR":
        return round_no == MAX_ROUNDS
    if lock.startswith("R") and lock[1:].isdigit():
        return round_no == int(lock[1:])
    return True


def legal_picks(game: Game, actor: int) -> list[int]:
    """本回合可選頁面 index（候選，最多 CANDIDATES_PER_ROUND）。無合法頁回傳空清單（引擎以空頁進行）。"""
    if game.phase == GAME_OVER:
        return []
    p = game.players[actor]
    legal = [idx for idx in p.pool if _lock_allows(p.deck.pages[idx].page_lock, game.round)]
    # 指定頁面在它的回合提權到候選最前面，跳過「剩餘前 3 頁」的視窗。
    # 這正是牌組位置與指定頁面無關的原因：即使它排在牌組最後一頁，該回合也一定進候選。
    forced = [idx for idx in legal if p.deck.pages[idx].page_lock not in (None,)]
    ordered = forced + [idx for idx in legal if idx not in forced]
    return ordered[:CANDIDATES_PER_ROUND]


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
        p.current_atk = page.base_atk
        p.pool.remove(pick)
    # 上一回合排程到本回合的效果（多為攻擊力加成），在開牌後、卡片效果前套用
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
    game.emit("reveal", order=order,
              pages=[[p.current_page.left.number, p.current_page.right.number]
                     if p.current_page else None for p in game.players],
              # 連号加成是規則判定，一併帶給前端，前端不自行重算（引擎為唯一規則權威）
              consecutives=[bool(p.current_page and p.current_page.consecutive)
                            for p in game.players],
              atks=[p.current_atk for p in game.players])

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
