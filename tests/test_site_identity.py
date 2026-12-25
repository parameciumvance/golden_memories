"""站點身分的驗收（adopt-revive-identity 任務 5.1〜5.4）。

這支測試守三件事：

1. **名稱不會再度分岔。**改名前，標題在三語下是三種說法（繁中「金色的回憶 對戰」、
   英文「Golden Memories Battle」）。現在名稱寫在版面上、不經文本目錄，而這正是
   `localization` 那條「介面文字不寫死在程式裡」唯一的例外——例外要守得住，就得有
   東西盯著它：名稱三語相同，而且它必須另外帶一段取自文本目錄、會隨語言改變的替代文字。

2. **字型與圖示不外連、授權有附。**自架的意義就在玩家開頁面時不向第三方請求；
   Oswald 是 SIL OFL 1.1，散佈要附授權全文。這兩件事壞掉的時候畫面看起來完全正常。

3. **「AI」不再出現在玩家看得到的地方。**後端模組本來就叫 `golden.npc`，介面是最後
   一個還在說「AI」的地方。

檔案層的檢查不需要瀏覽器，跑得很快；畫面層的檢查要真的渲染，掛 `slow` 並在跑不動
瀏覽器的機器上略過。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
LANGS = ("zh-TW", "ja", "en")
NAME = "Gash Golden Memories Revive"

# 權利段必須點名原作，而且是用該語言自己的寫法——翻譯一個作品名的方式不只一種，
# 這裡釘的是「有指名」，不是「字串長這樣」。
ORIGINAL_TITLE = {
    "zh-TW": "金色のガッシュベル!!",
    "ja": "金色のガッシュベル!!",
    "en": "Konjiki no Gash Bell!!",
}

CATALOGUE = {lang: json.loads((FRONTEND / "i18n" / f"{lang}.json").read_text("utf-8"))
             for lang in LANGS}
INDEX = (FRONTEND / "index.html").read_text("utf-8")
CSS = (FRONTEND / "style.css").read_text("utf-8")


def _strings(obj, path=""):
    """把文本目錄攤平成 (鍵路徑, 字串) 的序列。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, str):
        yield path, obj


# ---------------------------------------------------------------- 檔案層

@pytest.mark.parametrize("lang", LANGS)
def test_the_name_is_not_in_the_text_catalogue(lang: str):
    """名稱 SHALL NOT 由文本目錄產生（`site-identity`）。

    反過來說也成立：目錄裡若出現完整的名稱，就表示有人又把它翻譯了一次。
    `app.title` 與 `start.title` 是替代文字，裡頭含名稱是對的，所以放行。
    """
    alt = {"app.title", "start.title"}
    offenders = [k for k, v in _strings(CATALOGUE[lang]) if NAME in v and k not in alt]
    assert not offenders, f"{lang} 的這些鍵把名稱寫進了文本目錄：{offenders}"


@pytest.mark.parametrize("lang", LANGS)
def test_the_text_alternative_exists_and_is_localised(lang: str):
    """字標 SHALL 帶一段取自文本目錄的替代文字（`site-identity`、`localization`）。"""
    for key in ("app", "start"):
        alt = CATALOGUE[lang][key]["title"]
        assert NAME in alt, f"{lang} 的 {key}.title 沒有指名是什麼：{alt!r}"
        # 名稱以外還得有該語言的字，否則三語會是同一串，等於沒有替代文字
        assert alt.replace(NAME, "").strip(), f"{lang} 的 {key}.title 只有名稱本身"


def test_the_text_alternative_differs_between_languages():
    """替代文字 SHALL 隨語言改變——名稱不變的是名稱，不是整句話。"""
    alts = {lang: CATALOGUE[lang]["app"]["title"] for lang in LANGS}
    assert len(set(alts.values())) == len(LANGS), f"三語的替代文字不是三種：{alts}"


@pytest.mark.parametrize("lang", LANGS)
def test_the_retired_remake_key_is_gone(lang: str):
    """`app.remake` SHALL 移除——「復刻」兩個字移進版權聲明了。"""
    assert "remake" not in CATALOGUE[lang]["app"], f"{lang} 還留著 app.remake"


def test_the_head_declares_a_favicon_that_exists():
    """徽章 SHALL 同時作為瀏覽器圖示（`site-identity`）。"""
    m = re.search(r'<link[^>]*rel="icon"[^>]*href="([^"]+)"', INDEX)
    assert m, "<head> 沒有宣告 favicon"
    assert (FRONTEND / m.group(1).lstrip("/")).is_file(), f"{m.group(1)} 不存在"


def test_no_font_is_fetched_from_another_origin():
    """頁面 SHALL NOT 為取得字型而向本站以外的網域請求（`site-identity`）。"""
    srcs = re.findall(r"url\(([^)]+)\)", CSS)
    outside = [s for s in srcs if re.match(r'^["\']?(https?:)?//', s)]
    assert not outside, f"這些字型來源指向外部：{outside}"
    assert "@font-face" in CSS and "oswald-title.woff2" in CSS


def test_the_font_ships_with_its_licence():
    """SIL OFL 1.1 要求散佈時附授權全文（`site-identity`）。"""
    woff = FRONTEND / "fonts/oswald-title.woff2"
    ofl = FRONTEND / "fonts/OFL-Oswald.txt"
    assert woff.is_file() and woff.stat().st_size > 0
    assert woff.read_bytes()[:4] == b"wOF2", "不是 woff2"
    assert ofl.is_file(), "缺 OFL-Oswald.txt"
    assert "SIL Open Font License" in ofl.read_text("utf-8")


@pytest.mark.parametrize("lang", LANGS)
def test_the_disclaimer_names_the_original_work(lang: str):
    """聲明 SHALL 載明非官方身分與權利歸屬，其中 SHALL 包含原作標題（`site-identity`）。"""
    start = CATALOGUE[lang]["start"]
    fan, rights = start["disclaimerFan"], start["disclaimerRights"]
    assert "BANDAI" in fan, f"{lang} 的非官方聲明沒有點名 BANDAI"
    assert "BANDAI" in rights, f"{lang} 的權利段沒有點名 BANDAI"
    assert ORIGINAL_TITLE[lang] in rights, f"{lang} 的權利段沒有指名原作"


@pytest.mark.parametrize("lang", LANGS)
def test_the_opponent_is_never_called_ai(lang: str):
    """玩家看得到的文字 SHALL NOT 出現「AI」（`battle-ui`）。"""
    hits = [(k, v) for k, v in _strings(CATALOGUE[lang]) if re.search(r"\bAI\b", v)]
    assert not hits, f"{lang} 還有玩家可見的「AI」：{hits}"
    assert CATALOGUE[lang]["battle"]["sideNpc"] == "NPC"


# ---------------------------------------------------------------- 畫面層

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

# 字標印出來的字：三行之間沒有空白節點，所以逐段取再自己接起來。
READ = """
(() => {
  const wm = (el) => el ? [...el.querySelectorAll(".wm-gash, .wm-sub")]
    .map((s) => s.textContent.trim()).join(" ") : null;
  const d = document.querySelector(".disclaimer");
  return JSON.stringify({
    title: document.title,
    brand: wm(document.querySelector("#brand .wordmark")),
    start: wm(document.querySelector("#start .wordmark")),
    brandAria: document.getElementById("brand").getAttribute("aria-label"),
    startAria: document.querySelector("#start h1").getAttribute("aria-label"),
    disclaimer: d ? d.innerText : null,
    topbar: document.getElementById("topbar").offsetHeight,
  });
})()
"""


def _read_each_language() -> dict[str, dict]:
    async def run():
        async with shot.open_app(lang=LANGS[0], seed=7) as c:
            out = {}
            for lang in LANGS:
                await c.js(f"switchLang({json.dumps(lang)}); 0")
                await asyncio.sleep(0.4)
                out[lang] = json.loads(await c.js(READ))
            return out
    try:
        return asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


@pytest.mark.slow
@browser
def test_the_rendered_name_is_the_same_in_every_language():
    """切換語言 SHALL NOT 改變畫面上與分頁上的名稱（`site-identity`）。"""
    seen = _read_each_language()
    for lang, got in seen.items():
        assert got["title"] == NAME, f"{lang} 的分頁標題是 {got['title']!r}"
        # 字標把名稱排成全大寫，那是排版不是名稱——所以比對忽略大小寫
        assert got["brand"].lower() == NAME.lower(), f"{lang} 的頂列字標是 {got['brand']!r}"
        assert got["start"].lower() == NAME.lower(), f"{lang} 的開始畫面字標是 {got['start']!r}"


@pytest.mark.slow
@browser
def test_the_wordmark_carries_a_localised_alternative():
    """字標 SHALL 帶替代文字，且該替代 SHALL 隨語言改變（`site-identity`）。"""
    seen = _read_each_language()
    for lang, got in seen.items():
        for who in ("brandAria", "startAria"):
            assert got[who] == CATALOGUE[lang][
                {"brandAria": "app", "startAria": "start"}[who]]["title"], (lang, who)
    assert len({got["brandAria"] for got in seen.values()}) == len(LANGS)


@pytest.mark.slow
@browser
def test_the_disclaimer_is_visible_in_every_language():
    """三種語言的開始畫面 SHALL 都看得到兩段聲明（`site-identity`）。"""
    seen = _read_each_language()
    for lang, got in seen.items():
        text = (got["disclaimer"] or "").replace("\n", " ")
        assert text, f"{lang} 的開始畫面沒有聲明"
        assert CATALOGUE[lang]["start"]["disclaimerFan"] in text, lang
        assert ORIGINAL_TITLE[lang] in text, f"{lang} 的聲明沒有指名原作"


@pytest.mark.slow
@browser
def test_the_wordmark_does_not_grow_the_topbar():
    """小尺寸字標 SHALL NOT 把固定高度的頂列撐高（`site-identity`）。

    36px 不是美感問題：對頁與候選卡寬的兩個常數（312／307）裡都包著這個高度，
    頂列長高，寬螢幕就會重新開始滾動——這一季已經踩過一次了。
    """
    seen = _read_each_language()
    heights = {lang: got["topbar"] for lang, got in seen.items()}
    assert set(heights.values()) == {36}, f"頂列高度跑掉了：{heights}"


@pytest.mark.slow
@browser
def test_the_battle_screen_calls_the_opponent_npc():
    """對戰畫面 SHALL 顯示「NPC」而非「AI」（`battle-ui`）。"""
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
            return await c.js("document.getElementById('battle').innerText")
    try:
        text = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert "NPC" in text, "對戰畫面沒有出現 NPC"
    assert not re.search(r"\bAI\b", text), "對戰畫面還在說 AI"
