"""對戰狀態模型（純資料）。引擎在此之上做結算；所有隨機經 Game.rng（seeded，可重放）。"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .deck import MAX_ROUNDS, Deck, Page
from .rules import HouseRules, house_rules

GAME_OVER = "over"


@dataclass
class SetSlot:
    """SET 格：保存一個待發動的效果與其 SET 條件（滿足的回合結束才發動，覆蓋舊的）。"""
    do: list            # 發動時執行的 action 清單
    set_cond: dict | None
    source: str


@dataclass
class PlayerState:
    name: str
    deck: Deck
    hp: int
    heart: int = 0

    # 牌組剩餘頁面（以 index 指向 deck.pages）；不洗牌，順序即牌組順序，候選取剩餘前 3 頁
    pool: list[int] = field(default_factory=list)

    # 本回合開啟的頁面與其攻擊力（含修正）
    current_page: Page | None = None
    current_atk: int = 0

    # 對「尚未打出的頁面」的長期攻擊力修正：{牌組頁面 index: 修正值}。
    # 由角色能力（如「バトル開始時、手札・山札の雷見開きの攻+2」）寫入，打出該頁時計入，
    # 整場有效、不隨回合清除。見 effects._act_page_atk 與 engine._apply_pick。
    page_atk_mod: dict = field(default_factory=dict)

    # 肉体強化Lv（0〜BODY_LEVEL_MAX）：角色能力用的對局資源，整場累積、不隨回合清除。
    body_level: int = 0

    # 本回合暫時狀態（回合結束清除）
    shield: int = 0
    damage_cap: int | None = None       # 本回合受到的攻擊傷害上限
    immune_direct_le: int = 0           # 本回合不受 <= 此值的直接傷害
    dmg_taken_attack: int = 0           # 本回合受到的攻擊傷害總和（SET 條件用）
    dmg_dealt_attack: int = 0           # 本回合造成的攻擊傷害總和（SET 條件用）
    prev_dmg_taken_attack: int = 0      # 上一回合受到的攻擊傷害（「前のラウンドに受けた攻撃ダメージ」條件用）

    # 会心（クリティカル）／回避。觸發率與倍率是本專案自訂的，見 rules.py 與 data/house-rules.json。
    crit_rate_mod: int = 0              # 本回合卡片給的会心率加成（百分點累加，如「会心率+30%」）
    crit_zeroed: bool = False           # 本回合会心率被對手壓成 0（01-178R「相手の会心率を0にする」）
    evasion_zeroed: bool = False        # 本回合回避率被對手壓成 0（01-128R「相手の回避率を0にする」）
    crit_landed: bool = False           # 本回合自己的攻擊是否会心（キャンチョメ「戦う覚悟」用）
    prev_crit_landed: bool = False      # 上一回合是否会心（「会心が発生した次のラウンド中」條件用）

    # 延遲到下一回合的效果
    pending_start: list = field(default_factory=list)   # 下一回合開始時（心之力+1 後）執行
    pending_round: list = field(default_factory=list)   # 下一回合開牌後、效果前執行（多為攻擊力加成）

    set_slot: SetSlot | None = None
    guarantee_lucky: bool = False       # 常幸運狀態（這場）

    def reset_round_transient(self) -> None:
        self.shield = 0
        self.damage_cap = None
        self.immune_direct_le = 0
        self.dmg_taken_attack = 0
        self.dmg_dealt_attack = 0
        self.crit_rate_mod = 0
        self.crit_zeroed = False
        self.evasion_zeroed = False
        self.crit_landed = False


@dataclass
class Game:
    players: list[PlayerState]          # [0], [1]
    round: int = 0                      # 尚未開始為 0，第一回合為 1
    first: int = 0                      # 本回合先攻方 index
    phase: str = "await_pick"           # await_pick | over
    winner: int | None = None           # 0/1；平手為 None 且 phase==over 且 draw==True
    draw: bool = False
    seed: int = 0
    rng: random.Random = field(default_factory=random.Random)
    # 会心／回避的擲骰走**另一條** RNG 流，不與 game.rng 共用：共用的話，光是多擲一次骰
    # 就會把先後攻與幸運判定的結果整串位移，既有的固定 seed 測試會無故改變。
    # 兩條流都由同一個 seed 決定，可重放性不受影響。見 engine.new_game。
    combat_rng: random.Random = field(default_factory=random.Random)
    # 自訂規則數值（会心率、倍率、回避率）。原作查不到，由 data/house-rules.json 給。
    # lambda 不是多餘的：直接寫 house_rules 會讓 dataclass 記住當下那個函式物件，
    # 測試就換不掉它（tests/conftest.py 要把機率釘成 0 才能精確斷言傷害）。
    rules: HouseRules = field(default_factory=lambda: house_rules())
    log: list[dict] = field(default_factory=list)
    # 本回合雙方是否已選頁
    picks: list[int | None] = field(default_factory=lambda: [None, None])

    def opponent(self, i: int) -> int:
        return 1 - i

    def emit(self, kind: str, **data) -> None:
        # 每則事件附上當下完整盤面快照，供前端逐步重播（呼叫端若傳同名欄位則以其為準）。
        board = {
            "hps": [p.hp for p in self.players],
            "hearts": [p.heart for p in self.players],
            "shields": [p.shield for p in self.players],
            "atks": [p.current_atk for p in self.players],
            "sets": [p.set_slot is not None for p in self.players],
        }
        board.update(data)
        self.log.append({"round": self.round, "kind": kind, **board})

    @property
    def max_rounds(self) -> int:
        return MAX_ROUNDS
