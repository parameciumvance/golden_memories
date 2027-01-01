"""牌組碼（`deck-code` 的〈牌組碼是一副牌組的短碼表示〉等五條需求）。"""

from __future__ import annotations

import pytest

from golden.engine.cards import card_db
from golden.engine.characters import SIDES, character_db
from golden.engine.deck import DECK_PAGES, Deck, deck_from_pairs, list_decks, load_deck
from golden.engine.deckcode import (ALPHABET, CODE_LENGTH, GROUP, TOTAL_BITS,
                                    DeckCodeError, decode_deck, encode_deck,
                                    issues_of, normalize)
from golden.engine.deckgen import generate_deck

STOCK = list_decks()


def _shape(deck: Deck):
    """一副牌組在碼裡編進去的全部：對頁、角色、兩側能力。名字刻意不在其中。"""
    return ([[c.number for c in p.cards] for p in deck.pages],
            deck.character.id,
            [s.name_ja for s in deck.skills])


# ---- 2.1 往返 ----

@pytest.mark.parametrize("name", STOCK)
def test_each_stock_deck_survives_a_round_trip(name):
    deck = load_deck(name)
    assert _shape(decode_deck(encode_deck(deck))) == _shape(deck)


def test_a_thousand_generated_decks_survive_a_round_trip():
    """隨機組出來的牌才是這個功能的主要客人——打完想把那副交出去。"""
    db = card_db()
    for seed in range(1000):
        deck = generate_deck(seed, db=db)
        assert _shape(decode_deck(encode_deck(deck, db), db)) == _shape(deck), seed


# ---- 2.2／2.3 碼的決定性與名字不在碼裡 ----

def test_encoding_the_same_deck_twice_gives_the_same_code():
    deck = load_deck(STOCK[0])
    assert encode_deck(deck) == encode_deck(deck)


def test_the_name_is_not_in_the_code():
    """刻意的取捨（design 決策 2）：名字是呈現層的事，收到的一方自己命名。

    這條不只是記錄現況——它擋住「哪天順手把名字編進去」，那會讓碼長隨名字浮動。
    """
    deck = load_deck(STOCK[0])
    renamed = Deck(name="完全不同的名字", pages=deck.pages,
                   character=deck.character, skills=deck.skills)
    assert encode_deck(renamed) == encode_deck(deck)


def test_a_decoded_deck_has_no_name_unless_asked():
    assert decode_deck(encode_deck(load_deck(STOCK[0]))).name == ""
    assert decode_deck(encode_deck(load_deck(STOCK[0])), name="阿").name == "阿"


# ---- 2.4 非原生搭檔 ----

def test_a_deck_with_non_native_pairs_round_trips():
    """只編左卡、右卡由連號推出的話只要 19 字元——代價是這種牌組編不出來。

    玩家在編輯器裡手組的非原生對頁正是最需要交給別人看的那種牌（design 決策 1）。
    """
    from golden.engine.deck import is_consecutive, validate_deck

    db = card_db()
    base = load_deck(STOCK[0], db=db)
    pairs = [[p.left.number, p.right.number] for p in base.pages]
    skills = [s.name_ja for s in base.skills]

    # 把兩頁的右卡對調：卡沒多沒少（不會撞上不得重複那條），顏色若相同就仍合法，
    # 而兩頁都不再是連號。實測這副牌組有 13 組可行的對調，取第一組。
    deck = None
    for i in range(DECK_PAGES):
        for j in range(i + 1, DECK_PAGES):
            mixed = [list(p) for p in pairs]
            mixed[i][1], mixed[j][1] = mixed[j][1], mixed[i][1]
            try:
                candidate = deck_from_pairs("混", mixed, base.character, db, skills)
            except Exception:
                continue
            if validate_deck(candidate):
                continue
            if any(not is_consecutive(a, b) for a, b in mixed):
                deck = candidate
                break
        if deck is not None:
            break

    assert deck is not None, "湊不出合法的非原生牌組——這條測試失去意義了，要重寫"
    assert any(not is_consecutive(p.left.number, p.right.number) for p in deck.pages)
    assert _shape(decode_deck(encode_deck(deck, db), db)) == _shape(deck)


# ---- 2.5 抄寫容忍 ----

@pytest.mark.parametrize("mangle,label", [
    (lambda c: c.lower(), "全小寫"),
    (lambda c: c.replace("-", ""), "去掉分隔"),
    (lambda c: c.replace("-", " "), "改用空白分隔"),
    (lambda c: f"  {c}\n", "前後空白"),
    (lambda c: c.replace("0", "O").replace("1", "I"), "0→O、1→I 誤抄"),
    (lambda c: c.replace("1", "L"), "1→L 誤抄"),
])
def test_transcription_slips_still_decode(mangle, label):
    """抄寫時真的會發生的事，能救就救，不必勞駕容錯碼。"""
    deck = load_deck(STOCK[0])
    code = encode_deck(deck)
    assert _shape(decode_deck(mangle(code))) == _shape(deck), label


def test_the_code_is_grouped_for_reading():
    code = encode_deck(load_deck(STOCK[0]))
    assert len(normalize(code)) == CODE_LENGTH
    assert all(len(g) <= GROUP for g in code.split("-"))
    assert code.split("-")[0] == normalize(code)[:GROUP]


# ---- 2.6 單字元錯植窮舉 ----

@pytest.mark.parametrize("name", STOCK)
def test_every_single_character_slip_is_caught(name):
    """38 個位置 × 31 個替代字元。沒有容錯碼時這些多半仍解得出一副合法的牌。

    卡號空間 180/256 相當密，所以「解得出來」不等於「解對了」——玩家會拿到一副不是
    他要的牌而毫無察覺，那比解不開更糟。
    """
    db = card_db()
    code = normalize(encode_deck(load_deck(name, db=db), db))
    missed = []
    for i in range(len(code)):
        for ch in ALPHABET:
            if ch == code[i]:
                continue
            try:
                decode_deck(code[:i] + ch + code[i + 1:], db)
            except DeckCodeError:
                continue
            missed.append((i, ch))
    assert missed == [], f"{name}: {len(missed)} 種錯植沒被擋下"


def test_the_padding_bits_are_part_of_the_code():
    """38×5 = 190 bit 比 187 多出 3 個填充位元。

    少了這條檢查，只動到填充位元的錯植（最後一個字元的 7 種變形）會解出同一副牌
    而毫無察覺——容錯碼攔不住，因為它們根本不影響 payload。
    """
    assert CODE_LENGTH * 5 - TOTAL_BITS == 3
    code = normalize(encode_deck(load_deck(STOCK[0])))
    last = ALPHABET.index(code[-1])
    variants = [ALPHABET[last ^ bit] for bit in (1, 2, 4) if (last ^ bit) < len(ALPHABET)]
    assert variants, "構不出只動填充位元的變形"
    for ch in variants:
        with pytest.raises(DeckCodeError):
            decode_deck(code[:-1] + ch)


# ---- 2.7 五類失敗 ----

def _code_of(err):
    return err.value.issue.code


def test_a_code_of_the_wrong_length_is_rejected():
    with pytest.raises(DeckCodeError) as e:
        decode_deck("ABCD")
    assert _code_of(e) == "deck_code_bad_length"
    assert e.value.issue.values["expected"] == CODE_LENGTH


def test_a_code_with_characters_outside_the_alphabet_is_rejected():
    with pytest.raises(DeckCodeError) as e:
        decode_deck("!" * CODE_LENGTH)
    assert _code_of(e) == "deck_code_bad_characters"


def test_a_code_whose_checksum_does_not_match_is_rejected():
    code = normalize(encode_deck(load_deck(STOCK[0])))
    # 動 payload 中段，必定改變 payload 但不碰填充位元
    at = 5
    other = ALPHABET[(ALPHABET.index(code[at]) + 1) % len(ALPHABET)]
    with pytest.raises(DeckCodeError) as e:
        decode_deck(code[:at] + other + code[at + 1:])
    assert _code_of(e) == "deck_code_check_failed"


def test_an_unknown_version_is_named_as_such():
    """卡池長大後新編法與舊碼並存，靠的就是這個欄位（design 決策 4）。

    認不得的版本 SHALL NOT 被當成別的版本去解讀——那會解出一副亂牌。
    """
    from golden.engine import deckcode as dc
    deck = load_deck(STOCK[0])
    code = normalize(encode_deck(deck))
    whole = 0
    for ch in code:
        whole = (whole << 5) | ALPHABET.index(ch)
    whole >>= CODE_LENGTH * 5 - TOTAL_BITS
    payload = whole >> dc.CHECK_BITS
    # 把版本欄位改成一個沒人認得的值，並重算容錯碼——否則會先被容錯碼擋下，
    # 測不到版本這一關
    bumped = payload ^ (0b1111 << (dc.PAYLOAD_BITS - dc.VERSION_BITS))
    rebuilt = (bumped << dc.CHECK_BITS) | dc._checksum(bumped)
    with pytest.raises(DeckCodeError) as e:
        decode_deck(dc._to_base32(rebuilt))
    assert _code_of(e) == "deck_code_unknown_version"
    assert e.value.issue.values["supported"] == dc.VERSION


def test_encoding_refuses_an_illegal_deck():
    """不合法就不發碼——發出去的碼必須解得回一副能打的牌。"""
    db = card_db()
    base = load_deck(STOCK[0], db=db)
    dupes = [[base.pages[0].left.number, base.pages[0].right.number]] * DECK_PAGES
    deck = deck_from_pairs("重複", dupes, base.character, db,
                           [s.name_ja for s in base.skills])
    with pytest.raises(DeckCodeError) as e:
        encode_deck(deck, db)
    assert _code_of(e) == "deck_code_deck_invalid"
    codes = {i.code for i in issues_of(e.value)}
    assert "deck_duplicate_card" in codes, codes


def test_the_reasons_carry_no_prose():
    """回報只有 code 與具名值——介面有三種語言，句子是呈現層的事。"""
    with pytest.raises(DeckCodeError) as e:
        decode_deck("ABCD")
    for value in e.value.issue.values.values():
        assert not isinstance(value, str) or len(value) < 40, value


# ---- 2.8 格式釘住 ----

def test_the_code_length_is_pinned():
    """格式改了要有人知道：碼長一變，先前發出去的碼就全部解不開。"""
    assert TOTAL_BITS == 187
    assert CODE_LENGTH == 38
    code = encode_deck(load_deck(STOCK[0]))
    assert len(normalize(code)) == 38
    assert len(code) == 38 + (38 - 1) // GROUP      # 含分隔符


def test_the_card_tables_are_what_the_budget_assumed():
    """左 88 張、右 92 張，都在 7 bit（128）以內。

    這兩個數字是位元預算的根據。卡池長大到超過 128 時，7 bit 不夠，必須升版本——
    這條測試是那一刻的警報器。
    """
    db = card_db()
    left = [n for n in db if n.endswith("L")]
    right = [n for n in db if n.endswith("R")]
    assert (len(left), len(right)) == (88, 92), (len(left), len(right))
    assert max(len(left), len(right)) <= 128, "卡池長出 7 bit 了，碼要升版本"


def test_every_character_and_skill_fits_the_budget():
    chars = character_db()
    assert len(chars) <= 8, "角色超過 3 bit 了"
    for ch in chars.values():
        for side in SIDES:
            assert len(ch.skills_of(side)) <= 4, (ch.id, side, "能力超過 2 bit 了")
