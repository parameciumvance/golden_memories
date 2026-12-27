"""卡片（回憶）資料模型與載入器。

權威來源為日文效果文 effect_ja；effects 欄位是引擎實際解讀的效果 DSL（見 effects/）。
卡圖不在此載入（走 volume，見 paths.resolve_assets）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..paths import data_dir

COLORS = ("red", "blue")
RARITIES = ("legend", "sr", "r", "c")
# 卡號尾碼 = 該卡在見開き中的固定位置：L 只能放左頁、R 只能放右頁（見 specs/card-model）。
SIDES = ("L", "R")

# 基本 HP 屬於**角色**而非卡片（見 engine/characters.py、design 決策 11）：
# 牌組初始 HP = 角色基本 HP + 金色化加成，卡片本身不提供基本 HP。
GOLDEN_HP_BONUS = 4   # 金色化：每張金色化卡讓持有方基本 HP +4
GOLDEN_ATK_BONUS = 1  # 金色化：攻擊力 +1

# 卡面效果框明寫這四個字＝原作說這張卡沒有效果，不是我們還沒實作。
NO_EFFECT_JA = "効果なし。"
# 本復刻拿掉練級要素 → 所有卡固定金色化（使用者 2026-12-18 拍板）。
GOLDEN_BY_DEFAULT = True


class CardDataError(ValueError):
    """卡片資料不合法（缺必填欄位、值域錯誤等）。"""


@dataclass(frozen=True)
class Card:
    number: str              # 卡號，如 "01-002R"
    name_ja: str
    color: str               # "red" | "blue"
    atk: int                 # 基礎攻擊力（未含金色化）
    rarity: str              # legend | sr | r | c
    exclusive: bool          # True=星框角色專用，False=圓框通用
    # 所屬角色（日文名）＝牌組歸屬，只有專用卡（星框，exclusive=True）才有。
    # 通用卡（圓框）SHALL 為 None：卡面上畫了誰不構成歸屬，標上去只會誤導。
    character: str | None
    attribute: str | None    # 雷 | 重力 | 格鬥 | 守護 | ... | None
    effect_ja: str           # 權威效果文
    effect_icon: str | None
    effects: tuple = field(default=())  # 效果 DSL（list[dict]）
    page_lock: str | None = None        # "R7" | "FR" | None（指定頁面）
    golden: bool = GOLDEN_BY_DEFAULT
    # 非 None＝`effects` 尚未完整表達 `effect_ja`，值為缺什麼的說明。
    # 只在「效果寫了一半」時需要手動標：整條都沒實作（effects 為空）看得出來，
    # 實作了一部分卻看不出來——那種卡若進了牌組，打出來會比卡面寫的弱或強。
    # 與 characters.Skill.unimplemented 同一套作法。
    unimplemented: str | None = None
    notes: str | None = None

    @property
    def side(self) -> str | None:
        """卡號尾碼決定這張卡只能放左頁（"L"）或右頁（"R"）。非 L/R 結尾回傳 None。"""
        s = self.number[-1:] if self.number else ""
        return s if s in SIDES else None

    @property
    def hp_bonus(self) -> int:
        """這張卡對持有方基本 HP 的貢獻：只有金色化加成，沒有稀有度基本值。"""
        return GOLDEN_HP_BONUS if self.golden else 0

    @property
    def golden_atk_bonus(self) -> int:
        """金色化給這張卡的攻擊力加成。

        `atk` 是卡面值、這裡是加成，兩者相加即 `effective_atk`——傷害推導要把它們
        分開列出（`battle-engine`〈攻擊傷害的推導過程隨事件留存〉）。分開的是**說法**，
        不是算法：`effective_atk` 的值與語意都沒變。
        """
        return GOLDEN_ATK_BONUS if self.golden else 0

    @property
    def effective_atk(self) -> int:
        return self.atk + self.golden_atk_bonus

    @property
    def implemented(self) -> bool:
        """`effects` 是否完整表達了 `effect_ja`。

        兩種未實作都算：手動標了 `unimplemented`（實作了一半），
        或卡面寫了效果而 `effects` 是空的（整條都還沒做）。
        卡面明寫「効果なし」的卡沒有效果可實作，不在此列。
        """
        if self.unimplemented is not None:
            return False
        return not (self.effect_ja and self.effect_ja != NO_EFFECT_JA and not self.effects)


REQUIRED_FIELDS = ("number", "name_ja", "color", "atk", "rarity")


def card_from_dict(d: dict) -> Card:
    missing = [k for k in REQUIRED_FIELDS if k not in d or d[k] is None]
    if missing:
        raise CardDataError(f"卡片缺少必填欄位 {missing}: {d.get('number', d)!r}")
    if not d["number"].endswith(SIDES):
        raise CardDataError(
            f"{d['number']}: 卡號尾碼須為 L（限左頁）或 R（限右頁）"
        )
    color = d["color"]
    if color not in COLORS:
        raise CardDataError(f"{d['number']}: color 必須是 {COLORS}，得到 {color!r}")
    if d["rarity"] not in RARITIES:
        raise CardDataError(f"{d['number']}: rarity 必須是 {RARITIES}，得到 {d['rarity']!r}")
    if not isinstance(d["atk"], int):
        raise CardDataError(f"{d['number']}: atk 必須是整數，得到 {d['atk']!r}")
    return Card(
        number=d["number"],
        name_ja=d["name_ja"],
        color=color,
        atk=d["atk"],
        rarity=d["rarity"],
        exclusive=bool(d.get("exclusive", False)),
        character=d.get("character"),
        attribute=d.get("attribute"),
        effect_ja=d.get("effect_ja", ""),
        effect_icon=d.get("effect_icon"),
        effects=tuple(d.get("effects", ())),
        page_lock=d.get("page_lock"),
        golden=bool(d.get("golden", GOLDEN_BY_DEFAULT)),
        unimplemented=d.get("unimplemented"),
        notes=d.get("notes"),
    )


def load_cards(path: Path | None = None) -> dict[str, Card]:
    """載入 data/cards.json（卡物件陣列）→ {number: Card}。重複卡號視為資料錯誤。"""
    path = path or (data_dir() / "cards.json")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise CardDataError("cards.json 必須是卡物件陣列")
    db: dict[str, Card] = {}
    for d in raw:
        card = card_from_dict(d)
        if card.number in db:
            raise CardDataError(f"重複卡號：{card.number}")
        db[card.number] = card
    return db


@lru_cache(maxsize=1)
def card_db() -> dict[str, Card]:
    return load_cards()
