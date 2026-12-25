"""效果文裡的數值圖示（`frontend/icons.js` 的 tokenise + 各語言的 icon.rules）。

為什麼這支測試存在：哪個詞算哪個圖示，是整個改動裡唯一「會出錯而且不會有人發現」的部分。
把「攻擊傷害」當成攻擊力的圖示，畫面上看起來只是一個小黃閃電，沒有人會停下來；但那句話
的意思就變了。所以這裡逐張卡、逐語言掃過去，並以**三種語言的圖示種類與數量必須相同**
當對價——日文原文忠於卡面印刷，所以誤觸任一語言的同形詞都會讓那一語言多出一個圖示。

為什麼能測到：切法被抽成不碰 DOM 的純函式（`StatIcons.tokenise`），node 載得動。
畫出來長什麼樣是另一回事，那個要看畫面（見 tools/shot.py 與 tests/test_trilingual_ui.py）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "frontend/icons.js"
I18N_DIR = ROOT / "frontend/i18n"
LANGS = ("zh-TW", "ja", "en")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 才能執行前端模組")


def rules(lang: str) -> list:
    return json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))["icon"]["rules"]


def delta(lang: str) -> list:
    return json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))["icon"]["delta"]


def keyword(lang: str) -> list:
    return json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))["icon"]["keyword"]


def marks(lang: str) -> list:
    """app.js 餵給 tokenise 的就是這張接起來的表，所以測也要測接起來的。"""
    return keyword(lang) + delta(lang)


def tokenise(lines: list[str], rule_table, delta_table=None) -> list[list[dict]]:
    """把每一行餵給 node 執行的 StatIcons.tokenise，回傳片段清單。"""
    script = f"""
      const {{ tokenise }} = require({json.dumps(str(MODULE))});
      const [lines, rules, delta] = JSON.parse(require("fs").readFileSync(0, "utf8"));
      console.log(JSON.stringify(lines.map((l) => tokenise(l, rules, delta))));
    """
    r = subprocess.run(["node", "-e", script],
                       input=json.dumps([lines, rule_table, delta_table]),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ---------- 卡片文字 ----------

def _cards() -> list[dict]:
    data = json.loads((ROOT / "data/cards.json").read_text(encoding="utf-8"))
    return data["cards"] if isinstance(data, dict) else data


def _effects(lang: str) -> dict[str, str]:
    """卡號 → 該語言的效果文。日文是權威資料本身，在 cards.json 裡。"""
    cards = _cards()
    if lang == "ja":
        return {c["number"]: (c.get("effect_ja") or "") for c in cards}
    tr = json.loads((ROOT / f"data/cards.{lang}.json").read_text(encoding="utf-8"))
    return {c["number"]: ((tr.get(c["number"]) or {}).get("effect") or "") for c in cards}


@pytest.fixture(scope="module")
def icons_per_card() -> dict[str, dict[str, list[str]]]:
    """{語言: {卡號: [圖示代號…]}}，整個卡池掃一次。"""
    out = {}
    for lang in LANGS:
        eff = _effects(lang)
        numbers = list(eff)
        got = tokenise([eff[n] for n in numbers], rules(lang))
        out[lang] = {n: [p["icon"] for p in pieces if p.get("icon")]
                     for n, pieces in zip(numbers, got)}
    return out


def test_the_three_languages_put_the_same_icons_on_the_same_card(icons_per_card):
    """同一張卡在三種語言下的圖示種類與數量 SHALL 完全相同（`battle-ui`）。

    順序不比——語序本來就不同（日文「攻+15」、英文「+15 attack」），比的是多重集合。
    這條是整張對應表的對價：誤觸同形詞會讓某一語言多一個圖示，立刻紅。
    """
    base = {n: sorted(v) for n, v in icons_per_card["ja"].items()}
    for lang in ("zh-TW", "en"):
        bad = {n: (base[n], sorted(v)) for n, v in icons_per_card[lang].items()
               if sorted(v) != base[n]}
        assert not bad, (f"{lang} 有 {len(bad)} 張卡與日文的圖示對不起來："
                         + "；".join(f"{n} 日文{a} {lang}{b}" for n, (a, b) in
                                     list(bad.items())[:5]))


def test_every_language_marks_the_same_number_of_slots(icons_per_card):
    """三種語言的圖示總數與分項 SHALL 相同，且 SHALL NOT 是零。

    零的情況要擋：對應表全部失效時上一條會安靜地通過（三邊都是空的，自然相同）。
    """
    counts = {}
    for lang in LANGS:
        c: dict[str, int] = {}
        for icons in icons_per_card[lang].values():
            for i in icons:
                c[i] = c.get(i, 0) + 1
        counts[lang] = c
    assert len(set(map(json.dumps, (dict(sorted(c.items())) for c in counts.values())))) == 1, \
        f"三種語言的圖示分項不同：{counts}"
    total = sum(counts["ja"].values())
    assert total > 300, f"只標到 {total} 個圖示，對應表八成沒生效：{counts['ja']}"


# 卡面上明明是文字、卻長得像數值名稱的詞。每一個都逐字出現在第 1 彈的卡表裡；
# 原作自己就分得清楚——⚡ 是「攻這個數值」，而「攻撃ダメージ」在卡面上是印成文字的。
# 注意這幾份清單並不對稱，而那是對的：日文的「心」會咬到「会心」，繁中的「心之力」
# 不會咬到「會心」。該排除什麼是語言自己的事，所以排除清單也是各語言文本的一部分。
LOOKALIKES = {
    "ja": ("会心", "攻撃", "先攻", "後攻"),
    "zh-TW": ("會心", "攻擊傷害"),
    "en": ("critical", "attack damage"),
}


@pytest.mark.parametrize("lang", LANGS)
def test_a_word_that_merely_contains_a_stat_name_stays_text(lang: str):
    """包含數值名稱的其他詞 SHALL 原樣呈現為文字（`battle-ui`）。

    不是抽樣，是把卡池裡真正出現過的每一處都查一遍。
    """
    eff = _effects(lang)
    checked = 0
    for word in LOOKALIKES[lang]:
        lines = [t for t in eff.values() if word in t]
        assert lines, f"{lang} 的卡表裡根本沒有「{word}」，這條排除什麼都沒在擋"
        for line, pieces in zip(lines, tokenise(lines, rules(lang))):
            text_only = "".join(p["text"] for p in pieces if not p.get("icon"))
            assert word in text_only, f"{lang}：「{word}」被換成圖示了 — {line}"
            checked += line.count(word)
    assert checked, f"{lang} 一處都沒查到"


@pytest.mark.parametrize("lang", LANGS)
def test_every_exclusion_in_the_table_actually_excludes_something(lang: str):
    """表裡每一條排除 SHALL 拿掉就有卡會變——否則它是不會生效的死規則。

    這條同時是上一條的對價（排除清單整個失效會立刻紅）與一道防腐劑：
    2026-12-25 第一版的表裡，繁中的「會心」與英文的 critical 都是照著日文抄的，
    但那兩種語言根本沒有規則會咬到它們。不生效的規則只會讓人以為某件事有人在管。
    """
    eff = _effects(lang)
    lines = list(eff.values())
    full = tokenise(lines, rules(lang))
    for i, (pattern, icon, *_) in enumerate(rules(lang)):
        if icon:
            continue
        without = [r for j, r in enumerate(rules(lang)) if j != i]
        changed = [l for l, a, b in zip(lines, full, tokenise(lines, without)) if a != b]
        assert changed, (f"{lang} 的「{pattern}」是一條不會生效的排除："
                         f"拿掉它整個卡池一張都沒變")


# ---------- SET 的兩種位置 ----------

# 卡面只印圖示、沒有 SET 字樣的那三張（效果文把 SET 當成一個東西來指涉）
SET_AS_NOUN = ("01-133L", "01-145R", "01-174L")


@pytest.mark.parametrize("lang", LANGS)
def test_a_set_declaration_keeps_the_word_and_a_set_noun_does_not(lang: str):
    """行首宣告 SHALL 圖示與字樣都在；當名詞用 SHALL 只有圖示（`battle-ui`）。

    卡面上就是這樣印的：23 處宣告印「[手] SET：」，5 處名詞只印那隻手。
    """
    eff = _effects(lang)
    numbers = list(eff)
    got = tokenise([eff[n] for n in numbers], rules(lang))
    decl = noun = 0
    noun_cards = set()
    for n, pieces in zip(numbers, got):
        for p in pieces:
            if p.get("icon") != "set":
                continue
            if p["keep"]:
                decl += 1
            else:
                noun += 1
                noun_cards.add(n)
    assert decl == 23, f"{lang}：行首宣告的 SET 數到 {decl} 處，應該是 23"
    assert noun == 5, f"{lang}：當名詞用的 SET 數到 {noun} 處，應該是 5"
    assert noun_cards == set(SET_AS_NOUN), f"{lang}：當名詞用的卡是 {sorted(noun_cards)}"


@pytest.mark.parametrize("lang", LANGS)
def test_replacing_every_set_alike_would_be_caught(lang: str):
    """對價：讓 SET 一律保留字樣，上一條 SHALL 紅。"""
    flat = [[p, i, "keep"] for p, i, *_ in rules(lang)]
    eff = _effects(lang)
    numbers = [n for n in eff if n in SET_AS_NOUN]
    got = tokenise([eff[n] for n in numbers], flat)
    kept = [p for pieces in got for p in pieces if p.get("icon") == "set" and not p["keep"]]
    assert not kept, f"{lang}：讓 SET 一律保留字樣之後，名詞那幾處還是沒保留，這條變異沒生效"


# ---------- 沒有對應表的語言 ----------

def test_a_language_without_a_table_keeps_its_plain_text():
    """對應表缺席 SHALL 原樣呈現文字（add-stat-icons 決策 8）。

    這同時是上線方式（一種語言一種語言地開）與退路（把表清空就回到今天）。
    """
    eff = _effects("ja")
    lines = list(eff.values())
    for table in (None, []):
        for line, pieces in zip(lines, tokenise(lines, table)):
            assert pieces == [{"text": line}], f"沒有對應表卻切開了：{line} → {pieces}"


# ---------- 增減數字的顏色 ----------

@pytest.fixture(scope="module")
def marks_per_card() -> dict[str, dict[str, list[str]]]:
    """{語言: {卡號: [記號…]}}，整個卡池掃一次，用的是 app.js 接起來的那張表。"""
    out = {}
    for lang in LANGS:
        eff = _effects(lang)
        numbers = list(eff)
        got = tokenise([eff[n] for n in numbers], rules(lang), marks(lang))
        out[lang] = {n: [p["mark"] for p in pieces if p.get("mark")]
                     for n, pieces in zip(numbers, got)}
    return out


def _tally(per_card: dict[str, list[str]], prefix: str) -> dict[str, int]:
    c: dict[str, int] = {}
    for got in per_card.values():
        for m in got:
            if m.startswith(prefix):
                c[m] = c.get(m, 0) + 1
    return dict(sorted(c.items()))


def test_the_three_languages_colour_the_same_numbers(marks_per_card):
    """增減數字在三種語言下的種類與數量 SHALL 相同，而且 SHALL NOT 是零。

    卡面上 +N 是綠的、-N 是紅的，其餘數字是白的。三種語言寫的是同一張卡，
    所以該上色的地方必須一樣多——某個語言的表寫錯會讓它對不上。
    """
    counts = {lang: _tally(marks_per_card[lang], "num-") for lang in LANGS}
    assert len({json.dumps(c) for c in counts.values()}) == 1, \
        f"三種語言上色的數字不一樣多：{counts}"
    assert counts["ja"] == {"num-down": 32, "num-up": 120}, f"數出來是 {counts['ja']}"
    base = marks_per_card["ja"]
    for lang in ("zh-TW", "en"):
        bad = {n: (sorted(base[n]), sorted(v)) for n, v in marks_per_card[lang].items()
               if sorted(v) != sorted(base[n])}
        assert not bad, f"{lang} 有 {len(bad)} 張卡與日文上色的數字對不起來：{list(bad)[:5]}"


@pytest.mark.parametrize("lang", LANGS)
def test_only_a_signed_number_is_coloured(lang: str):
    """門檻、倍率與傷害量這些沒有正負號的數字 SHALL 原樣留白（卡面即如此）。

    也盯著 `%`：卡面上「会心率+30%」只有 `+30` 是綠的，`%` 是白的。
    """
    eff = _effects(lang)
    lines = list(eff.values())
    for line, pieces in zip(lines, tokenise(lines, rules(lang), delta(lang))):
        for p in pieces:
            if not p.get("mark"):
                continue
            assert p["text"][0] in "+-", f"{lang}：「{p['text']}」沒有正負號卻上了色 — {line}"
            assert p["text"][1:].isdigit(), f"{lang}：「{p['text']}」不只是一串數字 — {line}"
        plain = "".join(p["text"] for p in pieces if not p.get("mark") and not p.get("icon"))
        if "%" in line:
            assert "%" in plain, f"{lang}：% 被一起上色了 — {line}"


def test_a_language_without_a_delta_table_leaves_every_number_white():
    """沒有 delta 表 SHALL 一個數字都不上色（與 icon.rules 同一條退路）。"""
    eff = _effects("ja")
    lines = list(eff.values())
    for table in (None, []):
        marked = [p for pieces in tokenise(lines, rules("ja"), table)
                  for p in pieces if p.get("mark")]
        assert not marked, f"沒有 delta 表卻上了 {len(marked)} 處色"


def test_the_label_around_the_japanese_original_has_no_tokens_of_its_own():
    """「原文：{text}」這個標籤 SHALL NOT 含任何日文數值 token。

    卡片詳情下面那行原文是日文，所以整串（標籤加效果文）是用**日文**的表切的。
    標籤本身要是哪天寫成「原文の心：」之類，那個「心」就會變成一枚水藍的心，
    而沒有人會想到去看標籤。
    """
    labels = []
    for lang in LANGS:
        cat = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        labels.append(cat["card"]["original"].replace("{text}", ""))
    for label, pieces in zip(labels, tokenise(labels, rules("ja"))):
        icons = [p["icon"] for p in pieces if p.get("icon")]
        assert not icons, f"標籤「{label}」自己就會被切出 {icons}"


def test_a_rule_table_never_opens_a_capture_group_of_its_own():
    """規則的群組編號就是規則編號，所以規則自己 SHALL NOT 再開捕捉群組。

    開了會讓後面每一條都對錯規則——而且是安靜地對錯。要分組請用 `(?:…)`。
    """
    import re
    for lang in LANGS:
        for pattern, *_ in rules(lang) + marks(lang):
            groups = re.compile(pattern).groups
            assert groups == 0, f"{lang} 的「{pattern}」開了 {groups} 個捕捉群組"


# ---------- 關鍵詞的顏色 ----------

def _attribute_names(lang: str) -> list[str]:
    """該語言怎麼寫那 12 個屬性。日文是權威，其餘語言是 _attributes 的值。"""
    table = json.loads((ROOT / "data/cards.en.json").read_text(encoding="utf-8"))["_attributes"]
    if lang == "ja":
        return list(table)
    if lang == "en":
        return list(table.values())
    other = json.loads((ROOT / f"data/cards.{lang}.json").read_text(encoding="utf-8"))["_attributes"]
    return [other[ja] for ja in table]


def test_the_three_languages_colour_the_same_keywords(marks_per_card):
    """關鍵詞在三種語言下的種類與數量 SHALL 相同，而且 SHALL NOT 是零。

    卡面上「金色メモリー」是綠的、屬性名是水藍的。三種語言寫的是同一張卡，所以上色的
    地方必須一樣多。日文寫「格闘」、繁中寫「格鬥」、英文寫 Combat——任何一語漏譯或拼錯，
    那一語就會少掉一處，這條就紅。
    """
    counts = {lang: _tally(marks_per_card[lang], "kw-") for lang in LANGS}
    assert len({json.dumps(c) for c in counts.values()}) == 1, \
        f"三種語言上色的關鍵詞不一樣多：{counts}"
    assert counts["ja"] == {"kw-attr": 23, "kw-gold": 5}, f"數出來是 {counts['ja']}"
    base = marks_per_card["ja"]
    for lang in ("zh-TW", "en"):
        bad = {n: (sorted(base[n]), sorted(v)) for n, v in marks_per_card[lang].items()
               if sorted(v) != sorted(base[n])}
        assert not bad, f"{lang} 有 {len(bad)} 張卡與日文上色的詞對不起來：{list(bad)[:5]}"


@pytest.mark.parametrize("lang", LANGS)
def test_the_keyword_table_lists_every_attribute_the_way_the_card_data_spells_it(lang: str):
    """屬性名 SHALL 與卡片資料的 _attributes 一字不差地對上，12 種一個不少。

    屬性的名單是封閉的，而且譯名已經在 data/cards.*.json 裡了；這張表只是把它再寫一次，
    所以要跟那邊對帳。目前只有 5 種真的出現在效果文裡（雷／重力／格闘／幻惑／守護），
    其餘 7 種現在是空轉的規則——這裡刻意留著，因為名單封閉，不是猜的。
    """
    import re
    names = _attribute_names(lang)
    patterns = [p for p, mark in keyword(lang) if mark == "kw-attr"]
    assert len(patterns) == len(names) == 12, f"{lang}：表裡有 {len(patterns)} 條、資料有 {len(names)} 個"
    for name in names:
        hit = [p for p in patterns if re.fullmatch(p, name)]
        assert len(hit) == 1, f"{lang}：「{name}」對到 {len(hit)} 條規則"
    for p in patterns:
        hit = [n for n in names if re.fullmatch(p, n)]
        assert len(hit) == 1, f"{lang}：「{p}」對到 {len(hit)} 個屬性名"


@pytest.mark.parametrize("lang", LANGS)
def test_a_keyword_is_coloured_whole_and_nothing_else_with_it(lang: str):
    """上色的 SHALL 剛好是那個詞本身，不多不少。

    繁中寫的是「雷屬性頁面」，卡面上只有「雷」是水藍的，「屬性頁面」是白的；英文的
    Golden Memories 要整個進去、不能只進 Golden。規則寫寬了就會把半句話染色。
    """
    allowed = {k: None for k, m in keyword(lang) if m == "kw-gold"}
    words = set(_attribute_names(lang))
    eff = _effects(lang)
    lines = list(eff.values())
    for line, pieces in zip(lines, tokenise(lines, rules(lang), marks(lang))):
        for p in pieces:
            mark = p.get("mark") or ""
            if mark == "kw-attr":
                assert p["text"] in words, f"{lang}：水藍上在「{p['text']}」 — {line}"
            elif mark == "kw-gold":
                assert p["text"] in {"金色メモリー", "金色回憶", "Golden Memory", "Golden Memories"}, \
                    f"{lang}：綠色上在「{p['text']}」 — {line}"
    assert allowed, f"{lang} 沒有 kw-gold 規則"


def test_a_language_without_a_keyword_table_leaves_its_keywords_plain():
    """關鍵詞表缺席 SHALL 只少掉顏色，字一個不差（與 icon.rules 同一條退路）。"""
    eff = _effects("ja")
    lines = list(eff.values())
    plain = tokenise(lines, rules("ja"), delta("ja"))
    both = tokenise(lines, rules("ja"), marks("ja"))
    for line, a, b in zip(lines, plain, both):
        assert not [p for p in a if (p.get("mark") or "").startswith("kw-")], \
            f"沒有 keyword 表卻上了色 — {line}"
        assert "".join(p["text"] for p in a) == "".join(p["text"] for p in b), \
            f"加了 keyword 表之後字變了 — {line}"


def test_colouring_the_keywords_does_not_move_a_single_icon(icons_per_card):
    """加上色表 SHALL NOT 改變任何一個圖示。

    圖示先切、顏色後上，被圖示吃掉的字不會再被規則咬到。這條是那個順序的保險：
    英文的 Thunder 若排到 attack 前面、或規則橫跨圖示邊界，圖示數就會動。
    """
    for lang in LANGS:
        eff = _effects(lang)
        numbers = list(eff)
        got = tokenise([eff[n] for n in numbers], rules(lang), marks(lang))
        with_marks = {n: [p["icon"] for p in pieces if p.get("icon")]
                      for n, pieces in zip(numbers, got)}
        assert with_marks == icons_per_card[lang], f"{lang} 的圖示被上色表動到了"


# ---------- 記號與樣式的對帳 ----------

def _drawable_marks() -> list[str]:
    script = f'console.log(JSON.stringify(require({json.dumps(str(MODULE))}).MARKS));'
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_no_language_asks_for_a_mark_that_cannot_be_drawn():
    """文本用到的每個記號 SHALL 是畫得出來的那幾個之一。

    記號就是 CSS 類別名，寫錯一個字的後果是那段字沒有顏色——而且安靜地沒有。
    """
    drawable = set(_drawable_marks())
    for lang in LANGS:
        used = {mark for _, mark in marks(lang)}
        assert used <= drawable, f"{lang} 用了畫不出來的記號：{sorted(used - drawable)}"


def test_every_drawable_mark_has_a_colour_in_the_stylesheet():
    """MARKS 列出的每個記號 SHALL 在 style.css 裡真的有顏色。

    反過來對帳：列了卻沒有樣式，一樣是安靜地沒有顏色。
    """
    import re
    css = (ROOT / "frontend/style.css").read_text(encoding="utf-8")
    for mark in _drawable_marks():
        assert re.search(rf"\.{re.escape(mark)}\s*\{{", css), f"style.css 沒有 .{mark} 的顏色"
