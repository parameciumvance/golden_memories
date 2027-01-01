"""隨機組一副牌組。

為什麼不是「隨便湊 12 對頁就好」：`validate_deck` 的下限比直覺鬆得多——它不要求任何
一頁是原生搭檔，也不管整副牌有幾張與這個角色有關。照下限亂湊會組出能開局、但沒有
任何人會帶去打的牌（整副零連號加成、四處都是別人的通用卡）。

所以這裡另外守一套組成政策，目標是讓組出來的牌**像是人組的**。政策照本專案五副預設
牌組的組法（見 `data/decks/*.json` 的 `_note`），但有一處刻意不照抄：專用組的數量。

    預設牌組：「原生搭檔用滿指定頁面允許的組數」→ 今天恰好是 8
    這裡    ：專用至少 6、通用至少 3 → 專用 6~9 浮動

「用滿」在今天等於 8，是因為每位角色的 9 組專用裡剛好有兩組搶同一個標記（同一個標記
在一副牌裡只能出現一頁，標記直接決定槽位）。那是巧合不是規則：卡池再長一彈，用滿就
會把通用組擠到零，而且那時每一副組出來的牌都會長得一樣——稀缺性沒了，隨機也就沒了。

規則權威仍然是 `validate_deck`。這裡只是「怎麼組」，不是「什麼合法」；組完由呼叫端
（API）照常跑一次完整驗證，不因為是自己產生的就放行。
"""

from __future__ import annotations

import random

from .cards import Card, card_db
from .characters import SIDES, Character, character_db, get_character
from .deck import (DECK_PAGES, Deck, Page, native_pairs, page_is_buildable, pair_owner,
                   required_index_for)

# 專用組至少 6 頁：少於一半就認不出這是誰的牌組。
MIN_EXCLUSIVE = 6
# 通用組至少 3 頁：這條才是上限的真正用意——無論卡池怎麼長，通用卡都還有位置。
# 等價於「專用至多 9」，但把意圖寫在名字裡。
MIN_GENERIC = 3


def _rng_of(rng: random.Random | int | None) -> random.Random:
    """吃 `Random` 或種子，一律回傳自己的 `Random`。

    不碰 `random` 模組的全域狀態：引擎的可重播性建立在「亂數只從傳進來的那一個來」，
    而全域狀態會被同一個行程裡的任何人改掉。
    """
    if isinstance(rng, random.Random):
        return rng
    return random.Random(rng)


def _locked(page: Page) -> str | None:
    """這一頁是否被指定頁面釘在某個槽位；釘不住的（如 R1）視同沒釘。"""
    lock = page.page_lock
    if lock is None or required_index_for(lock) is None:
        return None
    return lock


def _pick_exclusive(pairs: list[Page], rng: random.Random) -> list[Page]:
    """選出這副牌的專用組。

    帶指定頁面標記的全部必進——量過五位角色，它們包辦了該角色攻擊力的前二／前三
    （唯一的例外是ティオ），而且釘的正好是 R6~R10 的後期槽。指定頁面這條規則存在的
    理由就是「大招留到後面」，讓它們浮動會組出「掛著キャンチョメ 頭像卻沒有那張
    43 攻的 FR 卡」的牌組。

    同一個標記有多組時擇一——它們搶同一個槽位，本來就只放得下一組。

    浮動發生在沒帶標記的那一批。
    """
    locked: dict[str, list[Page]] = {}
    free: list[Page] = []
    for page in pairs:
        lock = _locked(page)
        if lock is None:
            free.append(page)
        else:
            locked.setdefault(lock, []).append(page)

    # 排序後再挑，結果才只由 rng 決定，不由 dict 的走訪順序決定
    must = [rng.choice(locked[k]) for k in sorted(locked)]
    rng.shuffle(free)

    available = len(must) + len(free)
    # 下限夾擠：可用的專用組不足 6 時有多少用多少，不要因為湊不到下限而組不出牌。
    low = max(min(MIN_EXCLUSIVE, available), len(must))
    # 上限：留給通用組至少 MIN_GENERIC 頁。
    # `must` 永遠塞得進去——標記互不相同即槽位互不相同，而 required_index_for 的像
    # 只有 9 個槽（R2~FR），所以 len(must) <= 9 = DECK_PAGES - MIN_GENERIC 恆成立。
    high = max(min(DECK_PAGES - MIN_GENERIC, available), low)
    want = rng.randint(low, high)
    return must + free[: want - len(must)]


def _pick_generic(pairs: list[Page], need: int, taken: set[str],
                  rng: random.Random) -> list[Page]:
    """補足剩下的對頁。

    通用組裡也有帶標記的（01- 彈：R6 一組、R8 兩組、R9 一組）。它們的標記不得與專用組
    已佔的撞上，彼此之間也不得重複——兩頁搶同一個槽位就組不出來。
    """
    pool = list(pairs)
    rng.shuffle(pool)
    out: list[Page] = []
    used = set(taken)
    for page in pool:
        if len(out) == need:
            break
        lock = _locked(page)
        if lock is not None:
            if lock in used:
                continue
            used.add(lock)
        out.append(page)
    if len(out) < need:
        raise ValueError(f"通用原生搭檔不足：要 {need} 組，可用的只有 {len(out)} 組")
    return out


def _place(pages: list[Page], rng: random.Random) -> list[Page]:
    """把選好的 12 對頁排進槽位。

    帶標記的各自回到它指定的那一格，其餘自由洗進剩下的。量過五副預設牌組自由槽的
    攻擊力順序（ガッシュ：12, 14, 4, 24, 30, 21, 21, 9, 34, 19, 44, 22），**沒有**
    可辨識的排序規則——升冪是指定頁面那套規則在負責的事，自由槽不必再模仿一次。
    """
    slots: list[Page | None] = [None] * DECK_PAGES
    loose: list[Page] = []
    for page in pages:
        lock = _locked(page)
        if lock is None:
            loose.append(page)
        else:
            slots[required_index_for(lock)] = page
    rng.shuffle(loose)
    spare = iter(loose)
    return [page if page is not None else next(spare) for page in slots]


def generate_deck(rng: random.Random | int | None = None, *,
                  character: Character | str | None = None,
                  db: dict[str, Card] | None = None,
                  name: str = "") -> Deck:
    """依組成政策組一副牌組。`character` 省略時角色也隨機。

    `name` 預設為空字串而不是某個現成的名字：牌組名會被呈現給玩家，而伺服器不產生
    任何一種語言的文字（見 `battle-api`〈理由不含任何一種語言的散文〉的同一個理由）。
    要叫什麼由呈現層決定。
    """
    r = _rng_of(rng)
    db = card_db() if db is None else db

    if character is None:
        character = r.choice([c.id for c in sorted(character_db().values(), key=lambda c: c.id)])
    ch = character if isinstance(character, Character) else get_character(character)

    usable = [p for p in native_pairs(db) if page_is_buildable(p)]
    mine = [p for p in usable if pair_owner(p) == ch.name_ja]
    generic = [p for p in usable if pair_owner(p) is None]

    chosen = _pick_exclusive(mine, r)
    taken = {lock for lock in (_locked(p) for p in chosen) if lock is not None}
    chosen += _pick_generic(generic, DECK_PAGES - len(chosen), taken, r)

    skills = tuple(r.choice([s for s in ch.skills_of(side) if s.implemented])
                   for side in SIDES)
    return Deck(name=name, pages=_place(chosen, r), character=ch, skills=skills)
