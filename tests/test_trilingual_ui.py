"""三語介面的瀏覽器驗收（add-trilingual-ui 任務 8.1、8.2）。

這支測試問兩件事：換語言會不會動到版面（8.1），換語言會不會動到對局（8.2）。
兩件事都只有在真的瀏覽器裡才看得見，所以共用一條啟動流程（`tools/shot.py` 的
`open_app`）——截圖工具量的是哪個畫面，這裡量的就是哪個畫面。

跑不動瀏覽器的機器上整支略過；也掛了 `slow` 標記，開發中可用 `-m "not slow"` 跳過。

**版面（決策 7）**：這個介面有三條版面不變式，而「各區域固定高度」是最容易被文字長度
推翻的一條。英文比中日文長——`Deck manager` 比「デッキ管理」長一倍，條件句
`[When your attack is higher than the opponent's]` 比「【相手より攻が高いとき】」長兩倍。
推翻的方式很溫和：某一塊多包一行，下面整欄往下擠，而截圖看起來只是「有點不一樣」。

所以量，不要看。拿 `offsetHeight` 問瀏覽器，三種語言必須一模一樣。

為什麼在同一個 session 裡切語言而不是開三次：那同時把「切語言之後版面不變」一起驗了，
而那才是玩家真的會做的事（切換鈕在頂列，四個畫面都點得到）。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("golden_shot", ROOT / "tools/shot.py")
shot = importlib.util.module_from_spec(_spec)
try:
    _spec.loader.exec_module(shot)
except Exception as exc:                                  # pragma: no cover - 環境問題
    shot, _why = None, f"（{exc}）"
else:
    _why = ""

LANGS = ("zh-TW", "ja", "en")

# 量的是對戰畫面上高度被釘死的那幾塊。`#log` 與 `#hand` 在寬螢幕下是 flex-basis: 0 的欄，
# 高度該由容器決定而不是由內容決定——那正是不變式說的事。
REGIONS = ("topbar", "opp-bar", "you-bar", "hand", "log")

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                       reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}"),
]


async def _until(c, expr: str, what: str, timeout: float = 25) -> None:
    """輪詢到頁面上某件事成立為止。比睡固定秒數準，也比睡固定秒數快。"""
    loop = asyncio.get_event_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if await c.js(expr):
            return
        await asyncio.sleep(0.08)
    raise AssertionError(f"等不到：{what}")


async def _play(c, rounds: int) -> None:
    """開一場、照固定順序選牌打完指定回合數。

    每回合在演出**開始之後**才把 `state.skip` 打開——那正是「演出をスキップ」鈕做的事。
    時機是關鍵：`playEvents()` 一進來就先 `state.skip = false`，所以在點選之後立刻設是
    沒有用的（第一版就是這樣寫，三種語言打十回合要兩分鐘，而我以為是跳過了的）。
    跳掉的是動畫不是結算，事件序列與數值一模一樣。
    """
    await c.js("document.getElementById('start-btn').click(); 0")
    await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選牌")
    for _ in range(rounds):
        picked = await c.js(
            "(() => { const n = document.querySelectorAll('#hand .cand');"
            " if (!n.length) return false; n[0].click(); return true; })()")
        if not picked:
            break
        await _until(c, "state.playing ? (state.skip = true) : false", "演出開始")
        await _until(c, "!state.playing", "演出結束")
        await _until(c,
                     "!!document.querySelector('#hand .cand')"
                     " || !document.getElementById('result').classList.contains('hidden')",
                     "下一回合的候選牌或結算畫面")
    await asyncio.sleep(0.25)                # 讓最後一次 render 落地


def _measure(before_load: str = "") -> dict[str, dict[str, int]]:
    """開一場、打一回合，然後逐一切語言，回傳每種語言的各區域高度。"""
    async def run():
        async with shot.open_app(lang=LANGS[0], seed=7, before_load=before_load) as c:
            await _play(c, 1)
            out = {}
            for lang in LANGS:
                await c.js(f"switchLang({json.dumps(lang)}); 0")
                await asyncio.sleep(0.4)
                out[lang] = json.loads(await c.js(
                    "JSON.stringify(Object.assign({sideYouLen: I18n.t('battle.sideYou').length},"
                    " Object.fromEntries("
                    f"{json.dumps(list(REGIONS))}.map((id) => "
                    "[id, document.getElementById(id).offsetHeight]))))"))
            return out
    try:
        return asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


# 把英文文本撐長：玩家名 180 字、每一行戰鬥紀錄 300 字。這段必須在頁面載入**之前**
# 安裝——三份目錄是 loadMeta() 一次全載的，等 app.js 跑完再包 fetch 就太遲了
# （第一版就是這樣，補丁從來沒生效，而測試「通過」了）。
OVERLONG = """
(() => {
  const real = window.fetch;
  window.fetch = async (input, init) => {
    const r = await real(input, init);
    const url = typeof input === "string" ? input : input?.url || "";
    if (!url.includes("en.json")) return r;
    const d = await r.clone().json();
    d.battle.sideYou = "You".repeat(60);
    d.log.attack = "x".repeat(300) + " {who} {atk} {damage}";
    return new Response(JSON.stringify(d), { headers: r.headers });
  };
})()
"""


def test_the_fixed_height_regions_are_the_same_in_all_three_languages():
    """三種語言下各固定高度區域的 `offsetHeight` SHALL 相同（`localization`）。"""
    got = _measure()
    for region in REGIONS:
        heights = {lang: got[lang][region] for lang in LANGS}
        assert len(set(heights.values())) == 1, f"#{region} 的高度隨語言變了：{heights}"


def test_an_overlong_string_really_would_be_caught():
    """刻意塞一段過長的英文 SHALL 讓上面那條紅起來。

    這條是上面那條的對價。版面測試最常見的失敗方式不是「沒通過」，是「永遠通過」——
    量錯區域、補丁沒生效、或量到一個本來就不受內容影響的數字，於是它再也報不出任何事。
    """
    got = _measure(OVERLONG)
    assert got["en"]["sideYouLen"] == 180, (
        f"過長的英文沒有進到目錄裡（量到 {got['en']['sideYouLen']} 字），"
        f"這條變異什麼都沒驗到")
    moved = {r: {lang: got[lang][r] for lang in LANGS}
             for r in REGIONS if len({got[lang][r] for lang in LANGS}) > 1}
    assert moved, (f"把英文文本撐長之後沒有任何區域的高度改變：{got}。"
                   f"那表示上面那條測試量到的數字與文字長度無關，等於什麼都沒在守。")


async def _reload(c, lang: str) -> None:
    """換語言並重新載入，讓下一場從頭就是那個語言。

    走重載而不是另外開一個瀏覽器：啟動一次要十秒，重載只要一秒多，而這條測試要跑
    三遍同樣的對局。

    語言直接寫 localStorage，而且這支測試開瀏覽器時**不能**傳 `lang`：`open_app` 的
    `lang` 是用 `addScriptToEvaluateOnNewDocument` 實作的，那段腳本每一次新文件載入
    都會跑，於是每次重載都把語言寫回去。第一版就是這樣，三輪其實都是繁中，而測試
    理所當然地通過了——下面那條「三輪真的是三種語言」的斷言就是為了這件事而在。
    """
    await c.js(f"localStorage.setItem({json.dumps(shot.LANG_KEY)}, {json.dumps(lang)}); 0")
    await c.send("Page.navigate", url=f"http://localhost:{shot.APP_PORT}/")
    loop = asyncio.get_event_loop()
    end = loop.time() + 20
    while loop.time() < end:
        # META 是模組層的 let，不掛在 window 上，所以要用 typeof 探——重載當下
        # app.js 還沒跑，直接寫裸名會擲 ReferenceError。
        if await c.js('typeof META !== "undefined" && !!META'
                      ' && !!document.getElementById("start-btn")'):
            return
        await asyncio.sleep(0.2)
    raise AssertionError(f"重載之後 {lang} 的頁面一直沒就緒")


def test_switching_language_does_not_change_the_match():
    """同種子、同牌組、同選牌序列在三種語言下 SHALL 得到完全相同的一場對局
    （`localization`〈切換語言不改變任何對局結果〉）。

    為什麼要特地驗：規則全在伺服器，而伺服器根本不知道語言這回事——所以這條**應該**
    恆真。恆真的東西正是最容易在不知不覺中失去的：只要有人把某個判斷寫成看譯文
    （`if (text === "幸運")`），對局就開始取決於介面語言，而失敗方式是「換個語言打，
    結果不一樣」，沒有人會把那件事聯想到翻譯。

    比對的是與語言無關的那一層：`state.board` 的數字，以及戰鬥紀錄的**鍵與具名值**
    （`logEntries` 存的是 `{key, values}`，成句是呈現時才做的）。文字本身當然不同，
    那正是重點。
    """
    snap = "JSON.stringify({board: state.board, entries: logEntries.map(" \
           "(e) => [e.key, e.values ?? null, e.cls ?? null])})"

    async def run():
        out = {}
        async with shot.open_app(seed=7) as c:
            for lang in LANGS:
                await _reload(c, lang)
                out[lang] = {"lang": await c.js("I18n.lang()")}
                await _play(c, 10)
                out[lang].update(json.loads(await c.js(snap)))
        return out

    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")

    base = got[LANGS[0]]
    assert base["entries"], "第一場根本沒有戰鬥紀錄，這條測試什麼都沒比到"
    assert base["board"]["round"] > 1, "對局沒有真的打起來"
    assert [got[la]["lang"] for la in LANGS] == list(LANGS), (
        f"三輪根本不是三種語言：{[got[la]['lang'] for la in LANGS]}。"
        f"那樣的話下面每一條斷言都只是在比對同一種語言的兩次重播。")
    for lang in LANGS[1:]:
        assert got[lang]["board"] == base["board"], (
            f"{lang} 的場面數字與 {LANGS[0]} 不同：\n"
            f"  {LANGS[0]}: {base['board']}\n  {lang}: {got[lang]['board']}")
        assert got[lang]["entries"] == base["entries"], (
            f"{lang} 的事件序列與 {LANGS[0]} 不同（第一個差異："
            + next((f"#{i} {a} vs {b}" for i, (a, b) in
                    enumerate(zip(base["entries"], got[lang]["entries"])) if a != b),
                   f"長度 {len(base['entries'])} vs {len(got[lang]['entries'])}") + "）")
