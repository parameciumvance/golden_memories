"""開始畫面的驗收：標語與牌組角色頭像。

這支測試守兩件事：

1. **標語是標語，不是說明。**它原本在複述規則（「最多 10 回合」），而規則說明已經
   完整講過一次了。開始畫面只有一句話的位置，拿來重講一遍規則是浪費那個位置。
   這裡不釘那句話長什麼樣——文案是會改的——只釘它不再回頭去背規則數字。

2. **選牌組看得到角色。**角色決定基本 HP 與兩個能力，牌組名括號裡那個角色名在說
   同一件事，但名字要讀。頭像用的是對戰中那兩個頭像的同一份資料與同一個裁切。

畫面層的檢查要真的渲染，掛 `slow`。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
LANGS = ("zh-TW", "ja", "en")

CATALOGUE = {lang: json.loads((FRONTEND / "i18n" / f"{lang}.json").read_text("utf-8"))
             for lang in LANGS}
INDEX = (FRONTEND / "index.html").read_text("utf-8")


# ---------------------------------------------------------------- 標語

@pytest.mark.parametrize("lang", LANGS)
def test_the_tagline_does_not_recite_the_rules(lang: str):
    """標語 SHALL NOT 複述規則數字。

    規則說明會把每一個數字講清楚，而且是從 `/api/meta` 取的。開始畫面再講一次，
    等於同一個數字多一個會過期的地方，而它換到的只是一句比較長的話。
    """
    lead = CATALOGUE[lang]["start"]["lead"]
    assert lead.strip(), f"{lang} 沒有標語"
    assert "{" not in lead, f"{lang} 的標語還在填規則數字：{lead}"
    assert not any(ch.isdigit() for ch in lead), f"{lang} 的標語裡有數字：{lead}"


# ---------------------------------------------------------------- 頭像

def test_the_start_screen_has_a_place_for_each_decks_faces():
    """兩個牌組下拉 SHALL 各有一處放角色頭像。"""
    for box in ("your-faces", "ai-faces"):
        assert f'id="{box}"' in INDEX, f"index.html 少了 {box}"


def test_the_faces_reuse_the_battle_screens_cropping():
    """頭像 SHALL 與對戰中的頭像同源，SHALL NOT 另外維護一份裁切。

    頭像沒有獨立素材，是專用卡卡面角落星框裡的那張臉。另外寫一份裁切，
    代表卡圖重新對齊的那天會有一邊沒跟上，而沒跟上的那邊只是「臉歪了一點」。
    """
    app_js = (FRONTEND / "app.js").read_text("utf-8")

    def body_of(name: str) -> str:
        out = app_js[app_js.index(f"function {name}"):]
        return out[:out.index("\n}\n")]

    # 裁切住在 renderFaces：開始畫面與連線大廳的牌組下拉共用它（三處頭像、一份裁切）。
    assert "avatarStyle(" in body_of("renderFaces"), "開始畫面的頭像沒有走 avatarStyle()"
    # 而 syncDeckFaces SHALL NOT 自己再留一份——那正是這條測試要防的第二份裁切。
    assert "avatarStyle(" not in body_of("syncDeckFaces"), "syncDeckFaces 又自己裁了一次"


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


@pytest.mark.slow
@browser
def test_each_deck_shows_its_characters_faces_and_they_follow_the_choice():
    """每個牌組 SHALL 顯示其角色與搭檔的頭像，換牌組 SHALL 跟著換（`battle-ui`）。"""
    async def run():
        async with shot.open_app(1100, 620, lang="zh-TW", seed=7) as c:
            read = ("(() => JSON.stringify({"
                    " you: [...document.querySelectorAll('#your-faces .avatar')]"
                    ".map(a => a.title),"
                    " opp: [...document.querySelectorAll('#ai-faces .avatar')]"
                    ".map(a => a.title),"
                    " deck: document.getElementById('your-deck').value }))()")
            before = json.loads(await c.js(read))
            await c.js("(() => { const s = document.getElementById('your-deck');"
                       " s.selectedIndex = s.selectedIndex + 1; s.onchange(); })(); 0")
            await asyncio.sleep(0.2)
            return before, json.loads(await c.js(read))
    try:
        before, after = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert len(before["you"]) == 2, f"自己的牌組沒有兩個頭像：{before['you']}"
    assert len(before["opp"]) == 2, f"對手的牌組沒有兩個頭像：{before['opp']}"
    assert all(before["you"]), "頭像沒有可讀的名稱"
    assert after["deck"] != before["deck"], "牌組沒換成，這一輪沒測到東西"
    assert after["you"] != before["you"], "換了牌組，頭像還是上一位角色的"
    assert after["opp"] == before["opp"], "只換了自己的牌組，對手的頭像卻跟著動"


@pytest.mark.slow
@browser
def test_the_two_deck_pickers_are_the_same_width():
    """兩個牌組下拉 SHALL 一樣寬，且三種語言下都一樣（`battle-ui`〈畫面佈局穩定〉）。

    原本寬度是由最長的那個選項撐出來的，於是左右不等長：自己那邊的選項帶著
    「（角色・HPnnn）」的尾巴，撐到上限；對手那邊最長的只是「隨機組一副」，短了 70px。
    同一個理由也讓折不折行隨語言變——繁中撐得比日文英文窄。

    比的是「兩邊相等、且各語言相等」，不是一個寫死的像素值：哪天這個寬度要調，
    調完這條仍該說得出「兩邊一樣長」。
    """
    # 先照預設量一次，再塞一個很長的選項進「你的牌組」量第二次。
    # 第二次是必要的：預設牌組的名字三語都不長，兩邊碰巧一樣寬——而使用者看到不等長，
    # 是因為他有一副自訂牌組叫「布拉葛的記憶（布拉葛・HP246）」，那一串把自己這邊
    # 撐到上限、對手那邊停在最長的「隨機組一副」。沒有這一步，這條驗不到他報的那件事。
    MEASURE = ("(() => { const w = (id) =>"
               " +document.getElementById(id).getBoundingClientRect().width.toFixed(1);"
               " return JSON.stringify({you: w('your-deck'), ai: w('ai-deck'),"
               " cols: [...document.querySelectorAll('#start .deckpick label')]"
               ".map(e => +e.getBoundingClientRect().width.toFixed(1))}); })()")
    LONG = ("(() => { const o = document.createElement('option');"
            " o.textContent = '布拉葛的記憶（布拉葛・HP246）そして更に長い名前';"
            " o.value = '__long__';"
            " const s = document.getElementById('your-deck');"
            " s.appendChild(o); s.value = '__long__'; return 1; })()")

    async def run():
        out = {}
        for lang in LANGS:
            async with shot.open_app(1100, 620, lang=lang, seed=7) as c:
                out[lang] = json.loads(await c.js(MEASURE))
                await c.js(LONG)
                await asyncio.sleep(0.2)
                out[lang + "+long"] = json.loads(await c.js(MEASURE))
        return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    for lang, m in got.items():
        assert m["you"] == m["ai"], (
            f"{lang} 的兩個下拉不一樣寬：你的 {m['you']}px、對手的 {m['ai']}px")
        assert len(set(m["cols"])) == 1, f"{lang} 的兩欄不一樣寬：{m['cols']}"
    widths = {lang: m["you"] for lang, m in got.items()}
    assert len(set(widths.values())) == 1, f"下拉的寬度隨語言或牌組名變了：{widths}"


@pytest.mark.slow
@browser
def test_the_faces_do_not_push_the_deck_pickers_onto_two_rows():
    """頭像 SHALL NOT 把兩個牌組下拉擠成上下兩列（`battle-ui`）。

    頭像吃掉 80px，而下拉是釘死的寬度（見上一條）。擠成兩列不只是變醜——
    開始畫面會長高，而那是每種語言都會看到的第一個畫面。
    """
    async def run():
        out = {}
        for lang in LANGS:
            async with shot.open_app(1100, 620, lang=lang, seed=7) as c:
                out[lang] = json.loads(await c.js(
                    # 選擇器限定在 #start：連線大廳也有一組牌組下拉，而它是收起來的，
                    # 收起來的元素量到的 top 全是 0，會被算成「第二列」。
                    "(() => JSON.stringify({"
                    " rows: new Set([...document.querySelectorAll('#start .deckpick label')]"
                    ".map(e => Math.round(e.getBoundingClientRect().top))).size,"
                    " faces: document.querySelectorAll('#start .deckface .avatar').length }))()"))
        return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    for lang, m in got.items():
        assert m["rows"] == 1, f"{lang} 的牌組下拉折成了 {m['rows']} 列"
        assert m["faces"] == 4, f"{lang} 的頭像只有 {m['faces']} 個"
