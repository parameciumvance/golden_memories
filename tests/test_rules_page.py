"""規則說明頁的驗收（add-rules-page 任務 4.1〜4.5）。

這支測試守三件事：

1. **三語結構對得起來。**章節標題會翻譯，`id` 不會——`id` 就是三份文件之間的對位依據。
   少一章、多一章、順序不同，讀者在三種語言下看到的就是三份不同的文件。

2. **數字沒有被寫進譯文。**規則文裡的 `{maxRounds}` 這類佔位符由 `/api/meta` 的
   `rule_numbers` 填，而那組值一律轉述引擎常數。十個回合變成十二個的那天，
   沒有人會記得去改三篇文章——所以這裡兩頭對帳：用到的佔位符都有值，報出來的值都有人用。

3. **自訂數值有講清楚。**會心與迴避是本專案編的；規則說明是最該講這件事的地方。

畫面層的檢查（開關不動對局、圖例與介面同源）要真的渲染，掛 `slow`。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RULES_DIR = ROOT / "frontend/i18n/rules"
LANGS = ("zh-TW", "ja", "en")

DOCS = {lang: json.loads((RULES_DIR / f"{lang}.json").read_text("utf-8")) for lang in LANGS}

# spec〈規則說明涵蓋玩一場所需的規則〉所列的面向，各對應一個章節。
REQUIRED_SECTIONS = ("goal", "page", "deck", "icons", "turn", "order",
                     "damage", "heart", "set", "combo", "golden", "locked", "house")


def _texts(doc) -> list[str]:
    """一份文件裡所有玩家讀得到的字。"""
    out = [doc["title"], doc["toc"], doc["close"]]
    for sec in doc["sections"]:
        out.append(sec["title"])
        for block in sec["blocks"]:
            if "p" in block:
                out.append(block["p"])
            elif "ol" in block:
                out.extend(block["ol"])
    return out


# ---------------------------------------------------------------- 內容

def test_the_three_languages_have_the_same_sections_in_the_same_order():
    """三份說明 SHALL 有相同的章節與順序（`rules-reference`）。"""
    ids = {lang: [s["id"] for s in DOCS[lang]["sections"]] for lang in LANGS}
    assert ids["zh-TW"] == ids["ja"] == ids["en"], f"章節對不起來：{ids}"


@pytest.mark.parametrize("lang", LANGS)
def test_every_required_aspect_has_a_section(lang: str):
    """說明 SHALL 涵蓋玩一場所需的各面向（`rules-reference`）。"""
    got = [s["id"] for s in DOCS[lang]["sections"]]
    assert list(REQUIRED_SECTIONS) == got, f"{lang} 的章節與規定的面向不符"


@pytest.mark.parametrize("lang", LANGS)
def test_every_section_says_something(lang: str):
    """空章節等於目錄上有一條、點進去什麼都沒有。"""
    for sec in DOCS[lang]["sections"]:
        assert sec["title"].strip(), f"{lang} 的 {sec['id']} 沒有標題"
        assert sec["blocks"], f"{lang} 的 {sec['id']} 沒有內容"


@pytest.mark.parametrize("lang", LANGS)
def test_only_the_three_known_block_kinds_are_used(lang: str):
    """區塊種類刻意少：每多一種就多一種三語之間可能對不齊的東西。"""
    for sec in DOCS[lang]["sections"]:
        for block in sec["blocks"]:
            assert set(block) <= {"p", "ol", "icons"}, f"{lang}/{sec['id']}：{set(block)}"


# ---------------------------------------------------------------- 數字

def _rule_numbers() -> dict:
    from fastapi.testclient import TestClient

    from golden.api.app import app
    return TestClient(app).get("/api/meta").json()["rule_numbers"]


def test_every_placeholder_in_the_rules_has_a_value():
    """說明文中的每一個佔位符 SHALL 都有對應的值（`rules-reference`）。"""
    have = set(_rule_numbers())
    for lang in LANGS:
        used = {m for text in _texts(DOCS[lang]) for m in re.findall(r"\{(\w+)\}", text)}
        assert used <= have, f"{lang} 用了沒有值的佔位符：{sorted(used - have)}"


def test_no_rule_number_is_reported_without_being_used():
    """兩頭對帳的另一頭：報出來卻沒人用的數字是死碼，而死碼會被當成還在用。"""
    used = {m for lang in LANGS for text in _texts(DOCS[lang])
            for m in re.findall(r"\{(\w+)\}", text)}
    unused = set(_rule_numbers()) - used
    assert not unused, f"`rule_numbers` 裡沒有被任何說明文引用的項目：{sorted(unused)}"


@pytest.mark.parametrize("lang", LANGS)
def test_the_engine_numbers_are_not_typed_into_the_prose(lang: str):
    """引擎說了算的數字 SHALL NOT 在說明文裡各自寫一次（`rules-reference`）。

    **這條有明確的界線**：只查值 >= 5 的數字。小數值在散文裡分不開——日文的
    「メモリー 2 枚を左右に並べた」講的是「一頁兩張卡」，跟連號加成的 +2 是同一個字元，
    而這種撞號在三種語言裡都躲不掉。硬要查只會製造假警報，然後有人把整條測試關掉。

    留下來的是真正會變、也真的會被人直接打進去的那兩個：對戰回合數（10）與牌組頁數（12）。
    其餘靠〈每個佔位符都有值〉與〈沒有沒人用的數字〉兩頭對帳。
    """
    nums = _rule_numbers()
    watched = {k: v for k, v in nums.items() if v >= 5}
    for text in _texts(DOCS[lang]):
        bare = re.sub(r"\{\w+\}", "", text)                 # 佔位符本身不算
        for key, value in watched.items():
            assert not re.search(rf"(?<!\d){value}(?!\d)", bare), (
                f"{lang} 把 {key} 的值 {value} 直接寫進了說明文：{text[:60]}")


@pytest.mark.parametrize("lang", LANGS)
def test_the_invented_numbers_are_declared_as_invented(lang: str):
    """自訂數值 SHALL 明白標示為本專案自訂（`rules-reference`）。"""
    house = next(s for s in DOCS[lang]["sections"] if s["id"] == "house")
    text = " ".join(b.get("p", "") for b in house["blocks"])
    catalogue = json.loads((ROOT / f"frontend/i18n/{lang}.json").read_text("utf-8"))
    # 與開始畫面那句同一個說法：同一件事在兩處用兩種講法，讀的人會以為是兩件事
    mark = {"zh-TW": "本專案自訂", "ja": "独自数値", "en": "this project's own"}[lang]
    assert mark in text, f"{lang} 的自訂數值章節沒有聲明那是自訂的"
    assert mark in catalogue["start"]["houseRules"], f"{lang} 的開始畫面用了另一種說法"


# ---------------------------------------------------------------- 畫面

_spec = importlib.util.spec_from_file_location("golden_shot", ROOT / "tools/shot.py")
shot = importlib.util.module_from_spec(_spec)
try:
    _spec.loader.exec_module(shot)
except Exception as exc:                                  # pragma: no cover - 環境問題
    shot, _why = None, f"（{exc}）"
else:
    _why = ""

browser = pytest.mark.skipif(
    shot is None or not shot.CHROME.exists(),
    reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}")


async def _open_rules(c) -> None:
    await c.js('document.getElementById("rules-top").click(); 0')
    end = asyncio.get_event_loop().time() + 20
    while asyncio.get_event_loop().time() < end:
        if await c.js('document.querySelectorAll("#rules-toc button").length > 0'):
            return
        await asyncio.sleep(0.08)
    raise AssertionError("等不到規則頁的目錄")


@pytest.mark.slow
@browser
def test_opening_the_rules_mid_battle_does_not_touch_the_game():
    """開關規則說明 SHALL NOT 改變對局狀態（`rules-reference`）。

    這是這一頁最該守的一條：它蓋在對戰畫面上，而對局狀態只存在伺服器記憶體中。
    """
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await c.js("document.getElementById('start-btn').click(); 0")
            end = asyncio.get_event_loop().time() + 25
            while asyncio.get_event_loop().time() < end:
                if await c.js("!!document.querySelector('#hand .cand')"):
                    break
                await asyncio.sleep(0.08)
            else:
                raise AssertionError("等不到第一回合的候選牌")
            observe = ("JSON.stringify({round: state.board.round, hps: state.board.hps,"
                       " cands: [...document.querySelectorAll('#hand .cand')]"
                       ".map(e => e.dataset.slot),"
                       " field: document.querySelector('#battle .field').innerText})")
            before = json.loads(await c.js(observe))
            await _open_rules(c)
            await c.js('document.getElementById("rules-close").click(); 0')
            await asyncio.sleep(0.3)
            return before, json.loads(await c.js(observe))
    try:
        before, after = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert before == after, "開關規則頁之後對局變了"


@pytest.mark.slow
@browser
def test_the_icon_legend_comes_from_the_interface_icons():
    """圖例 SHALL 列出介面會用到的每一個圖示，並以當前語言說明（`rules-reference`）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _open_rules(c)
            return json.loads(await c.js(
                "JSON.stringify({keys: StatIcons.KEYS,"
                " labels: [...document.querySelectorAll('.rules-icon')]"
                ".map(e => e.textContent.trim()),"
                " names: StatIcons.KEYS.map(k => I18n.t('icon.name.' + k)),"
                " svgs: document.querySelectorAll('.rules-icon svg').length})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["svgs"] == len(got["keys"]), "圖例的圖示數與介面的圖示數不同"
    assert got["labels"] == got["names"], "圖例的名稱不是當前語言的名稱"


@pytest.mark.slow
@browser
def test_switching_language_swaps_the_rules_without_reopening():
    """規則頁開著切語言 SHALL 即時換文（`rules-reference`）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _open_rules(c)
            out = {}
            for lang in LANGS:
                await c.js(f"switchLang({json.dumps(lang)}); 0")
                await asyncio.sleep(0.6)
                out[lang] = json.loads(await c.js(
                    "JSON.stringify({open: !document.getElementById('rules')"
                    ".classList.contains('hidden'),"
                    " title: document.getElementById('rules-title').textContent,"
                    " toc: [...document.querySelectorAll('#rules-toc button')]"
                    ".map(b => b.dataset.section),"
                    " unfilled: (document.getElementById('rules-body').innerText"
                    ".match(/\\{\\w+\\}/g) || [])})"))
            return out
    try:
        seen = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    for lang, got in seen.items():
        assert got["open"], f"切到 {lang} 之後規則頁關掉了"
        assert got["title"] == DOCS[lang]["title"], f"{lang} 的標題沒換"
        assert got["toc"] == list(REQUIRED_SECTIONS), f"{lang} 的目錄不完整"
        assert not got["unfilled"], f"{lang} 的畫面上有未填的佔位符：{got['unfilled']}"
    assert len({g["title"] for g in seen.values()}) == len(LANGS), "三語標題不是三種"
