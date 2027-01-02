"""Task 3.1 / 3.3 驗證：真實起始卡池涵蓋度、卡圖關聯、預設牌組合法。"""

from __future__ import annotations

import ast
import collections
import json
import re
from pathlib import Path

from golden.engine.cards import GOLDEN_HP_BONUS, Card, card_db
from golden.engine.characters import Character, character_db
from golden.engine.deck import (
    CANDIDATES_PER_ROUND, DECK_PAGES, MAX_ROUNDS, Deck, Page,
    draw_round_of, list_decks, load_deck, lock_round, required_index_for,
    validate_deck,
)
from golden.engine.effects import (_ACTIONS, _BLOCKS, _OPS, ATK_OPS, DURATIONS, HEART_OPS,
                                   HP_OPS, KNOWN_STATS, LUCKY_SCOPES, PAGE_ATK_SCOPES,
                                   SCHEDULE_PHASES, heart_gate)
from golden.engine.engine import legal_picks, new_game, submit_pick
import pytest

from golden.api.views import (TEXT_LANGS, attr_table, attr_text, card_view, character_table,
                              skill_table)
from golden.api import views


def _all_action_types(card):
    types = set()

    def walk(effs):
        for eff in effs:
            if eff.get("timing") == "set":
                types.add("set")
            for act in eff.get("do", []):
                types.add(act["type"])
                if "each" in act:
                    types.add(act["each"]["type"])
    walk(card.effects)
    return types


def test_at_least_20_cards():
    assert len(card_db()) >= 20


def test_covers_five_effect_categories():
    seen = set()
    for card in card_db().values():
        seen |= _all_action_types(card)
    # 攻擊力增減 / 心之力增減 / 直接傷害 / 盾 / SET
    assert "atk" in seen
    assert "heart" in seen
    assert ("directDamage" in seen) or ("atkDiffDamage" in seen)
    assert "shield" in seen
    assert "set" in seen


def test_preset_decks_exist_and_valid():
    names = list_decks()
    assert len(names) >= 2, f"至少兩套預設牌組，目前：{names}"
    for name in names:
        deck = load_deck(name)
        errs = validate_deck(deck)
        assert not errs, f"牌組 {name} 不合法：{errs}"


def test_preset_decks_only_use_cards_whose_effects_are_implemented():
    """牌組 SHALL NOT 使用效果尚未實作完的卡（`Card.implemented`）。

    轉錄卡池時，遇到引擎還沒有的機制會留空 `effects` 並說明，不臆測也不硬套。
    那種卡一旦進了牌組，對局中就會是個謊——卡面印著效果，打出來卻不照辦。
    這條把它擋在牌組外，直到效果真的實作為止。

    `validate_deck` 也擋同一件事，但那條要有人去呼叫；這條直接掃過所有預設牌組。
    """
    pending = {c.number for c in card_db().values() if not c.implemented}
    for name in list_decks():
        used = {c.number for p in load_deck(name).pages for c in p.cards}
        bad = sorted(used & pending)
        assert not bad, f"牌組 {name} 用了效果尚未實作的卡：{bad}"


def test_card_page_locks_are_all_recognisable():
    """卡片宣告的指定頁面 SHALL 都是引擎認得的標記。

    `lock_round` 認不得的字串會回傳 None＝不限制——寫錯一個字（`R06`、`FR1`），
    卡面上的限制就靜默消失。卡圖普查記的是 R3/R4/R6/R7/R8/R9/FR 七種。
    """
    bad = []
    for card in card_db().values():
        if card.page_lock is None:
            continue
        if lock_round(card.page_lock) is None or required_index_for(card.page_lock) is None:
            bad.append((card.number, card.page_lock))
    assert not bad, f"無法辨識的指定頁面標記：{bad}"


def test_preset_decks_actually_exercise_page_lock():
    """每副預設牌組 SHALL 至少有一頁帶指定頁面，且位置與它指定的回合相符。

    `validate_deck` 會擋位置錯的牌組，但一副完全沒有指定頁面的牌組也能通過——
    那樣這條規則就是睡著的。這裡要求它真的被用到。
    """
    for name in list_decks():
        deck = load_deck(name)
        locked = {i: p.page_lock for i, p in enumerate(deck.pages) if p.page_lock}
        assert locked, f"牌組 {name} 一頁指定頁面都沒有，page_lock 形同關閉"
        for i, lock in locked.items():
            assert draw_round_of(i) == lock_round(lock), (
                f"牌組 {name} 第 {i + 1} 對頁是 {lock}，卻在第 {draw_round_of(i)} 回合抽到"
            )


def test_preset_decks_use_each_card_once():
    """預設牌組 SHALL 由 24 張不重複的卡組成。

    早期卡池只有十來張可用，預設牌組靠重複同一張卡湊滿 12 對頁；
    卡池補到 152 張之後沒有理由再這樣，而且重複會讓「牌組裡有幾張金色化的卡」
    這類以牌組組成為基數的效果變得難以解讀。
    """
    for name in list_decks():
        used = [c.number for p in load_deck(name).pages for c in p.cards]
        dup = sorted({n for n in used if used.count(n) > 1})
        assert not dup, f"牌組 {name} 重複使用了：{dup}"
        assert len(used) == DECK_PAGES * 2


def test_preset_decks_pair_native_partners():
    """預設牌組的每一頁 SHALL 是原生搭檔（連号 nL+(n+1)R）。

    這是本專案自訂的組成原則，不是規則——規則只要求左右同色、左 L 右 R。
    寫成測試是因為它是刻意的選擇：連号有 +2，而整套卡本來就以 nL/(n+1)R 成對設計。
    """
    for name in list_decks():
        loose = [f"{p.left.number}+{p.right.number}"
                 for p in load_deck(name).pages if not p.consecutive]
        assert not loose, f"牌組 {name} 有非連号的頁：{loose}"


def _heart_gate(page):
    """這一頁要發動效果，最少需要多少心之力（取左右兩卡門檻裡高的那個）。"""
    return max(heart_gate(c.effects) for c in page.cards)


def test_preset_deck_pages_are_affordable_when_they_arrive():
    """自由位置的頁 SHALL 不早於它的心之力門檻抽到。

    心之力每回合開始 +1，所以第 r 回合手上大約就是 r 點：把「心6以上」的頁排在
    第 2 回合抽到，它整局都只是一張沒有效果的卡。指定頁面的位置是卡圖釘死的，
    不在此限——那幾張（各角色的 legend，心7／心10）本來就要靠牌組裡的心之力加成
    才開得了，是卡片設計的一部分，不是組牌失誤。
    """
    for name in list_decks():
        for i, page in enumerate(load_deck(name).pages):
            if page.page_lock:
                continue
            gate, arrives = _heart_gate(page), draw_round_of(i)
            assert gate <= arrives, (
                f"牌組 {name} 第 {i + 1} 對頁（{page.left.number}+{page.right.number}）"
                f"需要心之力 {gate}，卻在第 {arrives} 回合就抽到"
            )


def test_preset_decks_can_switch_on_their_own_locked_pages():
    """帶指定頁面的頁若有心之力門檻，牌組 SHALL 在它抽到之前就有心之力加成可用。

    各角色的 legend 釘在第 6〜7 回合、卻要心7／心10，光靠每回合 +1 永遠差一截。
    牌組裡要有能補上那段差距的頁，而且要排在它前面——否則這張牌組的招牌卡一局都開不了。
    """
    for name in list_decks():
        deck = load_deck(name)
        for i, page in enumerate(deck.pages):
            gate = _heart_gate(page)
            if not page.page_lock or gate == 0:
                continue
            arrives = draw_round_of(i)
            boost = 0

            def heart_gain(actions):
                got = 0
                for act in actions:
                    if (act.get("type") == "heart" and act.get("op") == "add"
                            and act.get("of", "self") in ("self", "both")
                            and act.get("value", 0) > 0):
                        got += act["value"]
                    got += heart_gain(act.get("do", []))      # when／scheduleNextRound
                    if "each" in act:
                        got += heart_gain([act["each"]])      # perN
                return got

            for j, other in enumerate(deck.pages):
                if draw_round_of(j) >= arrives:
                    continue
                for card in other.cards:
                    for eff in card.effects:
                        boost += heart_gain(eff.get("do", []))
            assert arrives + boost >= gate, (
                f"牌組 {name} 的 {page.left.number}+{page.right.number} 在第 {arrives} 回合抽到、"
                f"需要心之力 {gate}，但它之前的頁只提供得了 +{boost}"
            )


def test_every_character_has_a_preset_deck():
    """每位角色 SHALL 有一套可直接對戰的預設牌組（且 HP 來自角色）。"""
    by_char = {load_deck(n).character.id: n for n in list_decks()}
    assert set(by_char) == set(character_db()), f"角色與預設牌組未對齊：{by_char}"
    for cid, name in by_char.items():
        deck = load_deck(name)
        assert deck.base_hp == character_db()[cid].base_hp + GOLDEN_HP_BONUS * 2 * DECK_PAGES


def test_exclusive_cards_name_a_known_character():
    """星框卡 SHALL 標示所屬角色，且該角色 SHALL 在角色表中。"""
    known = {ch.name_ja for ch in character_db().values()}
    for card in card_db().values():
        if not card.exclusive:
            continue
        assert card.character, f"{card.number} 是角色專用卡卻未標示所屬角色"
        assert card.character in known, f"{card.number} 的角色 {card.character} 不在角色表"


def test_generic_cards_do_not_name_a_character():
    """圓框通用卡 SHALL NOT 標示角色。

    character 欄位的意思是牌組歸屬，只有星框專用卡才有。卡面上畫了誰
    （ヨポポ、水野スズメ…）不構成歸屬，標上去會讓人誤以為那張卡進不了別的牌組。
    """
    offenders = [c.number for c in card_db().values() if not c.exclusive and c.character]
    assert not offenders, f"通用卡不該標角色：{offenders}"


# 文本檔的形狀：以 cards.zh-TW.json 為基準，別的語言得長一樣。
TEXT_SHAPE_REF = "zh-TW"

# 各語言文本檔自己的帳：記「這個名字在姊妹專案查無，是本專案另訂的」與其依據。
# 查得到多少名字因語言而異，所以這兩張表不參與形狀比對。
OWN_ACCOUNTS = frozenset({"_coined", "_sourced_as"})

# 還在翻的檔案自己掛這個旗子。沒翻完不是錯誤，是進度；但「翻完了卻忘了把旗子拿掉」
# 是錯誤，所以下面有一條測試專門釘它（見 test_an_unfinished_text_file_really_is_unfinished）。
INCOMPLETE = "_incomplete"


def _text_file(lang: str) -> dict | None:
    import json
    from golden.paths import data_dir
    path = data_dir() / f"cards.{lang}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _untranslated(doc: dict) -> list[str]:
    """還沒填的欄位（值是 null）。回傳 `鍵.欄位` 形式，方便失敗訊息直接指路。"""
    out = []
    for key, value in doc.items():
        if key.startswith("_") and not isinstance(value, dict):
            continue
        if isinstance(value, dict):
            for field, leaf in value.items():
                if leaf is None:
                    out.append(f"{key}.{field}")
        elif value is None:
            out.append(key)
    return out


# 有文本檔的語言。英文檔分六批填，填到一半的檔案掛著 _incomplete 旗子，
# 下面這些「每一張都要有譯文」的檢查對它自動略過；旗子一拿掉就自動開始嚴格要求。
def _require_text_file(lang: str) -> None:
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立（add-trilingual-ui 任務 7.1）")
    if doc.get(INCOMPLETE):
        pytest.skip(f"data/cards.{lang}.json 還在填（剩 {len(_untranslated(doc))} 欄）")


@pytest.mark.parametrize("lang", [la for la in TEXT_LANGS if la != TEXT_SHAPE_REF])
def test_every_text_file_has_the_same_shape(lang: str):
    """各語言文本檔 SHALL 鍵結構一致（card-content〈各語言檔形狀一致〉）。

    為什麼要釘形狀而不只釘內容：少一張卡的鍵，失敗方式是那張卡悄悄落回日文，
    畫面看起來正常；多一個鍵（打錯卡號）則是永遠不會被讀到的死譯文。兩種都
    不會自己冒出來，只能靠對照另一份檔案的形狀才看得見。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立（add-trilingual-ui 任務 7.1）")
    ref = _text_file(TEXT_SHAPE_REF)
    assert ref is not None, f"基準檔 data/cards.{TEXT_SHAPE_REF}.json 不見了"

    # 多出來的底線鍵是那一份檔案自己的帳（進度旗子、另訂詞的出處），不必每種語言都有。
    # 卡號與共用表的鍵則一個都不能差：少一個，那張卡悄悄落回日文；多一個，是死譯文。
    # 另訂詞的帳連「兩邊都有」時也不比對內容：各語言在姊妹專案查得到的名字本來就
    # 不一樣多，逼它們列同一組鍵只會逼出假的一致。
    keys, ref_keys = set(doc) - OWN_ACCOUNTS, set(ref) - OWN_ACCOUNTS
    extra = {k for k in keys - ref_keys if not k.startswith("_")}
    assert not extra and not (ref_keys - keys), (
        f"{lang} 多出 {sorted(extra)}、少了 {sorted(ref_keys - keys)}")

    for key in sorted(ref_keys):
        want, got = ref[key], doc[key]
        if not isinstance(want, dict):
            assert isinstance(got, str) and got.strip(), f"{lang} 的 {key} 應是一段非空文字"
            continue
        assert isinstance(got, dict), f"{lang} 的 {key} 應是一張表"
        assert set(got) == set(want), (
            f"{lang} 的 {key} 多出 {sorted(set(got) - set(want))}、"
            f"少了 {sorted(set(want) - set(got))}")
        for field, leaf in got.items():
            ref_leaf = want[field]
            if isinstance(ref_leaf, dict):
                assert isinstance(leaf, dict) and set(leaf) == set(ref_leaf), (
                    f"{lang} 的 {key}.{field} 欄位與基準不一致")
                leaves = leaf.items()
            else:
                leaves = [(field, leaf)]
            for name, v in leaves:
                assert v is None or (isinstance(v, str) and v.strip()), (
                    f"{lang} 的 {key}.{name} 既不是 null（還沒翻）也不是一段非空文字")


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_an_unfinished_text_file_really_is_unfinished(lang: str):
    """掛著 `_incomplete` 的檔案 SHALL 真的還有空欄。

    這條是上面那個 skip 的對價。旗子讓「每張卡都要有譯文」整組暫時噤聲，
    所以翻完後忘了拿掉旗子，就等於把一整組檢查永久關掉而沒人會發現。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立")
    if not doc.get(INCOMPLETE):
        return
    assert _untranslated(doc), (
        f"data/cards.{lang}.json 已經沒有空欄了，把 {INCOMPLETE} 拿掉，"
        f"那整組逐張檢查才會重新生效")


SHARED_TABLES = ("_characters", "_skills", "_attributes")


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_the_shared_tables_are_filled_before_the_cards(lang: str):
    """共用表（角色名／能力／屬性）SHALL 先填滿，不受 `_incomplete` 的豁免。

    卡片可以一批一批翻，共用表不行：它只有 42 個欄位，而且每一張卡的詳情、
    每一份牌組一覽都讀得到它。留一個 null 在這裡，畫面上就是一個日文詞混在
    英文句子裡，而那正是 6.2 要收掉的東西。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立（add-trilingual-ui 任務 7.1）")
    holes = [h for h in _untranslated(doc) if h.split(".")[0] in SHARED_TABLES]
    assert not holes, f"{lang} 的共用表還有空欄：{holes}"


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_coined_terms_point_at_terms_that_exist(lang: str):
    """`_coined` 列的 SHALL 都是表裡真的有的詞（`card-content`〈另訂者皆有標示〉）。

    這份清單的用處是「哪些詞沒有出處」。拼錯一個詞，它就同時變成兩個謊：
    那個詞看起來查證過了，而清單裡多一筆指不到任何東西的帳。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立")
    coined = doc.get("_coined") or {}
    known = set().union(*(set(doc.get(t, {})) for t in SHARED_TABLES))
    known |= {c.name_ja for c in card_db().values()}
    stray = sorted(set(coined) - known)
    assert not stray, f"{lang} 的 _coined 指到表裡沒有的詞：{stray}"


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_a_card_is_translated_all_at_once_or_not_at_all(lang: str):
    """一張卡 SHALL 要嘛兩欄都填、要嘛兩欄都空（日文沒有效果文的除外）。

    分批翻的真正風險不是「還沒翻到」，是「翻了一半」：卡名有了、效果文沒有，
    那張卡看起來已經處理過，實際上效果文悄悄落回日文，而 `_incomplete` 讓
    逐張檢查正在噤聲，沒有人會發現。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立")
    half = []
    for card in card_db().values():
        entry = doc.get(card.number) or {}
        name, effect = entry.get("name"), entry.get("effect")
        if name is None and effect is None:
            continue
        if name is None or (card.effect_ja and effect is None):
            half.append(card.number)
    assert not half, f"{lang} 有翻一半的卡：{half}"


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_already_translated_cards_agree_on_a_name(lang: str):
    """已經填好的卡之間 SHALL 同一個日文名只有一種譯名（`card-content`〈譯名一致〉）。

    `test_one_translation_per_japanese_name` 是全檔版，填完才生效；這一條在
    分批途中就擋得住——同名的兩張卡常常分屬不同批次（如 01-021L 與 01-029L），
    等到填完才發現用詞漂掉，要回頭改的是六批的量而不是一批。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立")
    by_ja: dict[str, set[str]] = {}
    for card in card_db().values():
        name = (doc.get(card.number) or {}).get("name")
        if name:
            by_ja.setdefault(card.name_ja, set()).add(name)
    clashes = {ja: sorted(v) for ja, v in by_ja.items() if len(v) > 1}
    assert not clashes, f"同一日文名有多種 {lang} 譯名：{clashes}"


# 姊妹專案 ../gash_card_battle 是另一款作品（THE CARD BATTLE）的卡表，兩邊共用原作的
# 人名與咒語名。英文譯名以**卡號對照**從那裡查，不是音譯——見 docs/skills-ja.md。
SISTER = Path(__file__).resolve().parents[2] / "gash_card_battle/data"


def _sister_index(lang: str = "en") -> dict[str, str] | None:
    """姊妹專案的「日文 → 該語言」對照：卡名走 name_ja、屬性走 attr 欄。"""
    try:
        theirs = json.loads((SISTER / f"cards.{lang}.json").read_text(encoding="utf-8"))
        ja = json.loads((SISTER / "cards.ja.json").read_text(encoding="utf-8"))
    except OSError:
        return None
    idx: dict[str, str] = {}
    for key, card in theirs.items():
        if key.startswith("_") or not isinstance(card, dict):
            continue
        if card.get("name_ja") and card.get("name"):
            idx.setdefault(card["name_ja"], card["name"])
        other = ja.get(key)
        if isinstance(other, dict) and other.get("attr") and card.get("attr"):
            idx.setdefault(other["attr"], card["attr"])
    return idx


def _our_terms(doc: dict) -> dict[str, set[str]]:
    """本專案在該語言用到的每個專有名詞：日文 → 我們寫過的**所有**譯法。

    收全部而不是最後一張：同一個日文名可能對到多張卡，只要有一張寫錯，後面一張
    正確的就會把它蓋掉，錯的那張永遠不會被看見。

    角色能力名也算在內。姊妹專案是另一款作品，它沒有這一套能力，所以 18 個名字
    必然都是本專案另訂的——但「必然查無」和「沒去查」在檔案裡長得一樣，仍然要有帳。
    """
    terms: dict[str, set[str]] = {}
    for table in ("_characters", "_attributes"):
        for ja, got in (doc.get(table) or {}).items():
            terms.setdefault(ja, set()).add(got)
    for ja, skill in (doc.get("_skills") or {}).items():
        terms.setdefault(ja, set()).add(skill["name"])
    for card in card_db().values():
        terms.setdefault(card.name_ja, set()).add(doc[card.number]["name"])
    return terms


@pytest.mark.allow_skip("刻意不要求 CI 有姊妹專案 repo 在場：這條查的是與 ../gash_card_battle "
                        "的譯名一致，對方不在時沒有東西可查")
def test_every_english_name_is_either_looked_up_or_declared_as_ours():
    """每個英文專有名詞 SHALL 要嘛對得上姊妹專案，要嘛在 `_coined`／`_sourced_as` 有交代。

    為什麼需要這一條：音譯一個咒語名永遠「看起來沒問題」——`Rerudo` 和 `Reludo`
    一樣像樣，而只有卡號對照分得出哪個是原作用的。沒有這條檢查，查證過的譯名與
    當場編的譯名在檔案裡長得一模一樣，下一個人沒有辦法分辨。

    `_sourced_as` 是「查得到但日文寫法不同」的那一類（片假名對漢字、全形數字對半形）：
    它要指出對方的日文寫法，而且英文必須真的等於對方那一筆，否則就只是另一種編造。
    """
    _assert_names_are_accounted_for("en")


@pytest.mark.allow_skip("刻意不要求 CI 有姊妹專案 repo 在場，同上一條")
def test_every_chinese_name_is_either_looked_up_or_declared_as_ours():
    """每個中文專有名詞 SHALL 要嘛對得上姊妹專案，要嘛在 `_coined`／`_sourced_as` 有交代。

    為什麼中文也要一條：英文有這條檢查、中文沒有的那段期間，英文的咒語名一個不差地
    從姊妹專案查了過來，中文的 `ラシルド` 卻被當場音譯成「拉西爾多」——姊妹專案寫的是
    「啦噓魯多」。同一份卡、同一條〈譯名一致〉，有檢查的那一半是對的，沒檢查的那一半
    不是。`ジケルド`／`ポルク`／`コポルク` 也都這樣漂走過，而音譯看起來永遠沒問題。
    """
    _assert_names_are_accounted_for("zh-TW")


def test_every_text_language_has_a_name_accounting_test():
    """`TEXT_LANGS` 的每一種語言 SHALL 都有人呼叫 `_assert_names_are_accounted_for`。

    上面兩條查帳是各自硬寫語言的具名測試，而不是一條 parametrize：它們的 docstring
    記著各自的來歷（音譯為什麼永遠看起來沒問題、`ラシルド` 是怎麼漂走的），併成一條
    就會把那兩段理由沖掉。硬寫的代價是漏接——卡名、效果文、屬性那些檢查都吃
    `TEXT_LANGS`，放進第三個文本檔就自動跟上，查帳卻要有人記得再寫一個函式。
    而「沒人記得」正是中文當初漂走的那個形狀：有檢查的那半是對的，沒檢查的那半
    沒人知道它不是。

    這條讀原始碼而不是在執行時記錄誰被呼叫過：只跑這一條測試時，記錄式的作法會
    看到空集合然後通過——那是最需要它說話的時候。
    """
    calls = ast.walk(ast.parse(Path(__file__).read_text(encoding="utf-8")))
    checked = {
        node.args[0].value
        for node in calls
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_assert_names_are_accounted_for"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    missing = sorted(set(TEXT_LANGS) - checked)
    assert not missing, (
        f"這些語言沒有查帳測試：{missing}；已有的是 {sorted(checked)}。"
        "照那兩條的樣子各加一條具名測試，連同『為什麼這一條存在』。"
    )


def _assert_names_are_accounted_for(lang: str) -> None:
    """一份文本檔的查帳：每個名字要嘛照抄姊妹專案，要嘛在帳上說清楚為什麼沒照抄。

    兩種語言共用同一套判斷，而不是各寫一份：中文那半當初就是因為「只有英文有檢查」
    才漂走的，分成兩份實作只會讓同樣的事再發生一次。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立")
    idx = _sister_index(lang)
    if idx is None:
        pytest.skip(f"找不到姊妹專案卡表（{SISTER}）")

    coined, aka = doc.get("_coined") or {}, doc.get("_sourced_as") or {}
    terms = _our_terms(doc)

    undeclared, wrong, stale = [], [], []
    for ja, got in sorted((ja, g) for ja, gs in terms.items() for g in gs):
        if ja in aka:
            key = aka[ja]
            if key not in idx:
                stale.append(f"{ja}（_sourced_as 指向 {key}，對方沒有這一筆）")
            elif idx[key] != got:
                wrong.append(f"{ja}：我們寫 {got!r}，{key} 那邊是 {idx[key]!r}")
            continue
        if ja in coined:
            if ja in idx and idx[ja] == got:
                stale.append(f"{ja}（標成另訂，其實對方就是 {got!r}）")
            continue
        if ja not in idx:
            undeclared.append(ja)
        elif idx[ja] != got:
            wrong.append(f"{ja}：我們寫 {got!r}，對方是 {idx[ja]!r}")
    assert not undeclared, f"{lang} 查無出處又沒列進 _coined：{sorted(undeclared)}"
    assert not wrong, f"{lang} 與姊妹專案不一致又沒交代：{wrong}"
    assert not stale, f"{lang} 的 _coined／_sourced_as 帳過期了：{stale}"


@pytest.mark.allow_skip("刻意不要求 CI 有姊妹專案 repo 在場，同上面兩條查帳")
@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_every_reason_in_the_account_cites_the_sister_project_correctly(lang: str):
    """`_coined` 寫的依據若引用姊妹專案的某一筆（``\u0060X\u0060→Y``），那一筆 SHALL 真的是 Y。

    很多筆依據不是「查無，另訂」而是「人名部分用其 `ティオ`→蒂歐」——依據的價值全在
    那個引用上。引錯的依據比沒有依據更糟：它看起來像查證過的。姊妹專案改掉一個譯名
    時，會過期的也正是這些引用，而不是譯名本身。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立")
    idx = _sister_index(lang)
    if idx is None:
        pytest.skip(f"找不到姊妹專案卡表（{SISTER}）")

    bad = []
    for ja, reason in (doc.get("_coined") or {}).items():
        for m in re.finditer(r"`([^`]+)`", reason):
            src, after = m.group(1), reason[m.end():]
            # 檔案路徑不是引用；重提自己的日文主詞（「`氷結` 另訂為…」）也不是，
            # 但 ``\u0060主詞\u0060→Y`` 就是在宣稱對方那一筆怎麼寫，照查。
            if "/" in src or (src == ja and not after.startswith("→")):
                continue
            if not after.startswith("→"):
                # 沒有宣稱對方怎麼寫，那就只能是「查無」那一類
                if src not in idx and "查無" not in reason:
                    bad.append(f"{lang} {ja}：引 `{src}` 卻沒說對方怎麼寫，對方也查無這一筆")
                continue
            if idx.get(src) is None:
                bad.append(f"{lang} {ja}：引 `{src}`→…，但對方根本沒有這一筆")
            elif not after[1:].startswith(idx[src]):
                bad.append(f"{lang} {ja}：引 `{src}`→…，對方實際寫的是 {idx[src]!r}")
    assert not bad, "依據引錯了：" + "；".join(bad)



@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_character_names_have_translations(lang: str):
    """角色表的魔物與搭檔 SHALL 都有繁中譯名（cards.zh-TW.json 的 `_characters`）。

    卡片端不再單獨檢查：character 只有專用卡才有，而
    test_exclusive_cards_name_a_known_character 已保證它必在角色表內。
    """
    _require_text_file(lang)
    table = character_table(lang)
    used = {ch.name_ja for ch in character_db().values()}
    used |= {ch.partner_ja for ch in character_db().values() if ch.partner_ja}
    missing = sorted(n for n in used if n not in table)
    assert not missing, f"{lang} 的角色未列入譯名表：{missing}"


def test_every_character_has_both_avatars():
    """每位角色 SHALL 有魔物側與搭檔側兩個頭像出處，且都指向自己的專用卡。

    原作沒有獨立的頭像素材，頭像就是專用卡角落星框裡的那張臉，所以頭像出處
    必然是一張該角色的專用卡（見 Character.avatar）。指到別人的卡就是資料錯誤。
    """
    cards = card_db()
    for ch in character_db().values():
        for field in ("avatar", "partner_avatar"):
            av = getattr(ch, field)
            assert av, f"{ch.id} 缺少 {field}"
            card = cards.get(av["card"])
            assert card, f"{ch.id}.{field} 指向不存在的卡 {av['card']}"
            assert card.exclusive and card.character == ch.name_ja, (
                f"{ch.id}.{field} 指向 {av['card']}，那不是 {ch.name_ja} 的專用卡")
            x, y, w, h = av["rect"]
            assert 0 <= x and 0 <= y and w > 0 and h > 0 and x + w <= 1 and y + h <= 1


def test_all_avatar_rects_are_one_mirrored_pair():
    """頭像的取景框 SHALL 只有「左上」「右上」兩種，且互為鏡像。

    卡圖都經 tools/align_cards.py 裁成同一個卡框，星框在每張卡上的位置就一樣，
    一組比例便對全部卡圖通用。若這條開始失敗，多半是有人換了卡圖卻沒重跑對齊
    ——那時逐張微調 rect 只會把問題蓋掉，該做的是重跑對齊。
    L/R 版面是鏡像的，所以左側的 x SHALL 等於 1 − 右側的 x − 寬。
    """
    rects = {tuple(getattr(ch, f)["rect"]) for ch in character_db().values()
             for f in ("avatar", "partner_avatar")}
    assert len(rects) == 2, f"頭像取景框應只有兩種（左、右），實際有 {len(rects)} 種：{rects}"
    left, right = sorted(rects)
    assert left[1:] == right[1:], f"左右取景框只該差在 x：{left} / {right}"
    assert abs(left[0] - (1 - right[0] - right[2])) < 1e-6, (
        f"左右取景框不是鏡像：左 x={left[0]}，右側鏡像過來應是 {1 - right[0] - right[2]:.4f}")


def test_the_two_avatars_of_a_character_differ():
    """魔物與搭檔 SHALL 取自不同的卡：原生搭檔是一對 L/R 卡，各畫一個人。"""
    for ch in character_db().values():
        assert ch.avatar["card"] != ch.partner_avatar["card"], (
            f"{ch.id} 的兩個頭像取自同一張卡，其中一個必定是錯的")


def test_character_view_exposes_avatars():
    """介面 SHALL 取得到頭像出處與搭檔譯名，否則資訊列畫不出頭像。"""
    from golden.api.views import character_view
    for ch in character_db().values():
        view = character_view(ch)
        assert view["avatar"] == ch.avatar
        assert view["partner_avatar"] == ch.partner_avatar
        assert view["partner"], f"{ch.id} 的搭檔沒有可顯示的名字"


def test_preset_decks_equip_one_skill_per_side():
    """每套預設牌組 SHALL 魔物側與搭檔側各掛一個該角色的已實作能力。"""
    for name in list_decks():
        deck = load_deck(name)
        sides = sorted(s.side for s in deck.skills)
        assert sides == ["mamodo", "partner"], f"{name} 的能力側別：{sides}"
        for s in deck.skills:
            assert s.implemented, f"{name} 掛了未實作的能力 {s.name_ja}"
            assert deck.character.find_skill(s.name_ja) is s


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_skill_names_and_texts_have_translations(lang: str):
    """每個角色能力 SHALL 有中譯名與中譯效果文（cards.zh-TW.json 的 `_skills`）。"""
    _require_text_file(lang)
    table = skill_table(lang)
    missing = []
    for ch in character_db().values():
        for s in ch.skills:
            tr = table.get(s.name_ja)
            if not tr or not tr.get("name") or not tr.get("text"):
                missing.append(f"{ch.id}/{s.name_ja}")
    assert not missing, f"{lang} 的能力未列入譯名表或譯文不全：{missing}"


def test_skill_text_is_authoritative_japanese():
    """能力的 text_ja 是權威來源：不可為空，且與中譯分離。"""
    for ch in character_db().values():
        for s in ch.skills:
            assert s.text_ja.strip(), f"{ch.id}/{s.name_ja} 缺日文原文"


def test_decks_are_fixed_twelve_pages():
    for name in list_decks():
        deck = load_deck(name)
        assert len(deck.pages) == DECK_PAGES == 12, f"{name} 須固定 12 對頁"


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_translation_covers_every_card(lang: str):
    """每張卡都要有非空的中譯卡名與效果文（效果文空字串代表漏翻）。"""
    _require_text_file(lang)
    cards = card_db()
    missing_name = [no for no, c in cards.items() if not card_view(c)["name"].get(lang)]
    assert not missing_name, f"缺 {lang} 卡名：{missing_name}"
    no_effect = [no for no, c in cards.items()
                 if c.effect_ja and not card_view(c)["effect"].get(lang)]
    assert not no_effect, f"有日文效果文卻無 {lang} 譯文：{no_effect}"


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_one_translation_per_japanese_name(lang: str):
    """同一個日文卡名 SHALL 只對應一種中譯（沿用姊妹專案 card-data 的翻譯規範）。"""
    _require_text_file(lang)
    by_ja: dict[str, set[str]] = {}
    for card in card_db().values():
        by_ja.setdefault(card.name_ja, set()).add(card_view(card)["name"].get(lang, ""))
    clashes = {ja: sorted(v) for ja, v in by_ja.items() if len(v) > 1}
    assert not clashes, f"同一日文名有多種 {lang} 譯名：{clashes}"


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_every_attribute_is_declared_in_translation_table(lang: str):
    """卡池用到的每個日文屬性都要在 _attributes 表中有明確對應，

    即使譯名與日文字形相同（如「雷」）也要列出——缺漏時表示沒人判斷過該屬性，
    日文字形（如「格闘」）就會直接漏到繁中介面上。
    """
    _require_text_file(lang)
    table = attr_table(lang)
    used = {c.attribute for c in card_db().values() if c.attribute}
    assert not (used - set(table)), f"{lang} 的屬性未列入譯名表：{sorted(used - set(table))}"


def test_japanese_glyphs_do_not_leak_into_the_chinese_attribute_names():
    """「格闘」在繁中介面須呈現為「格鬥」（card-content〈日文字形不漏到介面〉）。"""
    assert attr_text("格闘").get("zh-TW") == "格鬥"


def _vanilla_deck(name):
    def c(no):
        return Card(number=no, name_ja="v", color="red", atk=0, rarity="c",
                    exclusive=False, character=None, attribute=None, effect_ja="", effect_icon=None)
    page = Page(c("V-L"), c("V-R"))   # 左頁 L 卡、右頁 R 卡（卡號尾碼決定位置）
    return Deck(name, [page for _ in range(DECK_PAGES)],
                Character(id="t", name_ja="テスト", base_hp=100))


def test_three_candidates_maintained_all_ten_rounds():
    """固定 12 對頁、依序抽：10 回合開始時都應有 3 個候選。用 0 攻牌組避免提早 KO。"""
    g = new_game(_vanilla_deck("a"), _vanilla_deck("b"), seed=3)
    seen_rounds = 0
    while g.phase != "over":
        seen_rounds += 1
        for actor in (0, 1):
            assert len(legal_picks(g, actor)) == CANDIDATES_PER_ROUND, \
                f"第 {g.round} 回合玩家 {actor} 候選應為 {CANDIDATES_PER_ROUND}"
        submit_pick(g, 0, legal_picks(g, 0)[0])
        submit_pick(g, 1, legal_picks(g, 1)[0])
    assert seen_rounds == MAX_ROUNDS == 10


# --- 效果 DSL 的靜態檢查 -------------------------------------------------
#
# 轉錄卡池時，`effects` 是手寫的 JSON。打錯一個動作型別或 stat 名稱，引擎要到
# 那張卡真的被打出來才會丟 ValueError——而且是在對局中途。卡池有 180 張（最終 603 張），
# 不可能靠對局覆蓋到每一張。這幾條在載入時就把整個卡池與角色能力掃過一遍。

_NESTED_ACTION_KEYS = ("do", "each", "lucky", "unlucky")


def _walk_actions(actions):
    """展開巢狀動作：scheduleNextRound.do、perN.each、luck.lucky/unlucky。"""
    for act in actions:
        yield act
        for key in _NESTED_ACTION_KEYS:
            nested = act.get(key)
            if isinstance(nested, dict):
                yield from _walk_actions([nested])
            elif isinstance(nested, list):
                yield from _walk_actions(nested)


def _cond_errors(cond, where):
    """條件的結構錯誤。stat 是否存在以引擎的 KNOWN_STATS 為準，避免清單在測試裡走樣。"""
    if not cond:
        return []
    if "all" in cond or "any" in cond:
        errs = []
        for sub in list(cond.get("all", [])) + list(cond.get("any", [])):
            errs += _cond_errors(sub, where)
        return errs
    stat = cond.get("stat")
    if stat is None:
        return [f"{where}：條件沒有 stat：{cond}"]
    if cond.get("of", "self") not in ("self", "opponent", "both"):
        return [f"{where}：條件的 of 不合法：{cond}"]
    if stat == "round":
        if cond.get("op") not in _OPS:
            return [f"{where}：round 條件的 op 不合法：{cond}"]
        value = cond.get("value")
        if value != "final" and not isinstance(value, int):
            return [f"{where}：round 條件的 value 不合法：{cond}"]
        return []
    if stat == "pageAttribute":
        if not cond.get("has"):
            return [f"{where}：pageAttribute 條件缺 has：{cond}"]
        return []
    if stat not in KNOWN_STATS:
        return [f"{where}：未知 stat「{stat}」：{cond}"]
    cmp = cond.get("cmp")
    if cmp is not None:
        if cmp not in ("self_gt_opp", "self_lt_opp"):
            return [f"{where}：未知 cmp「{cmp}」：{cond}"]
        return []
    if cond.get("op") not in _OPS:
        return [f"{where}：條件的 op 不合法：{cond}"]
    if not isinstance(cond.get("value"), int):
        return [f"{where}：條件的 value 不是整數：{cond}"]
    return []


#: 動作型別 → 它那些「只收得了幾個值」的參數該落在哪個集合裡。
#: 值都讀引擎的常數，不在測試裡另抄一份清單——清單抄兩份就會有一份先過期。
#: 參數沒寫＝用預設值，不算錯；寫了但不在集合裡才是錯。
_ACTION_CHOICES = {
    "heart": {"op": HEART_OPS, "duration": DURATIONS},
    "atk": {"op": ATK_OPS},
    "hp": {"op": HP_OPS},
    "guaranteeLucky": {"scope": LUCKY_SCOPES},
    "pageAtk": {"scope": PAGE_ATK_SCOPES},
    "block": {"what": tuple(_BLOCKS)},
    "scheduleNextRound": {"phase": SCHEDULE_PHASES},
    "scheduleRound": {"phase": SCHEDULE_PHASES},
}


def _action_errors(act, where):
    """動作本身的參數錯誤：的選項值、以及幾個「少了就不會動」的必填欄位。

    必填欄位這一段是為了擋住**寫了動作卻漏了關鍵參數**的那種錯：`scheduleRound` 少了
    `round` 會在執行期才報錯，但卡片要進牌組才會被執行到，資料檢查這一關先攔下來。
    """
    kind = act.get("type")
    errs = []
    for key, allowed in _ACTION_CHOICES.get(kind, {}).items():
        if key in act and act[key] not in allowed:
            errs.append(f"{where}：{kind} 的 {key} 不合法「{act[key]}」，只收 {allowed}")
    if kind == "scheduleRound" and not isinstance(act.get("round"), int):
        errs.append(f"{where}：scheduleRound 需要 round（絕對回合數）：{act}")
    if kind == "scheduleNextRound" and "round" in act:
        errs.append(f"{where}：scheduleNextRound 不收 round，要指定回合請用 scheduleRound")
    if kind == "heart" and act.get("duration") == "round" and act.get("op") != "add":
        errs.append(f"{where}：單回合的心之力修正只支援 op=add：{act}")
    if kind == "block" and "what" not in act:
        errs.append(f"{where}：block 缺 what：{act}")
    return errs


def _effect_errors(effects, where):
    errs = []
    for eff in effects:
        timing = eff.get("timing", "onUse")
        if timing not in ("onUse", "set", "battleStart", "roundStart", "onReveal"):
            errs.append(f"{where}：未知 timing「{timing}」")
        errs += _cond_errors(eff.get("cond"), where)
        errs += _cond_errors(eff.get("setCond"), where)
        if timing != "set" and eff.get("setCond"):
            errs.append(f"{where}：非 SET 效果卻有 setCond，永遠不會被判定")
        for act in _walk_actions(eff.get("do", [])):
            kind = act.get("type")
            if kind not in _ACTIONS:
                errs.append(f"{where}：未知動作型別「{kind}」")
                continue
            if act.get("of", "self") not in ("self", "opponent", "both"):
                errs.append(f"{where}：動作的 of 不合法：{act}")
            errs += _action_errors(act, where)
    return errs


def test_every_card_effect_uses_a_mechanism_the_engine_has():
    """每張卡的 `effects` SHALL 只用引擎認得的動作型別、timing、stat 與運算子。

    留空的 `effects`（機制還沒做）不在此列——那由
    `test_preset_decks_only_use_cards_whose_effects_are_implemented` 擋在牌組外。
    """
    errs = []
    for card in sorted(card_db().values(), key=lambda c: c.number):
        errs += _effect_errors(card.effects, card.number)
    assert not errs, "卡片效果 DSL 有誤：\n" + "\n".join(errs)


def test_every_character_skill_uses_a_mechanism_the_engine_has():
    """角色能力與卡片效果共用同一套 DSL，所以同樣要掃。"""
    errs = []
    for char in character_db().values():
        for skill in char.skills:
            errs += _effect_errors(skill.effects, f"{char.id}／{skill.name_ja}")
    assert not errs, "角色能力 DSL 有誤：\n" + "\n".join(errs)


def test_a_round_scoped_heart_boost_does_not_count_towards_later_pages():
    """組牌介面的心之力提醒用的是 heart_gain，那是「排在前面的頁補得了多少」。

    「このラウンド中 心+5」（01-003L）只在打出的那一回合算數，幫不了後面的頁，
    所以不能計入。計入的話，把 01-003L 排在前面就會讓高門檻的頁看起來付得起。
    """
    from golden.engine.effects import heart_gain
    round_scoped = [{"timing": "onUse", "do": [
        {"type": "heart", "op": "add", "value": 5, "duration": "round", "of": "self"}]}]
    lasting = [{"timing": "onUse", "do": [
        {"type": "heart", "op": "add", "value": 5, "of": "self"}]}]
    assert heart_gain(round_scoped) == 0
    assert heart_gain(lasting) == 5
    assert heart_gain(card_db()["01-003L"].effects) == 0


# 「…1につき」的那個 1：英文說 for each／for every，不會把 1 重寫出來。
_PER_UNIT_ONE = re.compile(r"(?<![0-9])1(枚)?につき")
# 寫成英文字的數字（Fires once three rounds have passed）也算數。
_NUMBER_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
                 "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10"}


@pytest.mark.parametrize("lang", TEXT_LANGS)
def test_a_translation_never_drops_a_number_the_original_states(lang: str):
    """譯文 SHALL 帶齊日文原文寫出的每一個數字（`card-content`〈譯文不改寫原文〉）。

    這條擋的是任務 7.10 的失敗方式：某張卡的效果有一部分沒實作、或實作時做了
    詮釋，於是譯文順手照實作寫、把原文的另一半略掉。略掉的那一句在畫面上無聲
    無息——玩家看到的是一張比原作簡單的卡，而資料裡沒有任何地方說它被改過。
    數字是這種漏寫最容易留下的痕跡：少一個條件門檻或少一段效果，就少一個數字。
    """
    doc = _text_file(lang)
    if doc is None:
        pytest.skip(f"data/cards.{lang}.json 尚未建立")
    digits = re.compile(r"\d+")
    bad = []
    for card in card_db().values():
        if not card.effect_ja:
            continue
        want = collections.Counter(digits.findall(_PER_UNIT_ONE.sub("につき", card.effect_ja)))
        text = (doc[card.number] or {}).get("effect") or ""
        for word, value in _NUMBER_WORDS.items():
            text = re.sub(rf"\b{word}\b", value, text, flags=re.IGNORECASE)
        missing = want - collections.Counter(digits.findall(text))
        if missing:
            bad.append(f"{card.number} 少了 {sorted(missing.elements())}："
                       f"{card.effect_ja} ／ {text}")
    assert not bad, f"{lang} 的譯文漏掉原文的數字：" + "；".join(bad)


def test_a_language_is_recognised_by_its_file_not_by_a_list_in_the_code(tmp_path, monkeypatch):
    """多放一個文本檔 SHALL 就讓那個語言被認得（`localization`〈新增一種語言不需改動程式〉）。

    這條守的是那條不變式的最後一哩。介面文字那一側早就是掃目錄的（`_languages()` 掃
    `frontend/i18n/`），卡片文字這一側卻曾經是程式裡的一行 tuple——於是「只需新增文本」
    這句話在 README 寫下來的那一刻就是假的。現在兩側同一個做法，這條確認它確實如此。

    日文不算：它是權威資料本身而不是譯文（design 決策 1），所以即使有人放了
    `cards.ja.json`，也不該被當成一種譯文語言。
    """
    for name in ("cards.json", "cards.zh-TW.json", "cards.en.json", "cards.ja.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(views, "data_dir", lambda: tmp_path)
    assert views._text_langs() == ("en", "zh-TW"), (
        "既有的兩個文本檔沒被認出來，或 cards.json／cards.ja.json 被誤認成譯文語言")

    (tmp_path / "cards.fr.json").write_text("{}", encoding="utf-8")
    assert views._text_langs() == ("en", "fr", "zh-TW"), (
        "多放一個 cards.fr.json 之後 fr 沒有被認得——那表示語言清單還是寫死在程式裡，"
        "README 說的「新增一種語言只需新增文本」是假的")


# ---------- SET 卡（任務 7.13）----------

SET_PREFIX = "SET"
I18N_DIR = Path(__file__).resolve().parents[1] / "frontend/i18n"


def _set_cards() -> set[str]:
    return {n for n, c in card_db().items() if (c.effect_ja or "").startswith(SET_PREFIX)}


def test_a_card_that_prints_set_is_marked_as_one():
    """卡面以 `SET：` 開頭的卡 SHALL 帶 `effect_icon: "set"`，其餘 SHALL NOT 帶。

    漏標的代價只在畫面上看得見：前端據此把「效果」與「發動條件」分成兩行（`effectLines()`），
    沒標的那張就整段擠成一行。2026-12-25 查出 180 張裡有 11 張漏標（`01-124R` 等），
    逐張比對卡圖確認都印著同一個金色 `SET：` 徽章，是轉錄漏了而不是另有判準。

    客觀佐證：SET 卡的效果框是紅底、其餘是灰底，量下來紅底像素比例 0.376〜0.760 對
    0.000〜0.034，中間沒有任何一張落在灰色地帶——所以這 23 張就是全部。
    """
    marked = {n for n, c in card_db().items() if c.effect_icon == "set"}
    printed = _set_cards()
    assert marked == printed, (
        f"漏標：{sorted(printed - marked)}；誤標：{sorted(marked - printed)}")


@pytest.mark.parametrize("lang", ("zh-TW", "ja", "en"))
def test_a_set_card_splits_into_what_it_does_and_when_it_fires(lang: str):
    """每張 SET 卡的效果文在每一種語言下 SHALL 切得開（`battle-ui`）。

    切法本身是一條文本（`card.setTail`），程式只負責套用——所以切不開的失敗方式是
    「某一種語言的某張卡整段擠成一行」，而那只有打到那張卡才看得見。這條改成逐張問。

    也驗反面：沒標 SET 的卡不該被這條規則誤切。
    """
    catalogue = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    tail = re.compile(catalogue["card"]["setTail"])
    doc = _text_file(lang) or {}
    set_cards = _set_cards()
    for number, card in card_db().items():
        text = card.effect_ja if lang == "ja" else (doc.get(number) or {}).get("effect")
        if not text:
            continue
        m = tail.search(text)
        if number in set_cards:
            assert m and m.start() > 0, (
                f"{lang} 的 {number} 切不開：「{text}」比不到 /{tail.pattern}/，"
                f"畫面上會整段擠成一行")
        else:
            assert not m, (
                f"{lang} 的 {number} 不是 SET 卡卻比到了 /{tail.pattern}/：「{text}」")


# ---------- 預設牌組用滿了專用卡（2026-12-25 重排）----------


def _native_exclusive_pairs(character_ja: str) -> list[tuple[str, str]]:
    """某角色的專用卡能組出的原生搭檔（連号 nL+(n+1)R）。每位角色都是 18 張 = 9 組。"""
    db = card_db()
    own = {n for n, c in db.items() if c.exclusive and c.character == character_ja}
    out = []
    for n in sorted(own):
        if not n.endswith("L"):
            continue
        right = f"01-{int(n.split('-')[1][:-1]) + 1:03d}R"
        if right in own:
            out.append((n, right))
    return out


def _exclusive_pair_ceiling(pairs: list[tuple[str, str]]) -> int:
    """這 9 組裡最多能有幾組同時進同一副牌。

    卡住的是指定頁面：一個標記只對應一個對頁序號，所以兩組專用卡帶同一個標記時只能擇一
    （決策 15 的原則④）。五位角色各正好有一對這樣的衝突，所以上限都是 8。
    """
    db = card_db()
    by_lock: dict[str | None, int] = {}
    for left, right in pairs:
        lock = db[left].page_lock or db[right].page_lock
        by_lock[lock] = by_lock.get(lock, 0) + 1
    return len(pairs) - sum(n - 1 for lock, n in by_lock.items() if lock and n > 1)


def test_preset_decks_use_as_many_of_their_own_pairs_as_the_locks_allow():
    """每副預設牌組 SHALL 用滿指定頁面允許的專用卡組數（決策 15 原則③）。

    「以本角色的專用卡為骨幹」原本只是一句原則，沒有可量的下限，所以它安靜地沒有做到：
    2026-12-19 重組那天，ガッシュ 有 3 組、キャンチョメ 有 2 組專用卡的效果還沒實作，
    只好拿通用頁補位。180 張在 2026-12-20 全部實作完之後，那個理由就消失了，但牌組沒人回頭改——
    這條測試就是那個回頭的人。

    上限由指定頁面決定而不是固定 8：兩組專用卡帶同一個標記時只能擇一（五位角色各有一對
    這樣的衝突）。若日後卡池擴張到上限組數擠不進 12 對頁，這條要連同算法一起重想。
    """
    for name in list_decks():
        deck = load_deck(name)
        pairs = _native_exclusive_pairs(deck.character.name_ja)
        want = _exclusive_pair_ceiling(pairs)
        used = {(p.left.number, p.right.number) for p in deck.pages}
        got = sorted(p for p in pairs if p in used)
        missing = sorted(set(pairs) - used)
        assert len(got) == want, (
            f"牌組 {name} 只用了 {len(got)}/{len(pairs)} 組專用搭檔，指定頁面允許 {want} 組；"
            f"沒用到的是 {missing}")
