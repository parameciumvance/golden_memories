"""角色資料模型與載入器。

角色（魔物）是牌組的歸屬單位（見 openspec specs/card-model、design 決策 11）：
- 一副牌組 SHALL 選定一名角色。
- **基本 HP 屬於角色**（賈修／布拉葛／黃雷 150、蒂歐／凱喬美 100），卡片本身沒有基本 HP；
  牌組初始 HP = 角色基本 HP + 金色化加成（見 deck.Deck.base_hp）。
- 可用卡 = 該角色的專用卡（卡面星框，`Card.exclusive=True` 且 `character` 為該角色）
  ＋ 通用卡（卡面圓框，`Card.exclusive=False`）。

`character` 欄位在卡片資料中存日文角色名（與卡面一致，權威來源），中文譯名另放在
`data/cards.zh-TW.json` 的保留鍵 `_characters`。

角色特殊能力（skill，見 docs/skills-ja.md 的逐字轉錄）：
- 能力分兩側：`mamodo`（魔物）與 `partner`（書之持有者）。
- **一副牌組掛兩個能力：每側各一**（由原作操作畫面截圖還原），於 `Deck.skills` 指定。
- 能力本身就是效果 DSL，timing 為 `battleStart` / `roundStart` / `onReveal`（見 effects/）。
- 需要引擎尚未實作的機制者（如「会心」），資料照卡面原文保留，但標 `unimplemented`
  並禁止掛上牌組——不靜默當成無效果。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..paths import data_dir


SIDES = ("mamodo", "partner")
# 這裡曾有一張 SIDE_NAMES = {"mamodo": "魔物", ...}，為了不讓內部代號漏到玩家眼前
# （2026-12-21）。介面變成三語之後它就是放錯層：規則層回報 `mamodo`，要叫「魔物」、
# 「魔物」還是 Mamodo 由呈現層決定。見 add-trilingual-ui design 決策 4。


class CharacterDataError(ValueError):
    """角色資料不合法（缺必填欄位、重複 id 等）。"""


@dataclass(frozen=True)
class Skill:
    """角色特殊能力。`text_ja` 是權威原文，`effects` 是引擎實際解讀的效果 DSL。"""
    name_ja: str
    side: str                       # "mamodo" | "partner"
    owner_ja: str                   # 擁有者日文名（魔物名或搭檔名），供顯示
    text_ja: str                    # 權威來源：卡面／截圖原文
    effects: tuple = ()
    unimplemented: str | None = None   # 非 None＝需要引擎尚無的機制，不可掛上牌組
    notes: str | None = None

    @property
    def implemented(self) -> bool:
        return self.unimplemented is None


@dataclass(frozen=True)
class Character:
    id: str                    # ascii 代號，牌組檔與 API 以此指涉
    name_ja: str               # 日文角色名；卡片 `character` 欄位即存此值
    base_hp: int               # 角色基本 HP（牌組初始 HP 的底）
    partner_ja: str | None = None   # 書之持有者（供介面顯示，不影響規則）
    skills: tuple = ()              # tuple[Skill, ...]，兩側混在一起，以 side 區分
    # 頭像出處：原作沒有獨立的頭像素材，頭像就是專用卡卡面角落星框裡的那張臉。
    # 因此記成「哪張卡的哪一塊」：{"card": 卡號, "rect": [x, y, w, h]}，
    # rect 是相對卡圖寬高的比例（0〜1），與卡圖解析度無關，介面據此裁切顯示。
    avatar: dict | None = None          # 魔物側
    partner_avatar: dict | None = None  # 搭檔側
    notes: str | None = None

    def skills_of(self, side: str) -> tuple:
        return tuple(s for s in self.skills if s.side == side)

    def find_skill(self, name_ja: str) -> Skill | None:
        for s in self.skills:
            if s.name_ja == name_ja:
                return s
        return None


REQUIRED_FIELDS = ("id", "name_ja", "base_hp")
SKILL_REQUIRED_FIELDS = ("name_ja", "side", "text_ja")


def skill_from_dict(d: dict, owner_default: str) -> Skill:
    missing = [k for k in SKILL_REQUIRED_FIELDS if k not in d or d[k] is None]
    if missing:
        raise CharacterDataError(f"能力缺少必填欄位 {missing}: {d.get('name_ja', d)!r}")
    if d["side"] not in SIDES:
        raise CharacterDataError(f"{d['name_ja']}: side 必須是 {SIDES}，得到 {d['side']!r}")
    return Skill(
        name_ja=d["name_ja"],
        side=d["side"],
        owner_ja=d.get("owner_ja") or owner_default,
        text_ja=d["text_ja"],
        effects=tuple(d.get("effects") or ()),
        unimplemented=d.get("unimplemented"),
        notes=d.get("notes"),
    )


def _avatar_from_dict(a: dict | None, cid: str, field: str) -> dict | None:
    """驗證頭像出處。資料錯了要當場報，不能讓介面默默顯示一塊錯的卡圖。"""
    if a is None:
        return None
    card = a.get("card")
    rect = a.get("rect")
    if not card or not isinstance(rect, (list, tuple)) or len(rect) != 4:
        raise CharacterDataError(f"{cid}.{field}: 需要 card 與長度 4 的 rect，得到 {a!r}")
    rect = [float(v) for v in rect]
    x, y, w, h = rect
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1 and x + w <= 1 and y + h <= 1):
        raise CharacterDataError(f"{cid}.{field}: rect 必須是落在卡圖內的比例值，得到 {rect!r}")
    return {"card": card, "rect": rect}


def character_from_dict(d: dict) -> Character:
    missing = [k for k in REQUIRED_FIELDS if k not in d or d[k] is None]
    if missing:
        raise CharacterDataError(f"角色缺少必填欄位 {missing}: {d.get('id', d)!r}")
    if not isinstance(d["base_hp"], int) or d["base_hp"] <= 0:
        raise CharacterDataError(f"{d['id']}: base_hp 必須是正整數，得到 {d['base_hp']!r}")
    skills = []
    seen: set[str] = set()
    for sd in d.get("skills") or ():
        owner_default = d["name_ja"] if sd.get("side") == "mamodo" else (d.get("partner_ja") or "")
        skill = skill_from_dict(sd, owner_default)
        if skill.name_ja in seen:
            raise CharacterDataError(f"{d['id']}: 重複能力名 {skill.name_ja}")
        seen.add(skill.name_ja)
        skills.append(skill)
    return Character(
        id=d["id"],
        name_ja=d["name_ja"],
        base_hp=d["base_hp"],
        partner_ja=d.get("partner_ja"),
        skills=tuple(skills),
        avatar=_avatar_from_dict(d.get("avatar"), d["id"], "avatar"),
        partner_avatar=_avatar_from_dict(d.get("partner_avatar"), d["id"], "partner_avatar"),
        notes=d.get("notes"),
    )


def load_characters(path: Path | None = None) -> dict[str, Character]:
    """載入 data/characters.json（角色物件陣列）→ {id: Character}。"""
    path = path or (data_dir() / "characters.json")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise CharacterDataError("characters.json 必須是角色物件陣列")
    db: dict[str, Character] = {}
    names: set[str] = set()
    for d in raw:
        ch = character_from_dict(d)
        if ch.id in db:
            raise CharacterDataError(f"重複角色 id：{ch.id}")
        if ch.name_ja in names:
            raise CharacterDataError(f"重複角色名：{ch.name_ja}")
        db[ch.id] = ch
        names.add(ch.name_ja)
    return db


@lru_cache(maxsize=1)
def character_db() -> dict[str, Character]:
    return load_characters()


def get_character(ref: str, db: dict[str, Character] | None = None) -> Character:
    """以 id 或日文角色名取角色；找不到時 raise CharacterDataError。"""
    db = character_db() if db is None else db
    if ref in db:
        return db[ref]
    for ch in db.values():
        if ch.name_ja == ref:
            return ch
    raise CharacterDataError(f"找不到角色 {ref!r}（可用：{sorted(db)}）")
