"""一副牌組的短碼：編得出去、解得回來、抄錯了說得出來。

解的是「把**這一副**交給別人」。`deck-management`〈匯出與匯入〉那條路解的是
「換裝置別丟失」，匯出的是全部自訂牌組的 JSON（一副 337 字元）——拿來口頭轉述或
貼進訊息裡都太笨重。

量過的位元預算（卡池 180 張，左 88、右 92；角色 5；能力每側最多 3 個）：

    版本  4 bit
    角色  3 bit
    能力  2 x 2 bit
    對頁  12 x (左 7 bit + 右 7 bit)
    容錯  8 bit
    ------------------------------
    合計 187 bit -> Crockford base32 38 字元

為什麼編任意頁而不是只編原生搭檔：只編左卡、右卡由連號推出的話只要 19 字元，
而且隨機組出來的牌與五副預設牌組全部都是原生搭檔。不採用是因為它會切掉一整類
牌組——玩家在編輯器裡手組的非原生對頁編不出來，那正是最需要交給別人看的那種牌。

為什麼帶容錯碼：沒有它的話，抄錯一個字元多半**仍解得出一副合法的牌**（卡號空間
180/256 相當密），玩家會拿到一副不是他要的牌而毫無察覺。那比解不開更糟。

為什麼帶版本欄位：`02` 彈上市後左右卡各超過 128 張，7 bit 就不夠了。版本欄位讓
屆時的新編法與今天的舊碼並存——先前發出去的碼不能因為卡池長大就失效。
"""

from __future__ import annotations

from .cards import Card, card_db
from .characters import SIDES, Character, character_db, get_character
from .deck import DECK_PAGES, Deck, make_page, validate_deck
from .issues import Issue, RuleError, issue

# ---- 格式常數 ----

VERSION = 1
VERSION_BITS = 4
CHARACTER_BITS = 3
SKILL_BITS = 2
CARD_BITS = 7          # 左 88 張、右 92 張，都還在 128 以內
CHECK_BITS = 8

PAYLOAD_BITS = (VERSION_BITS + CHARACTER_BITS + len(SIDES) * SKILL_BITS
                + DECK_PAGES * 2 * CARD_BITS)
TOTAL_BITS = PAYLOAD_BITS + CHECK_BITS
CODE_LENGTH = -(-TOTAL_BITS // 5)      # base32，每字元 5 bit
GROUP = 4                              # 呈現時每 4 字元一組

# Crockford base32：去掉 I L O U。`I`/`1`、`O`/`0` 唸出來與抄下來最容易混，
# `U` 去掉是為了避開意外拼出的字。
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# 抄寫時真的會發生的替換，能救就救，不必勞駕容錯碼。
_FIXUPS = {"I": "1", "L": "1", "O": "0", "U": "V"}
_VALUE = {ch: i for i, ch in enumerate(ALPHABET)}


class DeckCodeError(RuleError):
    """短碼編不出或解不開。理由的形式見 `issues.Issue`：帶 code 與具名值，不是句子。"""


# ---- 卡號 <-> 索引 ----

def _tables(db: dict[str, Card]) -> tuple[list[str], list[str]]:
    """左卡與右卡各自一張依卡號排序的表。

    索引要穩定，否則舊碼會解成別張卡。成立的前提是「新彈的卡號一律排在 01- 之後」——
    卡號是 `<彈>-<序號><L|R>`，字串排序下 `02-001L` 必在 `01-180R` 之後，所以往後
    追加新彈不會動到既有索引。`01` 彈已經 180/180 齊全，不會有人往中間插卡。
    """
    left = sorted(n for n in db if n.endswith("L"))
    right = sorted(n for n in db if n.endswith("R"))
    return left, right


# ---- 位元串 ----

class _Writer:
    def __init__(self) -> None:
        self.value = 0
        self.bits = 0

    def put(self, value: int, bits: int) -> None:
        if not 0 <= value < (1 << bits):
            raise DeckCodeError("deck_code_value_out_of_range", value=value, bits=bits)
        self.value = (self.value << bits) | value
        self.bits += bits


class _Reader:
    def __init__(self, value: int, bits: int) -> None:
        self.value = value
        self.left = bits

    def take(self, bits: int) -> int:
        self.left -= bits
        return (self.value >> self.left) & ((1 << bits) - 1)


def _checksum(payload: int) -> int:
    """8 bit 容錯碼。

    逐位元組做 CRC-8/ATM（多項式 x^8+x^2+x+1）。選它不是為了密碼學強度——短碼不防
    竄改，只防抄錯——而是因為 CRC-8 對**單一字元錯植**有確定的偵測力，而那正是抄寫
    時唯一常見的錯。測試以窮舉驗證：每個位置 x 每個替代字元，全數被擋下。
    """
    data = payload.to_bytes(-(-PAYLOAD_BITS // 8), "big")
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


# ---- 編碼 ----

def encode_deck(deck: Deck, db: dict[str, Card] | None = None) -> str:
    """把一副牌組編成短碼。牌組不合法時 raise，不產生碼。

    刻意不編牌組名稱：名字是呈現層的事，而且不定長的 UTF-8 會讓碼長失控。收到短碼
    的一方自己命名。副作用是兩副只差名字的牌組碼相同——這寫進 spec 了。
    """
    bad = validate_deck(deck)
    if bad:
        raise DeckCodeError("deck_code_deck_invalid",
                            issues=[i.as_dict() for i in bad])

    db = card_db() if db is None else db
    left_table, right_table = _tables(db)

    w = _Writer()
    w.put(VERSION, VERSION_BITS)

    chars = sorted(character_db())
    if deck.character.id not in chars:
        raise DeckCodeError("deck_code_unknown_character", character=deck.character.id)
    w.put(chars.index(deck.character.id), CHARACTER_BITS)

    # 能力：在該角色該側的能力清單中的序號。用**完整清單**而不是「已實作的那些」，
    # 因為已實作的集合會隨實作進度改變，而完整清單是資料，改了就是改了資料。
    by_side = {s.side: s for s in deck.skills}
    for side in SIDES:
        options = list(deck.character.skills_of(side))
        skill = by_side.get(side)
        if skill is None:
            raise DeckCodeError("deck_code_missing_skill", side=side)
        if skill not in options:
            raise DeckCodeError("deck_code_skill_not_on_character",
                                skill=skill.name_ja, side=side,
                                character=deck.character.id)
        w.put(options.index(skill), SKILL_BITS)

    for page in deck.pages:
        for card, table in ((page.left, left_table), (page.right, right_table)):
            if card.number not in table:
                raise DeckCodeError("deck_code_card_not_encodable", card=card.number)
            w.put(table.index(card.number), CARD_BITS)

    payload = w.value
    assert w.bits == PAYLOAD_BITS, (w.bits, PAYLOAD_BITS)
    whole = (payload << CHECK_BITS) | _checksum(payload)
    return _group(_to_base32(whole))


def _to_base32(value: int) -> str:
    out = []
    for i in range(CODE_LENGTH):
        shift = TOTAL_BITS - 5 * (i + 1)
        if shift >= 0:
            out.append(ALPHABET[(value >> shift) & 0x1F])
        else:                                   # 最後一個字元：不足 5 bit 時左補 0
            out.append(ALPHABET[(value << -shift) & 0x1F])
    return "".join(out)


def _group(code: str) -> str:
    return "-".join(code[i:i + GROUP] for i in range(0, len(code), GROUP))


# ---- 解碼 ----

def normalize(code: str) -> str:
    """把使用者貼進來的東西收拾成規範形式：去分隔、轉大寫、救回常見的誤抄。

    不在這裡判斷長度或合不合法——那是 `decode_deck` 的事，好讓理由只有一處產生。
    """
    out = []
    for ch in str(code).upper():
        if ch in ("-", " ", "\t", "\n", "\r", "_"):
            continue
        out.append(_FIXUPS.get(ch, ch))
    return "".join(out)


def decode_deck(code: str, db: dict[str, Card] | None = None, *, name: str = "") -> Deck:
    """把短碼解回一副牌組。解不開時 raise，五類理由各自有自己的 code。

    五類刻意分開，因為玩家能做的事不同：格式／容錯是「再抄一次」，版本是「這碼太新
    或太舊」，卡片與牌組規則是「發碼的那邊有問題」。
    """
    text = normalize(code)
    if len(text) != CODE_LENGTH:
        raise DeckCodeError("deck_code_bad_length",
                            length=len(text), expected=CODE_LENGTH)
    bad = sorted({ch for ch in text if ch not in _VALUE})
    if bad:
        raise DeckCodeError("deck_code_bad_characters", characters=bad)

    whole = 0
    for ch in text:
        whole = (whole << 5) | _VALUE[ch]
    # base32 的總位元數 (CODE_LENGTH*5 = 190) 多於 TOTAL_BITS (187)，尾端 3 個填充
    # 位元要切掉。填充位元是規範形式的一部分，不為 0 就是這個碼不對——少了這一條，
    # 只動到填充位元的錯植（最後一個字元的 8 種變形中的 7 種）會解出同一副牌而毫無
    # 察覺，容錯碼也攔不住，因為它們根本不影響 payload。
    PAD = CODE_LENGTH * 5 - TOTAL_BITS
    if whole & ((1 << PAD) - 1):
        raise DeckCodeError("deck_code_bad_padding")
    whole >>= PAD

    payload = whole >> CHECK_BITS
    if whole & ((1 << CHECK_BITS) - 1) != _checksum(payload):
        raise DeckCodeError("deck_code_check_failed")

    r = _Reader(payload, PAYLOAD_BITS)
    version = r.take(VERSION_BITS)
    if version != VERSION:
        raise DeckCodeError("deck_code_unknown_version",
                            version=version, supported=VERSION)

    db = card_db() if db is None else db
    left_table, right_table = _tables(db)

    chars = sorted(character_db())
    ci = r.take(CHARACTER_BITS)
    if ci >= len(chars):
        raise DeckCodeError("deck_code_unknown_character", character=ci)
    ch: Character = get_character(chars[ci])

    skills = []
    for side in SIDES:
        options = list(ch.skills_of(side))
        si = r.take(SKILL_BITS)
        if si >= len(options):
            raise DeckCodeError("deck_code_unknown_skill",
                                side=side, index=si, character=ch.id)
        skill = options[si]
        if not skill.implemented:
            raise DeckCodeError("deck_code_skill_not_implemented",
                                skill=skill.name_ja, side=side)
        skills.append(skill)

    pairs: list[list[str]] = []
    for _ in range(DECK_PAGES):
        page = []
        for table in (left_table, right_table):
            i = r.take(CARD_BITS)
            if i >= len(table):
                raise DeckCodeError("deck_code_card_not_found", index=i)
            page.append(table[i])
        pairs.append(page)

    # 卡號都在表裡，但頁的結構（顏色一致、左右位置、效果已實作）由 make_page 把關,
    # 它丟的是 DeckError——對解碼而言那仍是「這個碼指到的東西組不成牌」。
    pages = [make_page(a, b, db) for a, b in pairs]
    deck = Deck(name=name, pages=pages, character=ch, skills=tuple(skills))

    bad_deck = validate_deck(deck)
    if bad_deck:
        raise DeckCodeError("deck_code_deck_invalid",
                            issues=[i.as_dict() for i in bad_deck])
    return deck


def issues_of(err: Exception) -> list[Issue]:
    """把編解碼丟出來的例外攤成可回報的 issue 串。

    `deck_code_deck_invalid` 裡包著整串牌組驗證的理由，攤開來玩家才看得到是哪幾頁
    有問題，而不是只看到一句「這副不合法」。
    """
    if not isinstance(err, RuleError):
        raise TypeError(err)
    top = err.issue
    if top.code == "deck_code_deck_invalid":
        return [issue(str(d["code"]), **dict(d["values"]))       # type: ignore[arg-type]
                for d in top.values.get("issues", [])]           # type: ignore[union-attr]
    return [top]
