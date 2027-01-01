"""頁面（見開き）與牌組模型，含組牌驗證。

規則（見 openspec specs/card-model、design 決策 5）：
- 頁面 = 左右各一張卡，左右顏色 MUST 一致（紅配紅 / 藍配藍）。
- 卡號尾碼決定位置：L 只能放左頁、R 只能放右頁，不可對調。
- 頁面攻擊力 = 左右卡 effective_atk 之和；左右為原生搭檔（nL + (n+1)R）時額外 +2。
- 牌組 = 頁面序列 + 一名**角色**，對戰最多 10 回合；頁面數需足以撐到第 10 回合。
  角色決定基本 HP，也決定可用卡：只能用該角色的專用卡（星框）＋通用卡（圓框）。
  見 characters.py 與 design 決策 11。
- 指定頁面（page_lock）是**組牌期的位置規則**：R{n} 標記的頁面須放在「第 n 回合抽到」的
  那一對頁。不洗牌 → 抽到的回合完全由位置決定，故這條在組牌時就能驗完，執行期不需再管。
  見 design 決策 10。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..paths import data_dir
from .cards import Card, card_db
from .characters import SIDES, Character, Skill, get_character
from .issues import Issue, RuleError, issue

MAX_ROUNDS = 10
CANDIDATES_PER_ROUND = 3
# 牌組固定 12 對頁、依牌組順序抽：開局手上為前 3 對頁，每回合打出 1 頁後依序補 1 頁，
# 故 12 = 初始 3 + 第 1~9 回合各補 1（共 9）；可讓 10 回合全程維持 3 個候選。
# 一般式：DECK_PAGES = CANDIDATES_PER_ROUND + MAX_ROUNDS - 1。
DECK_PAGES = CANDIDATES_PER_ROUND + MAX_ROUNDS - 1  # = 12
CONSECUTIVE_BONUS = 2

_NUM_RE = re.compile(r"^(\d+)-(\d+)([LR])?")


class DeckError(RuleError):
    """牌組不合法到連模型都組不出來（卡號不存在、對頁結構不對…）。

    理由的形式見 `issues.Issue`：帶 `code` 與具名值，不是某一種語言的句子。
    """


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
    def atk_parts(self) -> list[dict]:
        """頁面攻擊力的組成，供傷害推導逐項呈現。

        每一項是 `{kind, card?, value}`：左右兩張卡的卡面攻擊力與金色化加成各自成項，
        連號加成（若成立）再一項。相加即 `base_atk`——那條斷言是這個方法的意義所在，
        組成與加總各算各的話，推導就會說出一個與傷害對不上的故事。

        不帶 `after`（逐步累計值）：那要等推導組裝時才知道從哪個基準開始累。
        """
        parts: list[dict] = []
        for card in (self.left, self.right):
            parts.append({"kind": "card_atk", "card": card.number, "value": card.atk})
            if card.golden_atk_bonus:
                parts.append({"kind": "golden", "card": card.number,
                              "value": card.golden_atk_bonus})
        if self.consecutive:
            parts.append({"kind": "consecutive", "value": CONSECUTIVE_BONUS})
        return parts

    @property
    def base_atk(self) -> int:
        atk = self.left.effective_atk + self.right.effective_atk
        if self.consecutive:
            atk += CONSECUTIVE_BONUS
        return atk

    @property
    def hp_bonus(self) -> int:
        """本頁兩張卡帶給持有方的基本 HP 加成（金色化）。"""
        return self.left.hp_bonus + self.right.hp_bonus

    @property
    def cards(self) -> tuple[Card, Card]:
        return (self.left, self.right)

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


def page_is_buildable(page: Page) -> bool:
    """這一對頁與角色無關的那幾條規則都過得了嗎。

    卡號相鄰**不保證**組得成頁：卡池裡有 5 組連號但左右不同色的（`01-101L+01-102R`、
    `01-133L+01-134R`、`01-138L+01-139R`、`01-149L+01-150R`、`01-155L+01-156R`），
    它們永遠過不了 `page_color_mismatch`。自動組牌要先把這種排掉，否則每組一次就被
    驗證退一次。

    這裡只是 `validate_deck` 那幾條的前置篩選，不是另一套判斷：規則權威仍是
    `validate_deck`，`deckgen` 組完會再跑一次完整驗證。本函式漏判只會讓那次驗證
    擲錯，不會讓不合法的牌組出去。與角色有關的那條（專用卡歸屬）不在這裡——
    它要知道是誰的牌組。
    """
    return (page.color_ok and page.side_ok
            and page.left.implemented and page.right.implemented
            and not (page.left.page_lock and page.right.page_lock
                     and page.left.page_lock != page.right.page_lock))


def pair_owner(page: Page) -> str | None:
    """這一對頁屬於哪位角色（日文名）；兩張都是圓框通用卡時為 None。"""
    owners = {c.character for c in page.cards if c.exclusive}
    if len(owners) != 1:
        return None
    return next(iter(owners))


def native_pairs(db: dict[str, Card] | None = None) -> list[Page]:
    """卡池裡全部的原生搭檔（`nL` + `(n+1)R`），依左卡卡號排序。

    不做任何篩選——回傳的是卡池的結構事實，能不能用由呼叫端以 `page_is_buildable`
    與 `pair_owner` 決定。01- 彈有 78 組：五位角色各 9 組專用，其餘 33 組通用
    （其中 5 組左右不同色，組不成頁）。

    以卡號直接推出搭檔的卡號，不是兩層迴圈互比：後者在 180 張卡上要跑三萬多次
    `is_consecutive`，而答案本來就算得出來。
    """
    db = card_db() if db is None else db
    out: list[Page] = []
    for number, card in db.items():
        if card.side != "L":
            continue
        parts = _num_parts(number)
        if parts is None:
            continue
        issue_no, n, _ = parts
        width = len(number.split("-", 1)[1]) - 1        # 數字段的位數，補零要照原樣
        partner = f"{issue_no}-{n + 1:0{width}d}R"
        right = db.get(partner)
        if right is not None and is_consecutive(number, partner):
            out.append(Page(card, right))
    return sorted(out, key=lambda pg: pg.left.number)


def draw_round_of(index: int) -> int:
    """第 index 對頁（0-based）會在第幾回合被抽到。

    開局手上是前 CANDIDATES_PER_ROUND 對頁，之後每回合打出 1 頁、依序補 1 頁。
    因為不洗牌，抽到的回合與玩家怎麼選無關，完全由位置決定：
    index 0..C-1 都在第 1 回合（開局手牌），其後每往下一頁就晚一回合。
    """
    return max(1, index - CANDIDATES_PER_ROUND + 2)


def lock_round(lock: str | None) -> int | None:
    """指定頁面標記 → 它指定的回合（`FR` = 最後一回合）。無法辨識者回傳 None（不限制）。"""
    if lock is None:
        return None
    if lock == "FR":
        return MAX_ROUNDS
    m = re.fullmatch(r"R(\d+)", lock)
    return int(m.group(1)) if m else None


def required_index_for(lock: str) -> int | None:
    """指定頁面該放在牌組的第幾對頁（0-based）。第 1 回合的標記不唯一，回傳 None。"""
    rnd = lock_round(lock)
    if rnd is None or rnd <= 1:
        return None
    return rnd + CANDIDATES_PER_ROUND - 2


def make_page(left_no: str, right_no: str, db: dict[str, Card] | None = None) -> Page:
    db = card_db() if db is None else db
    for no in (left_no, right_no):
        if no not in db:
            raise DeckError("card_not_found", number=no)
    return Page(db[left_no], db[right_no])


@dataclass
class Deck:
    name: str
    pages: list[Page]
    character: Character
    # 掛在這副牌組上的角色能力：每側（mamodo／partner）恰好一個，見 characters.Skill
    skills: tuple = ()

    @property
    def base_hp(self) -> int:
        """對戰初始 HP = 角色基本 HP + 牌組中每張金色化卡的 +4。

        卡片本身沒有基本 HP（見 cards.GOLDEN_HP_BONUS 與 design 決策 11）。
        本復刻所有卡固定金色化 → 24 張全金 = +96。
        """
        return self.character.base_hp + sum(p.hp_bonus for p in self.pages)

    @property
    def golden_cards(self) -> int:
        """牌組裡金色化的卡有幾張——「編成された金色メモリー1枚につき」這類寫法的基數。

        本作全卡固定金色化（見 cards.GOLDEN_BY_DEFAULT），所以現在恆為 24（12 頁 ×2）。
        仍然逐張數而不是寫 24：金色化哪天變成可選的，這裡自動跟著變，卡片資料不必動。
        """
        return sum(1 for page in self.pages for card in page.cards if card.golden)


def validate_deck(deck: Deck) -> list[Issue]:
    """回傳組牌問題清單；空清單表示合法。

    回傳的是種類與具名值，不是句子——成句由呈現層依當前語言完成（design 決策 4）。
    """
    errors: list[Issue] = []
    n = len(deck.pages)
    if n != DECK_PAGES:
        errors.append(issue("deck_wrong_page_count", expected=DECK_PAGES, actual=n))
    # 角色能力：每側恰好一個，且須屬於本牌組的角色、且已實作
    per_side: dict[str, int] = {}
    for skill in deck.skills:
        per_side[skill.side] = per_side.get(skill.side, 0) + 1
        if deck.character.find_skill(skill.name_ja) is not skill:
            errors.append(issue("skill_not_on_character",
                                skill=skill.name_ja, character=deck.character.name_ja))
        if not skill.implemented:
            errors.append(issue("skill_unimplemented",
                                skill=skill.name_ja, why=skill.unimplemented))
    # 原作的組牌畫面沒有「不掛」這個選項：魔物側與搭檔側各一個，是組牌的一部分而非加分項。
    # 先前寫成「至多一個」，零能力的牌組因此驗得過——介面擋得住，匯入與舊存檔擋不住。
    for side in SIDES:
        count = per_side.get(side, 0)
        if count == 0:
            errors.append(issue("skill_side_missing", side=side))
        elif count > 1:
            errors.append(issue("skill_side_too_many", side=side, actual=count))
    # 同一張卡不得在一副牌組中出現兩次（card-model〈牌組中不得有重複的卡〉）。
    #
    # 為什麼擋在這裡而不是在產生牌組的地方避開：避開只讓「不重複」對自動產生的牌組成立，
    # 手組的與匯入的照樣過得了關。實測過——12 對頁全填同一對卡的牌組原本回傳 0 個錯誤、
    # 開得了局，而它每回合抽到同一頁、候選三組永遠是同一組，對局變成沒有選擇的儀式。
    #
    # 「24 張不重複」原本只寫在 card-content 對**預設牌組資料**的要求裡，那條管的是本專案
    # 出貨的那五副牌長什麼樣，管不到自訂牌組與外來匯入。規則要成立就得在組牌驗證裡。
    #
    # `pages` 去重後排序，`count` 另外給：同一對頁左右填了同一張卡時 pages 只有一個值，
    # 但那確實是出現兩次，少了 count 就說不清楚。
    where: dict[str, list[int]] = {}
    for i, page in enumerate(deck.pages):
        for card in page.cards:
            where.setdefault(card.number, []).append(i + 1)
    for number, at in where.items():
        if len(at) > 1:
            errors.append(issue("deck_duplicate_card", number=number,
                                count=len(at), pages=sorted(set(at))))
    for i, page in enumerate(deck.pages):
        # 角色限定：星框（exclusive）卡只能進它所屬角色的牌組；圓框通用卡不限。
        for card in page.cards:
            # 效果還沒實作完的卡不得進牌組：卡面印著效果、打出來卻不照辦，
            # 對局中就是個謊。與上面擋未實作角色能力的理由相同。
            if not card.implemented:
                errors.append(issue("card_unimplemented", page=i + 1, number=card.number,
                                    why=card.unimplemented or None))
            if not card.exclusive:
                continue
            if card.character is None:
                errors.append(issue("exclusive_card_without_character",
                                    page=i + 1, number=card.number))
            elif card.character != deck.character.name_ja:
                errors.append(issue("exclusive_card_other_character", page=i + 1,
                                    number=card.number, card_character=card.character,
                                    deck_character=deck.character.name_ja))
        if not page.color_ok:
            errors.append(issue("page_color_mismatch", page=i + 1,
                                left=page.left.number, left_color=page.left.color,
                                right=page.right.number, right_color=page.right.color))
        if not page.side_ok:
            errors.append(issue("page_side_wrong", page=i + 1,
                                left=page.left.number, right=page.right.number))
        # 左右兩張各自帶了不同的指定頁面 → 這一頁同時要放兩個位置，組不出來。
        # `Page.page_lock` 取左卡優先，不擋的話右卡那個限制會被靜默吃掉。
        if (page.left.page_lock and page.right.page_lock
                and page.left.page_lock != page.right.page_lock):
            errors.append(issue("page_lock_conflict", page=i + 1,
                                left=page.left.number, left_lock=page.left.page_lock,
                                right=page.right.number, right_lock=page.right.page_lock))
        # 指定頁面：R{n} 須放在「第 n 回合抽到」的那一對頁。不洗牌 → 位置決定抽到的回合。
        if page.page_lock:
            want = required_index_for(page.page_lock)
            if want is not None and want != i:
                errors.append(issue(
                    "page_lock_wrong_slot", page=i + 1, lock=page.page_lock,
                    expected_page=want + 1, expected_round=lock_round(page.page_lock),
                    actual_round=draw_round_of(i),
                    left=page.left.number, right=page.right.number))
    return errors


def deck_from_pairs(
    name: str,
    pairs: list[list[str]],
    character: Character | str,
    db: dict[str, Card] | None = None,
    skills: list[str] | tuple = (),
) -> Deck:
    db = card_db() if db is None else db
    ch = character if isinstance(character, Character) else get_character(character)
    pages = [make_page(a, b, db) for a, b in pairs]
    resolved: list[Skill] = []
    for name_ja in skills:
        skill = ch.find_skill(name_ja)
        if skill is None:
            raise DeckError("skill_not_on_character", skill=name_ja,
                            character=ch.name_ja,
                            available=[s.name_ja for s in ch.skills])
        resolved.append(skill)
    return Deck(name=name, pages=pages, character=ch, skills=tuple(resolved))


def load_deck(name: str, path: Path | None = None, db: dict[str, Card] | None = None) -> Deck:
    """載入 data/decks/<name>.json。

    格式：{"name": str, "character": "<角色 id>", "skills": ["<能力名>", ...],
          "pages": [["01-001L","01-002R"], ...]}
    `skills` 每側（mamodo／partner）恰好一個，名稱須在該角色的能力清單中。
    """
    path = path or (data_dir() / "decks" / f"{name}.json")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if "character" not in raw:
        raise DeckError("deck_missing_character", deck=name)
    return deck_from_pairs(raw.get("name", name), raw["pages"], raw["character"], db,
                           raw.get("skills", ()))


def list_decks(path: Path | None = None) -> list[str]:
    d = path or (data_dir() / "decks")
    if not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.json"))
