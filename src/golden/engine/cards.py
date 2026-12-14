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

# 稀有度基本 HP 貢獻（見 openspec design 決策 5：初始 HP 以教學畫面 180-220 量級校準）。
# 每張卡依稀有度提供基本 HP，一副牌組初始 HP = 各卡貢獻總和(+金色化)。
# 一副 ~12 頁(24 張)約落在 170-220，符合教學畫面的 182 / 222。
RARITY_BASE_HP = {"legend": 10, "sr": 9, "r": 8, "c": 7}
GOLDEN_HP_BONUS = 4   # 金色化：基本 HP +4
GOLDEN_ATK_BONUS = 1  # 金色化：攻擊力 +1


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
    character: str | None
    attribute: str | None    # 雷 | 重力 | 格鬥 | 守護 | ... | None
    effect_ja: str           # 權威效果文
    effect_icon: str | None
    effects: tuple = field(default=())  # 效果 DSL（list[dict]）
    page_lock: str | None = None        # "R7" | "FR" | None（指定頁面）
    golden: bool = False
    notes: str | None = None

    @property
    def side(self) -> str | None:
        """卡號尾碼決定這張卡只能放左頁（"L"）或右頁（"R"）。非 L/R 結尾回傳 None。"""
        s = self.number[-1:] if self.number else ""
        return s if s in SIDES else None

    @property
    def base_hp(self) -> int:
        hp = RARITY_BASE_HP.get(self.rarity, 12)
        return hp + (GOLDEN_HP_BONUS if self.golden else 0)

    @property
    def effective_atk(self) -> int:
        return self.atk + (GOLDEN_ATK_BONUS if self.golden else 0)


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
        golden=bool(d.get("golden", False)),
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
