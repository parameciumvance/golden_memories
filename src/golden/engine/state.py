"""對戰狀態模型（純資料）。引擎在此之上做結算；所有隨機經 Game.rng（seeded，可重放）。"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .deck import MAX_ROUNDS, Deck, Page
from .rules import HouseRules, house_rules

GAME_OVER = "over"

# 心之力每回合的增量。抽成常數不是為了讓它可調——它就是 1——而是為了讓規則說明
# 有一個具名的來源可引用，不必在三種語言的說明文裡各打一次數字。
HEART_PER_ROUND = 1


@dataclass
class SetSlot:
    """SET 格：保存一個待發動的效果與其 SET 條件（滿足的回合結束才發動，覆蓋舊的）。"""
    do: list            # 發動時執行的 action 清單
    set_cond: dict | None
    source: str
    # 登記在第幾回合。「1ラウンド経過すると発動」（01-068R）、「3ラウンド経過したとき発動」
    # （01-124R）要的就是「登記後過了幾回合」，不記下這個就算不出來。
    # 0 代表沒記（舊資料／測試直接構造），此時 roundsSinceSet 一律回 0。
    registered_round: int = 0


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

    # 本回合攻擊力被效果改動的軌跡，供傷害推導逐項呈現：
    # [{kind:"effect", op, value, before, after, card?/skill?, clamped?}, ...]。
    # 只記「真的改變了數字」的那些——沒改到就不是這個數字的來歷。
    # 回合結束清除（reset_round_transient）。推導的正確性不依賴事件有沒有被誰吞掉，
    # 所以這份軌跡與 atk_change 事件是兩回事，各自獨立。
    atk_trace: list = field(default_factory=list)
    # 開牌當下、效果還沒動手之前的攻擊力組成（左右卡、金色化、連號、角色能力的長期修正）。
    # 在開牌時算好留底，而不是攻擊時回頭重算：那時 pool 已經把這一頁移走了。
    atk_base_parts: list = field(default_factory=list)

    # 對「尚未打出的頁面」的長期攻擊力修正：{牌組頁面 index: 修正值}。
    # 由角色能力（如「バトル開始時、手札・山札の雷見開きの攻+2」）寫入，打出該頁時計入，
    # 整場有效、不隨回合清除。見 effects._act_page_atk 與 engine._apply_pick。
    page_atk_mod: dict = field(default_factory=dict)
    # 同一批修正的來源：{牌組頁面 index: [{value, card?/skill?}, ...]}。
    # page_atk_mod 只存加總後的數字，推導要說得出「蒂歐的能力 −1」是誰給的。
    # 與 page_atk_mod 同樣整場有效，不隨回合清除。
    page_atk_sources: dict = field(default_factory=dict)

    # 肉体強化Lv（0〜BODY_LEVEL_MAX）：角色能力用的對局資源，整場累積、不隨回合清除。
    body_level: int = 0

    # 本回合暫時狀態（回合結束清除）
    shield: int = 0
    # 開牌當下的攻擊力（含角色能力對該頁的長期修正），供「攻が初期値より低いとき」（01-177L）比對。
    # 與「被對手的效果扣過」（atk_cut_by_opponent）不是同一件事：這裡不問是誰弄低的。
    round_initial_atk: int = 0
    damage_cap: int | None = None       # 本回合受到的攻擊傷害上限
    immune_direct_le: int = 0           # 本回合不受 <= 此值的直接傷害
    dmg_taken_attack: int = 0           # 本回合受到的攻擊傷害總和（SET 條件用）
    dmg_dealt_attack: int = 0           # 本回合造成的攻擊傷害總和（SET 條件用）
    prev_dmg_taken_attack: int = 0      # 上一回合受到的攻擊傷害（「前のラウンドに受けた攻撃ダメージ」條件用）

    # 心之力的單回合修正：持久值（heart）之外，只在本回合算數的加減與天花板。
    # 「このラウンド中 心+5」（01-003L）、「このラウンド中、相手の心-2」（01-122R）是前者，
    # 「このラウンド中 相手の心の最大値は15になる」（01-144R）是後者。
    # 讀的時候一律走 effective_heart，持久值與修正量不會各讀各的。
    heart_round_mod: int = 0
    heart_round_cap: int | None = None

    # 單回合的「這件事不准發生」旗標。卡面寫「このラウンド中 …しない／できない」的都走這組，
    # 由 effects._act_block 設、由被封鎖的那個動作自己檢查（見 effects._BLOCKS）。
    no_heal: bool = False                   # ♡は回復しない（01-119L、01-147L）
    no_heart_down_by_opponent: bool = False  # 相手の効果で心は下がらない（01-154L）
    no_atk_down_by_opponent: bool = False    # 相手の効果で攻は下がらない（01-164R）
    # このラウンド中 自分の攻は変化しない（01-091L）。上面那條只擋「對手造成的調降」，
    # 這條擋的是**任何來源的任何變動**，自己的加攻與排程進來的加成都算，所以不是同一個旗標。
    no_atk_change: bool = False
    # 本回合「我的攻擊力被對手的效果扣過」（01-162R 的 SET 條件要偵測這件事）。
    atk_cut_by_opponent: bool = False

    # 会心（クリティカル）／回避。觸發率與倍率是本專案自訂的，見 rules.py 與 data/house-rules.json。
    crit_rate_mod: int = 0              # 本回合卡片給的会心率加成（百分點累加，如「会心率+30%」）
    crit_zeroed: bool = False           # 本回合会心率被對手壓成 0（01-178R「相手の会心率を0にする」）
    evasion_zeroed: bool = False        # 本回合回避率被對手壓成 0（01-128R「相手の回避率を0にする」）
    crit_landed: bool = False           # 本回合自己的攻擊是否会心（キャンチョメ「戦う覚悟」用）
    prev_crit_landed: bool = False      # 上一回合是否会心（「会心が発生した次のラウンド中」條件用）

    # 延遲到之後回合的效果
    pending_start: list = field(default_factory=list)   # 下一回合開始時（心之力+1 後）執行
    # 指定回合開牌後、效果前執行（多為攻擊力加成），key 為**絕對回合數**。
    # 「次のラウンド中 攻+20」存 game.round+1，「ラウンド7の攻+10」（01-005L）直接存 7——
    # 兩種寫法同一個佇列，不長成兩套。見 effects._act_schedule。
    pending_round: dict[int, list] = field(default_factory=dict)

    set_slot: SetSlot | None = None
    guarantee_lucky: bool = False       # 常幸運狀態（這場）
    # 單回合的幸運狀態（「次のラウンド中 幸運状態になる」：01-063L、01-068R、01-101L）。
    # 與 guarantee_lucky 分開存，否則設過一次就再也分不出該不該清掉。
    guarantee_lucky_round: bool = False

    @property
    def effective_heart(self) -> int:
        """本回合實際算數的心之力：持久值 + 單回合修正，再套本回合的天花板，夾 0。

        條件判定、perN 的基數都只讀這一個——「條件看得到、扣的時候看不到」那種
        不一致，就是因為有兩個地方各自讀心之力。心之力動作改的是持久值 `heart`，
        單回合的加減記在 `heart_round_mod`，兩者在這裡才合流。
        """
        value = self.heart + self.heart_round_mod
        if self.heart_round_cap is not None:
            value = min(value, self.heart_round_cap)
        return max(0, value)

    def lose_hp(self, value: int) -> None:
        """扣 HP，下限 0。

        HP 低於 0 在規則裡沒有意義——歸零就是敗北，再往下沒有任何卡、能力或結算
        讀得到它。夾在這裡而不是顯示層：事件（`attack`／`direct_damage` 都帶
        `hp=`）與對戰紀錄同樣會把它呈現出來，只擋畫面等於只擋了其中一處。

        夾的是扣完之後的 HP，不是傷害值本身：`dmg_taken_attack` 這類統計仍記名目
        傷害，否則「受到 40 以上的攻擊傷害時發動」在致命一擊上會突然不成立。
        """
        self.hp = max(0, self.hp - value)

    def reset_round_transient(self) -> None:
        self.atk_trace = []
        self.atk_base_parts = []
        self.shield = 0
        self.damage_cap = None
        self.immune_direct_le = 0
        self.dmg_taken_attack = 0
        self.dmg_dealt_attack = 0
        self.crit_rate_mod = 0
        self.crit_zeroed = False
        self.evasion_zeroed = False
        self.crit_landed = False
        self.round_initial_atk = 0
        self.heart_round_mod = 0
        self.heart_round_cap = None
        self.no_heal = False
        self.no_heart_down_by_opponent = False
        self.no_atk_down_by_opponent = False
        self.no_atk_change = False
        self.atk_cut_by_opponent = False
        self.guarantee_lucky_round = False


@dataclass
class Game:
    players: list[PlayerState]          # [0], [1]
    round: int = 0                      # 尚未開始為 0，第一回合為 1
    first: int = 0                      # 本回合先攻方 index
    phase: str = "await_pick"           # await_pick | over
    winner: int | None = None           # 0/1；平手為 None 且 phase==over 且 draw==True
    draw: bool = False
    seed: int = 0
    # 當下正在執行的效果來源（卡號或角色能力名）。傷害推導要說得出「是哪張卡改的」，
    # 而 action 層拿不到 effect 的 _source——與其把 source 參數穿過四十個 _act_*，
    # 不如在這裡放一份當下的來源，由 effects.sourced() 以 try/finally 維護。
    # 排程的動作離開原本的效果之後才執行，來源另外黏在動作上（見 effects._schedule）。
    source_card: str | None = None
    source_skill: str | None = None
    # 下一回合開始時不互換先後攻（「次のラウンド開始時 先攻後攻は入れ替わらない」：
    # 01-139R、01-173R）。由 _start_round 在換邊前檢查並消耗掉——放在 Game 上是因為
    # 先後攻本來就是對局層級的東西，不屬於任何一方。
    keep_turn_order_next: bool = False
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
            "hearts": [p.effective_heart for p in self.players],
            "shields": [p.shield for p in self.players],
            "atks": [p.current_atk for p in self.players],
            # 本回合開牌時的攻擊力（已含金色化與連號）。讀取方拿它與 atks 比，
            # 就知道這一頁的攻擊力是被效果調高還是調低——不必自己記住開牌那一則
            # 事件的值。前端若改用「記住 reveal 的 atks」，就得跟著事件順序維護
            # 一份狀態，而重連的客戶端根本沒有 reveal 可記。
            "base_atks": [p.round_initial_atk for p in self.players],
            "sets": [p.set_slot is not None for p in self.players],
        }
        board.update(data)
        self.log.append({"round": self.round, "kind": kind, **board})

    @property
    def max_rounds(self) -> int:
        return MAX_ROUNDS
