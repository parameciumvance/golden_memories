"""Task 2.1 / 2.2 驗證：卡片 schema 載入與組牌驗證（用 inline fixture，與真實卡池解耦）。"""

from __future__ import annotations

import json

import pytest

from golden.engine import cards as cards_mod
from golden.engine.cards import CardDataError, card_from_dict, load_cards
from golden.engine.deck import DECK_PAGES, Deck, DeckError, Page, make_page, validate_deck


def _card(number, color, atk=10, rarity="r", **kw):
    return {"number": number, "name_ja": f"c{number}", "color": color, "atk": atk,
            "rarity": rarity, **kw}


def _db(cards):
    return {c["number"]: card_from_dict(c) for c in cards}


# ---- schema ----

def test_card_requires_fields():
    with pytest.raises(CardDataError):
        card_from_dict({"number": "01-001L"})  # 缺 name_ja/color/atk/rarity


def test_card_rejects_bad_color_and_rarity():
    with pytest.raises(CardDataError):
        card_from_dict(_card("01-001L", "green"))
    with pytest.raises(CardDataError):
        card_from_dict(_card("01-001L", "red", rarity="mythic"))


def test_card_number_must_declare_side():
    """卡號尾碼 L/R 決定該卡只能放左頁或右頁；沒有尾碼的卡號視為資料錯誤。"""
    with pytest.raises(CardDataError):
        card_from_dict(_card("01-001", "red"))
    assert card_from_dict(_card("01-001L", "red")).side == "L"
    assert card_from_dict(_card("01-002R", "red")).side == "R"


def test_golden_bonus():
    c = card_from_dict(_card("01-001L", "red", atk=10, rarity="legend", golden=True))
    assert c.effective_atk == 11      # +1
    assert c.base_hp == cards_mod.RARITY_BASE_HP["legend"] + 4


def test_load_cards_rejects_duplicates(tmp_path):
    p = tmp_path / "cards.json"
    p.write_text(json.dumps([_card("01-001L", "red"), _card("01-001L", "red")]), encoding="utf-8")
    with pytest.raises(CardDataError):
        load_cards(p)


# ---- deck / page ----

def test_same_color_page_accepted():
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    page = make_page("01-001L", "01-002R", db)
    assert page.color_ok is True
    assert page.color == "red"


def test_mixed_color_page_flagged_by_validation():
    db = _db([_card("01-001L", "red"), _card("01-002R", "blue")])
    page = Page(db["01-001L"], db["01-002R"])
    deck = Deck("t", [page] * 10)
    errs = validate_deck(deck)
    assert any("顏色不一致" in e for e in errs)


def test_swapped_sides_flagged_by_validation():
    """L 卡只能放左頁、R 卡只能放右頁：對調或同側兩張都應被驗證擋下。"""
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    ok = Page(db["01-001L"], db["01-002R"])
    assert ok.side_ok is True
    assert not any("左右位置" in e for e in validate_deck(Deck("t", [ok] * 12)))

    swapped = Page(db["01-002R"], db["01-001L"])          # R 在左、L 在右
    assert swapped.side_ok is False
    assert any("左右位置" in e for e in validate_deck(Deck("t", [swapped] * 12)))

    two_lefts = Page(db["01-001L"], db["01-001L"])        # 右頁放了 L 卡
    assert any("左右位置" in e for e in validate_deck(Deck("t", [two_lefts] * 12)))


def test_consecutive_bonus():
    db = _db([_card("01-001L", "red", atk=10), _card("01-002R", "red", atk=10)])
    page = make_page("01-001L", "01-002R", db)
    assert page.consecutive is True
    assert page.base_atk == 22  # 10+10+2

    db2 = _db([_card("01-001L", "red", atk=10), _card("01-050R", "red", atk=10)])
    page2 = make_page("01-001L", "01-050R", db2)
    assert page2.consecutive is False
    assert page2.base_atk == 20


def test_consecutive_bonus_only_for_native_pair():
    """連号加成僅限原生搭檔 nL + (n+1)R：數字相鄰但方向相反者不算。"""
    db = _db([_card("01-093L", "blue", atk=10), _card("01-092R", "blue", atk=10),
              _card("01-094R", "blue", atk=10)])
    native = make_page("01-093L", "01-094R", db)          # 093L 的原生搭檔
    assert native.consecutive is True
    assert native.base_atk == 22

    reversed_pair = make_page("01-093L", "01-092R", db)   # 數字差 1 但方向相反
    assert reversed_pair.consecutive is False
    assert reversed_pair.base_atk == 20

    # 跨彈不算（同數字但不同彈號）
    db3 = _db([_card("01-001L", "red", atk=10), _card("02-002R", "red", atk=10)])
    assert make_page("01-001L", "02-002R", db3).consecutive is False


def _lock_db():
    return _db([_card("01-010L", "red"), _card("01-011R", "red"),          # filler pair, no lock
                _card("01-001L", "red"), _card("01-002R", "red", page_lock="R7"),
                _card("01-003L", "red"), _card("01-004R", "red", page_lock="R7")])


def test_page_lock_position_is_not_a_deck_rule():
    """牌組位置 ≠ 打出的回合（抽牌是「剩餘前 3 頁選 1」），故指定頁面放哪一頁都合法。

    規則只在 engine.legal_picks 判定（見 test_engine 的提權測試）。
    """
    db = _lock_db()
    filler = lambda: make_page("01-010L", "01-011R", db)
    locked = lambda: make_page("01-001L", "01-002R", db)  # page_lock=R7
    for pos in (0, 6, 11):
        pages = [filler() for _ in range(DECK_PAGES)]
        pages[pos] = locked()
        assert not any("指定頁面" in e for e in validate_deck(Deck("t", pages))), f"位置 {pos}"


def test_page_lock_rejects_two_pages_on_the_same_round():
    """同一指定回合只打得出一頁，第二頁在該回合之外會被候選過濾掉而成為死頁。"""
    db = _lock_db()
    filler = lambda: make_page("01-010L", "01-011R", db)
    pages = [filler() for _ in range(DECK_PAGES)]
    pages[2] = make_page("01-001L", "01-002R", db)   # R7
    pages[9] = make_page("01-003L", "01-004R", db)   # 同樣 R7
    errs = [e for e in validate_deck(Deck("t", pages)) if "指定頁面" in e]
    assert len(errs) == 1 and "R7" in errs[0] and "死頁" in errs[0]


def test_deck_must_be_fixed_twelve_pages():
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    page = lambda: make_page("01-001L", "01-002R", db)
    assert any("12" in e for e in validate_deck(Deck("t", [page() for _ in range(5)])))   # 過短
    assert any("12" in e for e in validate_deck(Deck("t", [page() for _ in range(15)])))  # 過長
    assert not validate_deck(Deck("t", [page() for _ in range(12)]))                      # 恰 12 合法


def test_make_page_unknown_card():
    with pytest.raises(DeckError):
        make_page("ZZ", "YY", {})
