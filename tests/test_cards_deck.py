"""Task 2.1 / 2.2 驗證：卡片 schema 載入與組牌驗證（用 inline fixture，與真實卡池解耦）。"""

from __future__ import annotations

import json

import pytest

from golden.engine import cards as cards_mod
from golden.engine.cards import CardDataError, card_from_dict, load_cards
from golden.engine.characters import Character, Skill
from golden.engine.deck import (DECK_PAGES, Deck, DeckError, Page, draw_round_of, make_page,
                                required_index_for, validate_deck)


def _skill(side):
    """最小的已實作能力：沒有效果，只為了滿足「每側恰好一個」。"""
    return Skill(name_ja=f"テスト能力{side}", side=side, owner_ja="テスト", text_ja="なし")


# 測試用角色：基本 HP 100，與真實角色表解耦。每側各帶一個能力，組牌才合法。
TEST_CHAR = Character(id="t", name_ja="テスト", base_hp=100,
                      skills=tuple(_skill(s) for s in ("mamodo", "partner")))


def _card(number, color, atk=10, rarity="r", **kw):
    return {"number": number, "name_ja": f"c{number}", "color": color, "atk": atk,
            "rarity": rarity, **kw}


def _db(cards):
    return {c["number"]: card_from_dict(c) for c in cards}


def _deck(pages, name="t", character=TEST_CHAR, skills=None):
    """預設掛上該角色每側各一個能力——組牌規則要求如此，這些測試要驗的是別的事。"""
    if skills is None:
        skills = tuple(character.skills_of(s)[0] for s in ("mamodo", "partner")
                       if character.skills_of(s))
    return Deck(name, pages, character, skills)


def _fill(db, *pages):
    """把要驗的那幾頁補成一副 12 對頁的牌組。

    為什麼不再用「同一頁重複 12 次」：重複卡本身就不合法（`card-model`
    〈牌組中不得有重複的卡〉），那個骨架會讓每一條測試都多收到一批
    `deck_duplicate_card`，淹掉它真正要驗的那一條。補進來的是互不相同的
    通用紅頁，除了湊數之外不帶任何性質。
    """
    out = list(pages)
    i = 0
    while len(out) < DECK_PAGES:
        left, right = f"09-{2 * i + 1:03d}L", f"09-{2 * i + 2:03d}R"
        db[left] = card_from_dict(_card(left, "red"))
        db[right] = card_from_dict(_card(right, "red"))
        out.append(make_page(left, right, db))
        i += 1
    return out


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


def test_cards_are_golden_by_default():
    """本復刻拿掉練級要素 → 卡片資料沒寫 golden 時即視為金色化（使用者 2026-12-18 拍板）。"""
    assert cards_mod.GOLDEN_BY_DEFAULT is True
    c = card_from_dict(_card("01-001L", "red", atk=10, rarity="legend"))
    assert c.golden is True


def test_golden_bonus():
    """金色化＝攻擊 +1、對持有方基本 HP +4；基本 HP 本身屬於角色，卡片不提供。"""
    gold = card_from_dict(_card("01-001L", "red", atk=10, rarity="legend", golden=True))
    assert gold.effective_atk == 11                       # +1
    assert gold.hp_bonus == cards_mod.GOLDEN_HP_BONUS     # +4
    plain = card_from_dict(_card("01-001L", "red", atk=10, rarity="legend", golden=False))
    assert plain.effective_atk == 10
    assert plain.hp_bonus == 0
    assert not hasattr(plain, "base_hp")                  # 稀有度不再貢獻基本 HP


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
    deck = _deck([page] * 10)
    errs = validate_deck(deck)
    assert any(e.code == "page_color_mismatch" for e in errs)


def test_swapped_sides_flagged_by_validation():
    """L 卡只能放左頁、R 卡只能放右頁：對調或同側兩張都應被驗證擋下。"""
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    ok = Page(db["01-001L"], db["01-002R"])
    assert ok.side_ok is True
    assert not any(e.code == "page_side_wrong" for e in validate_deck(_deck([ok] * 12)))

    swapped = Page(db["01-002R"], db["01-001L"])          # R 在左、L 在右
    assert swapped.side_ok is False
    assert any(e.code == "page_side_wrong" for e in validate_deck(_deck([swapped] * 12)))

    two_lefts = Page(db["01-001L"], db["01-001L"])        # 右頁放了 L 卡
    assert any(e.code == "page_side_wrong" for e in validate_deck(_deck([two_lefts] * 12)))


def test_consecutive_bonus():
    db = _db([_card("01-001L", "red", atk=10), _card("01-002R", "red", atk=10)])
    page = make_page("01-001L", "01-002R", db)
    assert page.consecutive is True
    assert page.base_atk == 24  # (10+1)+(10+1)+2，兩張卡都金色化

    db2 = _db([_card("01-001L", "red", atk=10), _card("01-050R", "red", atk=10)])
    page2 = make_page("01-001L", "01-050R", db2)
    assert page2.consecutive is False
    assert page2.base_atk == 22


def test_consecutive_bonus_only_for_native_pair():
    """連号加成僅限原生搭檔 nL + (n+1)R：數字相鄰但方向相反者不算。"""
    db = _db([_card("01-093L", "blue", atk=10), _card("01-092R", "blue", atk=10),
              _card("01-094R", "blue", atk=10)])
    native = make_page("01-093L", "01-094R", db)          # 093L 的原生搭檔
    assert native.consecutive is True
    assert native.base_atk == 24

    reversed_pair = make_page("01-093L", "01-092R", db)   # 數字差 1 但方向相反
    assert reversed_pair.consecutive is False
    assert reversed_pair.base_atk == 22

    # 跨彈不算（同數字但不同彈號）
    db3 = _db([_card("01-001L", "red", atk=10), _card("02-002R", "red", atk=10)])
    assert make_page("01-001L", "02-002R", db3).consecutive is False


def _lock_db():
    return _db([_card("01-010L", "red"), _card("01-011R", "red"),          # filler pair, no lock
                _card("01-001L", "red"), _card("01-002R", "red", page_lock="R7"),
                _card("01-003L", "red"), _card("01-004R", "red", page_lock="R7")])


def test_draw_round_is_fixed_by_deck_position():
    """不洗牌 → 第幾回合抽到哪一對頁完全由位置決定：前 3 對頁是開局手牌，其後每頁晚一回合。"""
    assert [draw_round_of(i) for i in range(DECK_PAGES)] == [1, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]


def test_page_lock_required_position():
    """R{n} 須放在「第 n 回合抽到」的那一對頁：R7 → 第 9 對頁、FR → 第 12 對頁（最後一頁）。"""
    assert required_index_for("R7") == 8          # 第 9 對頁
    assert required_index_for("R6") == 7          # 第 8 對頁
    assert required_index_for("FR") == DECK_PAGES - 1
    assert required_index_for("R1") is None       # 第 1 回合＝開局 3 頁，位置不唯一
    assert required_index_for("???") is None      # 無法辨識 → 不限制


def test_page_lock_checked_at_deck_build():
    db = _lock_db()
    filler = lambda: make_page("01-010L", "01-011R", db)
    locked = lambda: make_page("01-001L", "01-002R", db)  # page_lock=R7

    good = [filler() for _ in range(DECK_PAGES)]
    good[8] = locked()                                     # 第 9 對頁 → 第 7 回合抽到
    assert not any(e.code.startswith("page_lock") for e in validate_deck(_deck(good)))

    for wrong in (0, 6, 11):                               # 含舊實作誤判為合法的 index 6
        pages = [filler() for _ in range(DECK_PAGES)]
        pages[wrong] = locked()
        errs = [e for e in validate_deck(_deck(pages)) if e.code == "page_lock_wrong_slot"]
        assert len(errs) == 1 and errs[0].values["expected_page"] == 9, f"位置 {wrong}: {errs}"


def test_page_lock_two_pages_cannot_share_a_round():
    """同一指定回合只有一個位置，第二頁必然違規（由位置規則自然擋下）。"""
    db = _lock_db()
    filler = lambda: make_page("01-010L", "01-011R", db)
    pages = [filler() for _ in range(DECK_PAGES)]
    pages[8] = make_page("01-001L", "01-002R", db)   # R7，位置正確
    pages[2] = make_page("01-003L", "01-004R", db)   # 同樣 R7，位置必然錯
    errs = [e for e in validate_deck(_deck(pages)) if e.code == "page_lock_wrong_slot"]
    # 違規的是第 3 對頁那一頁，而它應該待的位置是第 9 對頁。舊版斷言的中文
    # 「第 3 對頁」比對到的是「目前在第 n 對頁」那一句，讀起來像在講應有位置——
    # 結構化之後這兩個值分得開，兩個都釘住。
    assert len(errs) == 1
    assert errs[0].values["page"] == 3
    assert errs[0].values["expected_page"] == 9


def test_deck_must_be_fixed_twelve_pages():
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    page = make_page("01-001L", "01-002R", db)
    short = validate_deck(_deck(_fill(db, page)[:5]))
    long_ = validate_deck(_deck(_fill(db, page) + _fill(dict(db))[:3]))
    for errs, n in ((short, 5), (long_, 15)):                                         # 過短／過長
        bad = [e for e in errs if e.code == "deck_wrong_page_count"]
        assert len(bad) == 1 and bad[0].values == {"expected": 12, "actual": n}
    assert not validate_deck(_deck(_fill(db, page)))                                  # 恰 12 合法


# ---- 效果尚未實作的卡不得進牌組 ----

def test_a_card_with_no_effects_but_printed_effect_text_is_unimplemented():
    """卡面寫了效果、`effects` 卻是空的——看得出來，不必手動標。"""
    c = card_from_dict(_card("01-001L", "red", effect_ja="心+1。"))
    assert not c.implemented


def test_a_card_printing_no_effect_counts_as_implemented():
    """卡面明寫「効果なし」的卡沒有效果可實作，不該被當成待辦。"""
    c = card_from_dict(_card("01-001L", "red", effect_ja="効果なし。"))
    assert c.implemented


def test_a_half_implemented_card_must_be_marked():
    """只實作了一部分的卡，`effects` 非空，光看看不出來，所以要明標 unimplemented。

    01-031L 就是這種：自傷照實作，後半的條件式排程加成引擎還沒有。
    """
    half = _card("01-001L", "red", effect_ja="自分に直接ダメージ5。次のラウンド中 重力見開きの攻+10。",
                 effects=[{"timing": "onUse", "do": [{"type": "directDamage", "value": 5, "of": "self"}]}])
    assert card_from_dict(half).implemented, "沒標的話看不出來——正是要靠標記的理由"
    assert not card_from_dict({**half, "unimplemented": "後半還沒做"}).implemented


def test_deck_rejects_a_card_whose_effect_is_not_fully_implemented():
    """卡面印著效果、打出來卻不照辦，對局中就是個謊——組牌時就要擋下。"""
    db = _db([_card("01-001L", "red",
                    effect_ja="自分に直接ダメージ5。次のラウンド中 重力見開きの攻+10。",
                    effects=[{"timing": "onUse",
                              "do": [{"type": "directDamage", "value": 5, "of": "self"}]}],
                    unimplemented="後半的條件式排程加成還沒有"),
              _card("01-002R", "red")])
    errs = validate_deck(_deck(_fill(db, make_page("01-001L", "01-002R", db))))
    assert len(errs) == 1, errs
    assert errs[0].code == "card_unimplemented" and errs[0].values["number"] == "01-001L"


# ---- 角色頭像出處 ----

@pytest.mark.parametrize("rect", [
    [0.5, 0.5, 0.6, 0.1],    # x + w 超出卡圖右緣
    [0.5, 0.9, 0.1, 0.2],    # y + h 超出卡圖下緣
    [0.5, 0.5, 0.0, 0.1],    # 寬度 0
    [-0.1, 0.5, 0.1, 0.1],   # 負座標
    [0.5, 0.5, 0.1],         # 長度不足 4
])
def test_avatar_rect_outside_the_card_is_a_data_error(rect):
    """頭像的 rect SHALL 是落在卡圖內的比例值；資料錯了要當場報。

    放過去只會讓介面默默顯示一塊錯的卡圖，比壞掉還難發現。
    """
    from golden.engine.characters import CharacterDataError, character_from_dict
    d = {"id": "t", "name_ja": "テスト", "base_hp": 100,
         "avatar": {"card": "01-001L", "rect": rect}}
    with pytest.raises(CharacterDataError):
        character_from_dict(d)


def test_avatar_without_a_card_is_a_data_error():
    from golden.engine.characters import CharacterDataError, character_from_dict
    d = {"id": "t", "name_ja": "テスト", "base_hp": 100,
         "avatar": {"rect": [0.1, 0.1, 0.1, 0.1]}}
    with pytest.raises(CharacterDataError):
        character_from_dict(d)


def test_character_without_avatars_still_loads():
    """頭像是呈現用的，不是規則的一部分：沒有頭像的角色仍 SHALL 可載入。"""
    from golden.engine.characters import character_from_dict
    ch = character_from_dict({"id": "t", "name_ja": "テスト", "base_hp": 100})
    assert ch.avatar is None and ch.partner_avatar is None


# ---- 角色與基本 HP ----

def _char_db():
    """一張星框（角色專用）卡 + 一張圓框（通用）卡，兩者可組成合法頁面。"""
    return _db([_card("01-001L", "red", exclusive=True, character="テスト"),
                _card("01-002R", "red", exclusive=False),
                _card("01-003L", "red", exclusive=True, character="よその子"),
                _card("01-004R", "red", exclusive=True)])   # 專用卻沒標角色 → 資料錯


def test_deck_base_hp_is_character_hp_plus_golden():
    """初始 HP = 角色基本 HP + 每張金色化卡 +4；卡片本身不提供基本 HP。"""
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])      # 兩張都預設金色化
    pages = [make_page("01-001L", "01-002R", db) for _ in range(DECK_PAGES)]
    deck = _deck(pages)
    assert deck.base_hp == 100 + cards_mod.GOLDEN_HP_BONUS * 2 * DECK_PAGES   # 100 + 96

    lean = Character(id="t2", name_ja="テスト2", base_hp=150)
    assert _deck(pages, character=lean).base_hp == 150 + 96


def test_exclusive_card_only_fits_its_own_character():
    db = _char_db()
    mine = make_page("01-001L", "01-002R", db)                  # テスト 專用 + 通用
    assert not validate_deck(_deck(_fill(db, mine)))

    theirs = make_page("01-003L", "01-002R", db)                # よその子 專用
    errs = validate_deck(_deck(_fill(dict(db), theirs)))
    assert len(errs) == 1
    assert errs[0].code == "exclusive_card_other_character"
    assert errs[0].values["card_character"] == "よその子"
    assert errs[0].values["deck_character"] == "テスト"


def test_generic_cards_fit_any_character():
    """圓框通用卡不限角色，即使卡面標了出場人物。"""
    db = _db([_card("01-005L", "red", exclusive=False, character="よその子"),
              _card("01-002R", "red", exclusive=False)])
    page = make_page("01-005L", "01-002R", db)
    assert not validate_deck(_deck(_fill(db, page)))


# ---- 同一張卡不得用兩次 ----

def test_the_same_card_cannot_sit_on_two_pages():
    """重複卡不合法（`card-model`〈牌組中不得有重複的卡〉）。

    在這條規則之前，12 對頁全填同一對卡的牌組回傳 0 個錯誤、開得了局——而它每回合
    抽到同一頁、候選三組永遠是同一組，對局變成沒有選擇的儀式。
    """
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    page = make_page("01-001L", "01-002R", db)
    errs = validate_deck(_deck(_fill(db, page, page)))
    dup = [e for e in errs if e.code == "deck_duplicate_card"]
    assert len(dup) == 2                                    # 左右兩張各一條
    by_number = {e.values["number"]: e.values for e in dup}
    assert by_number["01-001L"]["count"] == 2
    assert by_number["01-001L"]["pages"] == [1, 2]
    assert by_number["01-002R"]["pages"] == [1, 2]


def test_a_card_cannot_sit_on_both_halves_of_one_page():
    """同一對頁左右填同一張卡也是重複——`pages` 只有一個值，所以 `count` 要說得出次數。"""
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    page = Page(db["01-001L"], db["01-001L"])
    errs = [e for e in validate_deck(_deck(_fill(db, page)))
            if e.code == "deck_duplicate_card"]
    assert len(errs) == 1
    assert errs[0].values == {"number": "01-001L", "count": 2, "pages": [1]}


def test_a_deck_of_twelve_distinct_pages_is_fine():
    """不重複就不該被這條規則碰到——它只擋重複，不擋「長得像」。"""
    db = _db([_card("01-001L", "red"), _card("01-002R", "red")])
    assert not [e for e in validate_deck(_deck(_fill(db)))
                if e.code == "deck_duplicate_card"]


def test_exclusive_card_without_character_is_a_data_error():
    db = _char_db()
    page = make_page("01-001L", "01-004R", db)                  # 004R 專用卻未標角色
    errs = validate_deck(_deck(_fill(db, page)))
    assert len(errs) == 1
    assert errs[0].code == "exclusive_card_without_character"


def test_load_deck_requires_a_character(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"name": "x", "pages": []}), encoding="utf-8")
    with pytest.raises(DeckError):
        from golden.engine.deck import load_deck
        load_deck("x", p)


def test_make_page_unknown_card():
    with pytest.raises(DeckError):
        make_page("ZZ", "YY", {})


def test_page_lock_conflict_between_left_and_right():
    """左右兩張各帶不同的指定頁面 → 這一頁同時要放兩個位置，組不出來。

    `Page.page_lock` 取左卡優先，不擋的話右卡那個限制會被靜默吃掉：
    把 R7 的卡配到 R6 的卡旁邊，整頁會被當成 R6，R7 的限制不翼而飛。
    """
    db = _db([_card("01-010L", "red"), _card("01-011R", "red"),
              _card("01-001L", "red", page_lock="R6"),
              _card("01-002R", "red", page_lock="R7")])
    pages = [make_page("01-010L", "01-011R", db) for _ in range(DECK_PAGES)]
    pages[7] = make_page("01-001L", "01-002R", db)      # R6 的位置，右卡卻是 R7
    errs = [e for e in validate_deck(_deck(pages)) if e.code == "page_lock_conflict"]
    assert len(errs) == 1 and errs[0].values["right"] == "01-002R", errs
