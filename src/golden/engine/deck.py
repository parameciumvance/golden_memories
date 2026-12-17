"""頁面（見開き）與牌組模型，含組牌驗證。

規則（見 openspec specs/card-model、design 決策 5）：
- 頁面 = 左右各一張卡，左右顏色 MUST 一致（紅配紅 / 藍配藍）。
- 卡號尾碼決定位置：L 只能放左頁、R 只能放右頁，不可對調。
- 頁面攻擊力 = 左右卡 effective_atk 之和；左右為原生搭檔（nL + (n+1)R）時額外 +2。
- 牌組 = 頁面序列，對戰最多 10 回合；頁面數需足以撐到第 10 回合。
- 指定頁面（page_lock）不在此驗證：牌組位置不等於打出的回合（抽牌是「剩餘前 3 頁選 1」），
  且引擎會在指定回合把該頁提權進候選，位置因此無關。規則只在 engine.legal_picks 判定。
  見 design 決策 10。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..paths import data_dir
from .cards import Card, card_db

MAX_ROUNDS = 10
CANDIDATES_PER_ROUND = 3
# 牌組固定 12 對頁、依牌組順序抽：開局手上為前 3 對頁，每回合打出 1 頁後依序補 1 頁，
# 故 12 = 初始 3 + 第 1~9 回合各補 1（共 9）；可讓 10 回合全程維持 3 個候選。
# 一般式：DECK_PAGES = CANDIDATES_PER_ROUND + MAX_ROUNDS - 1。
DECK_PAGES = CANDIDATES_PER_ROUND + MAX_ROUNDS - 1  # = 12
CONSECUTIVE_BONUS = 2

_NUM_RE = re.compile(r"^(\d+)-(\d+)([LR])?")


class DeckError(ValueError):
    """牌組不合法。"""


def _num_parts(number: str) -> tuple[str, int, str | None] | None:
    m = _NUM_RE.match(number)
    if not m:
        return None
    return m.group(1), int(m.group(2)), m.group(3)


def is_consecutive(left_no: str, right_no: str) -> bool:
    """左右兩卡是否為「原生搭檔」：同彈、左為 nL 且右為 (n+1)R。

    卡池中每張 L 卡都與緊接的下一號 R 卡成對（001L+002R、019L+020R…），連号 +2 即是
    給這組原生搭檔的獎勵。故本判定有方向性：數字相鄰但方向相反的組合（如 093L+092R、
    179L+178R）不算連号。（使用者 2026-12-15 拍板；見 design Resolved。）
    """
    pl, pr = _num_parts(left_no), _num_parts(right_no)
    if not pl or not pr:
        return False
    if pl[2] != "L" or pr[2] != "R":
        return False
    return pl[0] == pr[0] and pr[1] == pl[1] + 1


@dataclass(frozen=True)
class Page:
    left: Card
    right: Card

    @property
    def color(self) -> str:
        return self.left.color

    @property
    def color_ok(self) -> bool:
        return self.left.color == self.right.color

    @property
    def side_ok(self) -> bool:
        """左頁須放 L 卡、右頁須放 R 卡（卡號尾碼決定，不可對調）。"""
        return self.left.side == "L" and self.right.side == "R"

    @property
    def consecutive(self) -> bool:
        return is_consecutive(self.left.number, self.right.number)

    @property
    def base_atk(self) -> int:
        atk = self.left.effective_atk + self.right.effective_atk
        if self.consecutive:
            atk += CONSECUTIVE_BONUS
        return atk

    @property
    def base_hp(self) -> int:
        return self.left.base_hp + self.right.base_hp

    @property
    def effects(self) -> list:
        """頁面效果 = 左卡效果（左→右）後接右卡效果，附來源卡號。"""
        out = []
        for card in (self.left, self.right):
            for eff in card.effects:
                out.append({**eff, "_source": card.number})
        return out

    @property
    def page_lock(self) -> str | None:
        return self.left.page_lock or self.right.page_lock

    def __repr__(self) -> str:  # pragma: no cover - 便於除錯
        return f"Page({self.left.number}+{self.right.number}, {self.color}, atk={self.base_atk})"


def make_page(left_no: str, right_no: str, db: dict[str, Card] | None = None) -> Page:
    db = card_db() if db is None else db
    for no in (left_no, right_no):
        if no not in db:
            raise DeckError(f"找不到卡號 {no}")
    return Page(db[left_no], db[right_no])


@dataclass
class Deck:
    name: str
    pages: list[Page]

    @property
    def base_hp(self) -> int:
        return sum(p.base_hp for p in self.pages)


def validate_deck(deck: Deck) -> list[str]:
    """回傳錯誤訊息清單；空清單表示合法。"""
    errors: list[str] = []
    n = len(deck.pages)
    if n != DECK_PAGES:
        errors.append(f"牌組須固定 {DECK_PAGES} 對頁，目前 {n} 頁")
    for i, page in enumerate(deck.pages):
        if not page.color_ok:
            errors.append(
                f"第 {i + 1} 頁顏色不一致：{page.left.number}({page.left.color}) "
                f"+ {page.right.number}({page.right.color})"
            )
        if not page.side_ok:
            errors.append(
                f"第 {i + 1} 頁左右位置錯誤：左頁須為 L 卡、右頁須為 R 卡"
                f"（左={page.left.number}, 右={page.right.number}）"
            )
    # 指定頁面：同一個指定回合只打得出一頁（其餘在該回合之外會被候選過濾掉而成為死頁），
    # 故組牌期唯一要擋的是「同一回合鎖了兩頁以上」，而不是該頁放在牌組的哪個位置。
    by_lock: dict[str, list[int]] = {}
    for i, page in enumerate(deck.pages):
        if page.page_lock:
            by_lock.setdefault(page.page_lock, []).append(i + 1)
    for lock, where in sorted(by_lock.items()):
        if len(where) > 1:
            errors.append(
                f"指定頁面 {lock} 有 {len(where)} 頁（第 {'、'.join(map(str, where))} 頁）："
                f"同一指定回合只打得出一頁，其餘將成為死頁"
            )
    return errors


def deck_from_pairs(name: str, pairs: list[list[str]], db: dict[str, Card] | None = None) -> Deck:
    db = card_db() if db is None else db
    pages = [make_page(a, b, db) for a, b in pairs]
    return Deck(name=name, pages=pages)


def load_deck(name: str, path: Path | None = None, db: dict[str, Card] | None = None) -> Deck:
    """載入 data/decks/<name>.json：{"name": str, "pages": [["01-001L","01-002R"], ...]}。"""
    path = path or (data_dir() / "decks" / f"{name}.json")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return deck_from_pairs(raw.get("name", name), raw["pages"], db)


def list_decks(path: Path | None = None) -> list[str]:
    d = path or (data_dir() / "decks")
    if not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.json"))
