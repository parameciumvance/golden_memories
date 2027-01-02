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
REQUIRED_SECTIONS = ("goal", "page", "deck", "icons", "attribute", "turn", "order",
                     "damage", "heart", "set", "combo", "golden", "locked", "house")

# 圖的種類。前兩種由 cardEl() 當場畫真卡，第三種是截圖（tools/make_rules_figures.py）。
FIGURE_KINDS = ("spread", "cardface", "screen")
APP_JS = (ROOT / "frontend/app.js").read_text("utf-8")


def _texts(doc) -> list[str]:
    """一份文件裡所有玩家讀得到的字。圖的說明也算——它跟內文一樣會被讀，
    也一樣不該把引擎的數字打死在裡面。"""
    out = [doc["title"], doc["toc"], doc["close"]]
    for sec in doc["sections"]:
        out.append(sec["title"])
        for block in sec["blocks"]:
            if "p" in block:
                out.append(block["p"])
            elif "ol" in block:
                out.extend(block["ol"])
            elif "callout" in block:
                out.extend(block["callout"])
            elif "figure" in block:
                fig = block["figure"]
                if fig.get("caption"):
                    out.append(fig["caption"])
                out.extend(fig.get("parts", []))
    return out


def _figures(doc) -> list[dict]:
    return [b["figure"] for sec in doc["sections"] for b in sec["blocks"] if "figure" in b]


def _js_array(name: str) -> str:
    """app.js 裡 `const <name> = [...]` 的中身，去掉註解與換行。"""
    body = re.search(rf"const {name} = \[(.*?)\];", APP_JS, re.S)
    assert body, f"app.js 裡找不到 {name}"
    return re.sub(r"\s+", "", re.sub(r"//[^\n]*", "", body.group(1)))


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
def test_only_the_known_block_kinds_are_used(lang: str):
    """區塊種類刻意少：每多一種就多一種三語之間可能對不齊的東西。"""
    for sec in DOCS[lang]["sections"]:
        for block in sec["blocks"]:
            assert set(block) <= {"p", "ol", "icons", "figure", "callout"}, (
                f"{lang}/{sec['id']}：{set(block)}")
            if "figure" in block:
                assert block["figure"].get("kind") in FIGURE_KINDS, block["figure"]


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
    """自訂數值 SHALL 明白標示為本專案自訂，且 SHALL 標示得與其餘說明不同（`rules-reference`）。

    這句話只說一次，就說在玩家會去查那些數字的地方。原本開始畫面也印一份，但那裡是
    「選牌組、開始對戰」的地方：一句免責擠在操作中間，既擋路又沒人讀，而且同一件事
    兩處各寫一份，遲早會變成兩種說法。
    """
    house = next(s for s in DOCS[lang]["sections"] if s["id"] == "house")
    callouts = [b["callout"] for b in house["blocks"] if "callout" in b]
    assert len(callouts) == 1, f"{lang} 的自訂數值章節該有且只有一塊框起來的聲明"
    text = " ".join(callouts[0])
    mark = {"zh-TW": "本專案自訂", "ja": "独自数値", "en": "this project's own"}[lang]
    assert mark in text, f"{lang} 的聲明沒說那是自訂的"
    # 徵集：這些數字是編的，所以真的數值永遠歡迎有人補上
    want = {"zh-TW": "歡迎提供", "ja": "お知らせください", "en": "welcome"}[lang]
    assert want in text, f"{lang} 的聲明沒說歡迎提供資訊"


@pytest.mark.parametrize("lang", LANGS)
def test_the_home_screen_no_longer_repeats_the_declaration(lang: str):
    """自訂數值的聲明 SHALL NOT 同時留在開始畫面（`rules-reference`）。"""
    catalogue = json.loads((ROOT / f"frontend/i18n/{lang}.json").read_text("utf-8"))
    assert "houseRules" not in catalogue["start"], (
        f"{lang} 的開始畫面還留著一份——同一件事兩處各寫一份，遲早變成兩種說法")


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


async def _await_figure_shots(c) -> None:
    """先把圖捲進可視範圍，再等它真的載進來。

    目錄出現不代表圖載完：`.fig-shot img` 指向 97KB 的 webp，`naturalWidth` 在 HTTP
    回應到達之前都是 0。不等就是在賭圖片比 JS 查詢快——實測同一份程式連跑三次，有兩次
    立刻量到 0、等 1.5 秒後三次都是 1080。這種賭局平時會贏，頁面上多幾個節點就開始輸，
    而輸的時候看起來像「圖壞了」。

    **為什麼要先捲**：那張圖是 `loading="lazy"` 的，而它在視窗下方 2541px（視窗高 1000px），
    遠超過 Chrome 的 lazy 門檻——不捲就永遠不載，等二十秒也一樣。開發機上看不出來，因為
    `chrome-headless-shell` 不照 lazy 規則辦事；CI 的完整 Chrome 照辦，於是這條在 CI
    第一次跑就紅了（ci-first-run-findings）。同一組啟動參數不保證同一種行為。

    捲過去而不是把 `loading` 改成 eager：玩家本來就是捲下去才看到這張圖的，照玩家的路走
    才量得到真正發生的事；改掉被測對象的設定則會讓「lazy 設定是對的」再也測不到。
    """
    await c.js("document.querySelector('.fig-shot img')?.scrollIntoView(); 0")
    end = asyncio.get_event_loop().time() + 20
    while asyncio.get_event_loop().time() < end:
        if await c.js("[...document.querySelectorAll('.fig-shot img')]"
                      ".every(i => i.naturalWidth > 0)"):
            return
        await asyncio.sleep(0.08)
    raise AssertionError("等不到圖裡的對戰截圖載進來")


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


# ---------------------------------------------------------------- 圖

def test_the_three_languages_carry_the_same_figures_in_the_same_places():
    """三份說明 SHALL 有相同的圖、在相同的章節（`rules-reference`）。

    章節對齊了而圖沒對齊，三種語言看到的還是三份不同的文件——只是差別移到了圖上。
    """
    where = {lang: [(sec["id"], b["figure"]["kind"])
                    for sec in DOCS[lang]["sections"] for b in sec["blocks"] if "figure" in b]
             for lang in LANGS}
    assert where["zh-TW"] == where["ja"] == where["en"], f"圖對不起來：{where}"
    assert {k for _, k in where["zh-TW"]} == set(FIGURE_KINDS), "有一種圖沒被用到"


@pytest.mark.parametrize("lang", LANGS)
def test_every_mark_on_a_figure_has_something_to_say(lang: str):
    """圖上的標號 SHALL 與說明一一對應（`rules-reference`）。

    標號本身只是數字，意思全在旁邊的編號清單裡。多一個標號就是圖上多一個指著某處、
    卻沒人說那是什麼的圈。座標在 app.js（版面），說明在這裡（文案），兩邊必須等長。
    """
    counts = {"cardface": len(_js_array("RULE_CARD_PARTS").split(",")),
              "screen": len(re.findall(r"\[[\d.]+,\s*[\d.]+\]",
                                       _js_array("RULE_SCREEN_MARKS")))}
    for fig in _figures(DOCS[lang]):
        parts = fig.get("parts", [])
        if fig["kind"] in counts:
            assert len(parts) == counts[fig["kind"]], (
                f"{lang} 的 {fig['kind']} 圖有 {len(parts)} 條說明，"
                f"但 app.js 上有 {counts[fig['kind']]} 個標號")
        else:
            assert not parts, f"{lang} 的 {fig['kind']} 圖沒有標號，不該有編號清單"


def test_the_cards_a_figure_points_at_are_really_in_the_card_pool():
    """圖裡示範的卡 SHALL 存在於卡池（`rules-reference`）。

    卡不是畫的，是 cardEl() 拿卡號去 CARDS 查出來畫的；查不到就畫出一張空卡，
    而空卡在說明頁上看起來只是「圖壞了」，不會有人想到是卡號打錯。
    """
    pool = {c["number"] for c in json.loads((ROOT / "data/cards.json").read_text("utf-8"))}
    quoted = set(re.findall(r'"(\d\d-\d\d\d[LR])"', APP_JS))
    assert quoted, "app.js 裡找不到示範卡的卡號"
    assert quoted <= pool, f"示範卡不在卡池裡：{sorted(quoted - pool)}"


@pytest.mark.parametrize("lang", LANGS)
def test_the_battle_screenshot_exists_for_every_language(lang: str):
    """每種語言 SHALL 有一張自己的對戰畫面（`rules-reference`）。

    畫面裡的字是畫面的一部分：卡名、按鈕、紀錄欄的句子都在圖裡，疊上去的標號翻譯不到它們。
    日文玩家看一張中文截圖，等於沒教。重拍見 tools/make_rules_figures.py。
    """
    shot_file = ROOT / "frontend/img" / f"battle-{lang}.webp"
    assert shot_file.is_file(), f"少了 {shot_file.name}（跑 tools/make_rules_figures.py）"
    assert shot_file.stat().st_size > 10_000, f"{shot_file.name} 小得不像一張畫面"


def test_the_screenshots_are_served():
    """截圖 SHALL 取得到——路徑是 app.js 組出來的，打錯了只會是一個破圖。"""
    from fastapi.testclient import TestClient

    from golden.api.app import app

    client = TestClient(app)
    for lang in LANGS:
        r = client.get(f"/img/battle-{lang}.webp")
        assert r.status_code == 200, f"/img/battle-{lang}.webp -> {r.status_code}"
        assert r.headers["content-type"] == "image/webp"


@pytest.mark.slow
@browser
def test_the_figures_render_with_every_mark_in_place():
    """圖 SHALL 真的畫出來：卡是真卡、截圖載得到、標號數與說明數相同（`rules-reference`）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _open_rules(c)
            await _await_figure_shots(c)
            return json.loads(await c.js(
                "JSON.stringify({"
                " figs: document.querySelectorAll('.rules-fig').length,"
                " cards: document.querySelectorAll('.rules-fig .card').length,"
                " named: [...document.querySelectorAll('.rules-fig .card .banner')]"
                ".map(e => e.textContent.trim()).filter(Boolean).length,"
                " marks: document.querySelectorAll('.fig-mark').length,"
                " parts: document.querySelectorAll('.fig-parts li').length,"
                " shotW: [...document.querySelectorAll('.fig-shot img')]"
                ".map(i => i.naturalWidth)})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["figs"] == len(_figures(DOCS["zh-TW"])), "有圖沒畫出來"
    assert got["cards"] == 3, "對頁兩張、卡面一張，共三張真卡"
    assert got["named"] == 3, "卡畫出來了但沒有卡名——多半是卡號查不到，畫成了空卡"
    assert got["marks"] == got["parts"], "標號數與說明數對不起來"
    assert got["shotW"] and all(w > 0 for w in got["shotW"]), "對戰畫面沒載進來"


@pytest.mark.slow
@browser
def test_the_marks_on_the_card_number_row_clear_the_text_in_every_language():
    """卡面圖上卡號列的三個標號 SHALL NOT 壓到那一列的字（`rules-reference`）。

    卡號、屬性、稀有度各有一個標號，三個都擺在自己那一格的左邊，用的是
    space-between 在格與格之間留下的空檔。那個空檔有多寬，取決於這一列的字有多長
    ——英文的屬性名最長，而字級在卡夠寬時就被 clamp 封頂了，所以空檔只跟卡寬有關。
    圖解的卡一旦改小，標號就會爬到前一格的字上；這條測試量的就是那件事。
    """
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _open_rules(c)
            out = {}
            for lang in LANGS:
                await c.js(f"switchLang({json.dumps(lang)}); 0")
                await asyncio.sleep(0.6)
                out[lang] = json.loads(await c.js(
                    "JSON.stringify((() => {"
                    " const row = document.querySelector('.fig-cardface .card .meta');"
                    " const cells = [...row.children].map(sp => {"
                    "   const m = sp.querySelector('.fig-mark');"
                    "   return {name: sp.className,"
                    "           text: [sp.getBoundingClientRect().left,"
                    "                  sp.getBoundingClientRect().right],"
                    "           mark: m ? [m.getBoundingClientRect().left,"
                    "                      m.getBoundingClientRect().right] : null};"
                    " });"
                    " return {cells, clipped: row.scrollWidth > row.clientWidth};"
                    "})())"))
            return out
    try:
        seen = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    for lang, got in seen.items():
        cells = got["cells"]
        assert [c["name"] for c in cells] == ["num", "attr", "rar"], \
            f"{lang} 的卡號列不是卡號／屬性／稀有度三格——示範卡要有屬性才標得出來"
        assert all(c["mark"] for c in cells), f"{lang} 有一格沒有標號"
        assert not got["clipped"], f"{lang} 的卡號列溢出了"
        spans = [(c["name"], *c["text"]) for c in cells]
        for name, left, right in [(c["name"], *c["mark"]) for c in cells]:
            for other, oleft, oright in spans:
                assert right <= oleft or left >= oright, \
                    f"{lang}：{name} 的標號壓在 {other} 的字上"
