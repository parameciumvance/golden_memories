"""角色資料模型與載入器。

角色（魔物）是牌組的歸屬單位（見 openspec specs/card-model、design 決策 11）：
- 一副牌組 SHALL 選定一名角色。
- **基本 HP 屬於角色**（賈修／布拉葛／黃雷 150、蒂歐／凱喬美 100），卡片本身沒有基本 HP；
  牌組初始 HP = 角色基本 HP + 金色化加成（見 deck.Deck.base_hp）。
- 可用卡 = 該角色的專用卡（卡面星框，`Card.exclusive=True` 且 `character` 為該角色）
  ＋ 通用卡（卡面圓框，`Card.exclusive=False`）。

`character` 欄位在卡片資料中存日文角色名（與卡面一致，權威來源），中文譯名另放在
`data/cards.zh-TW.json` 的保留鍵 `_characters`。

角色特殊能力（skill）尚未轉錄：參考資料夾的 SKILL 目錄只有圖片、尚未取得本機副本，
故此處 `skill` 一律為 None，引擎不施加任何角色能力。見 TODO.md。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..paths import data_dir


class CharacterDataError(ValueError):
    """角色資料不合法（缺必填欄位、重複 id 等）。"""


@dataclass(frozen=True)
class Character:
    id: str                    # ascii 代號，牌組檔與 API 以此指涉
    name_ja: str               # 日文角色名；卡片 `character` 欄位即存此值
    base_hp: int               # 角色基本 HP（牌組初始 HP 的底）
    partner_ja: str | None = None   # 書之持有者（供介面顯示，不影響規則）
    skill: dict | None = None       # 角色特殊能力；尚未轉錄，目前一律 None
    notes: str | None = None


REQUIRED_FIELDS = ("id", "name_ja", "base_hp")


def character_from_dict(d: dict) -> Character:
    missing = [k for k in REQUIRED_FIELDS if k not in d or d[k] is None]
    if missing:
        raise CharacterDataError(f"角色缺少必填欄位 {missing}: {d.get('id', d)!r}")
    if not isinstance(d["base_hp"], int) or d["base_hp"] <= 0:
        raise CharacterDataError(f"{d['id']}: base_hp 必須是正整數，得到 {d['base_hp']!r}")
    return Character(
        id=d["id"],
        name_ja=d["name_ja"],
        base_hp=d["base_hp"],
        partner_ja=d.get("partner_ja"),
        skill=d.get("skill"),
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
