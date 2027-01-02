"""三語介面的瀏覽器驗收（add-trilingual-ui 任務 8.1、8.2、8.4）。

這支測試問三件事：換語言會不會動到版面（8.1）、換語言會不會動到對局（8.2）、三條版面
不變式在三種語言下打完一整場是不是都還成立（8.4）。三件事都只有在真的瀏覽器裡才看得
見，所以共用一條啟動流程（`tools/shot.py` 的 `open_app`）——截圖工具量的是哪個畫面，
這裡量的就是哪個畫面。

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

# 每回合選牌之前的一張快照。卡號從 `.meta span:first-child` 讀——那是卡片元件自己印的
# 編號，不受語言影響，正好當作「這張是哪一張」的身分證。
OBSERVE = """
(() => {
  const nums = (el) => [...el.querySelectorAll(".meta span:first-child")]
    .map((s) => s.textContent);
  return JSON.stringify({
    round: state.board ? state.board.round : 0,
    opp: nums(document.getElementById("opp-page")),
    you: nums(document.getElementById("you-page")),
    cands: [...document.querySelectorAll("#hand .cand")]
      .map((c) => ({ slot: Number(c.dataset.slot), nums: nums(c) })),
    heights: Object.fromEntries(%s.map(
      (id) => [id, document.getElementById(id).offsetHeight])),
  });
})()
""" % json.dumps(list(REGIONS))


async def _until(c, expr: str, what: str, timeout: float = 25) -> None:
    """輪詢到頁面上某件事成立為止。比睡固定秒數準，也比睡固定秒數快。"""
    loop = asyncio.get_event_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if await c.js(expr):
            return
        await asyncio.sleep(0.08)
    raise AssertionError(f"等不到：{what}")


async def _play(c, rounds: int) -> list[dict]:
    """開一場、照固定順序選牌打到指定回合數或終局，回傳每回合的觀測值。

    觀測在**點選之前**取：那是玩家正在做決定的那一刻，也是三條不變式該成立的那一刻
    （對頁還留著上一回合的、候選還在各自的槽位上、各區域高度還是釘死的）。

    每回合在演出**開始之後**才把 `state.skip` 打開——那正是「演出をスキップ」鈕做的事。
    時機是關鍵：`playEvents()` 一進來就先 `state.skip = false`，所以在點選之後立刻設是
    沒有用的（第一版就是這樣寫，三種語言打十回合要兩分鐘，而我以為是跳過了的）。
    跳掉的是動畫不是結算，事件序列與數值一模一樣。
    """
    await c.js("document.getElementById('start-btn').click(); 0")
    await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選牌")
    seen = []
    for _ in range(rounds):
        obs = json.loads(await c.js(OBSERVE))
        if not obs["cands"]:
            break
        slot = min(c_["slot"] for c_ in obs["cands"])
        obs["picked"] = slot
        seen.append(obs)
        await c.js(f"document.querySelector('#hand .cand[data-slot=\"{slot}\"]').click(); 0")
        await shot.confirm_pick(c)       # 點候選只是預覽，要再確定一次才打得出去
        await _until(c, "state.playing ? (state.skip = true) : false", "演出開始")
        await _until(c, "!state.playing", "演出結束")
        await _until(c,
                     "!!document.querySelector('#hand .cand')"
                     " || !document.getElementById('result').classList.contains('hidden')",
                     "下一回合的候選牌或結算畫面")
    await asyncio.sleep(0.25)                # 讓最後一次 render 落地
    return seen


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
#
# 這段變異被改過兩次，兩次都是因為「它原本撐的那一塊被補強了」：
#
# * 2026-12-25 數值圖示上線前，玩家名是不帶空格的「You」重複——那時撐高資訊列的其實
#   是旁邊那顆「Shield 0」藥丸被擠到換行，玩家名自己從頭到尾只是橫向溢出。盾改成
#   圖示加數字之後就擠不出第二行了，於是改成帶空格、斷得了行的字串。
# * 2027-01-01 玩家名補上 `white-space: nowrap` 與刪節號（記錄鈕搬走之後名字留下來，
#   日文在 360px 會在名字內部折行，整列被撐高 17px）。補完之後資訊列再也推不高——
#   那是好事，但這條變異就又什麼都量不到了。
#
# 所以現在同時撐頂列的規則入口：`#topbar` 沒有固定高度，按鈕文字夠長就會折行把它撐開，
# 而頂列正是 REGIONS 裡的一員。哪天它也被補強，這條會再紅一次——紅的時候要做的事
# 和前兩次一樣：換一個真的還推得動的地方，而不是把這條刪掉。
OVERLONG = """
(() => {
  const real = window.fetch;
  window.fetch = async (input, init) => {
    const r = await real(input, init);
    const url = typeof input === "string" ? input : input?.url || "";
    if (!url.includes("en.json")) return r;
    const d = await r.clone().json();
    d.battle.sideYou = "You ".repeat(45);
    d.start.rules = "Rules ".repeat(30);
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


@pytest.fixture(scope="module")
def three_matches():
    """同種子、同牌組、同選牌序列，三種語言各打完一整場，回傳三份紀錄。

    一場十二個對頁，打到候選發完為止。三場共用同一個瀏覽器 session（換語言靠重載），
    因為啟動一次要十秒而重載只要一秒多。下面兩條測試問的是同一場對局的兩個面向——
    結果一不一樣（8.2）、版面有沒有守住（8.4）——所以打一次就好。
    """
    snap = "JSON.stringify({board: state.board, entries: logEntries.map(" \
           "(e) => [e.key, e.values ?? null, e.cls ?? null])})"

    async def run():
        out = {}
        async with shot.open_app(seed=7) as c:
            for lang in LANGS:
                await _reload(c, lang)
                out[lang] = {"lang": await c.js("I18n.lang()"),
                             "rounds": await _play(c, 20)}
                out[lang].update(json.loads(await c.js(snap)))
        return out

    try:
        return asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


def test_switching_language_does_not_change_the_match(three_matches):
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
    got = three_matches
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


def test_a_whole_match_keeps_the_three_layout_invariants(three_matches):
    """一整場打完，三條版面不變式在三種語言下 SHALL 全部成立（`localization`）。

    不變式是設計決策，不是實作細節，所以在三種語言下各驗一次：
      ① 各區域固定高度——整場不隨回合變，也不隨語言變
      ② 對頁保留到下次選牌——選牌當下，上一回合雙方打出的對頁還在桌上
      ③ 候選補空位不往前遞補——沒被選走的候選留在原本的槽位，新牌補進空出來的那格

    ① 上面那兩條測試已經在「切語言」這個情境下驗過了；這裡問的是另一件事：**同一種
    語言打一整場**，高度會不會隨著回合數、紀錄行數、或某張特別長的卡而漂移。
    """
    got = three_matches
    for lang in LANGS:
        rounds = got[lang]["rounds"]
        # 種子 7 這一場在第 8 回合分出勝負（`_play` 的回合上限是 20，所以這是真的打完了
        # 而不是數到上限停手）。下限只是防「一回合都沒打成」——真正的回合數由引擎決定。
        assert 5 <= len(rounds) < 20, f"{lang} 打了 {len(rounds)} 回合，這場不對勁"
        assert len(rounds) == len(got[LANGS[0]]["rounds"]), (
            f"{lang} 打了 {len(rounds)} 回合，{LANGS[0]} 打了 "
            f"{len(got[LANGS[0]]['rounds'])} 回合")

        # ① 整場高度不漂移
        for region in REGIONS:
            seen = {r["round"]: r["heights"][region] for r in rounds}
            assert len(set(seen.values())) == 1, (
                f"{lang} 的 #{region} 高度在一場之內就變了（回合→高度）：{seen}")

        # ② 選牌當下，上一回合的對頁還在桌上
        assert rounds[0]["opp"] == [] and rounds[0]["you"] == [], (
            f"{lang} 第一回合選牌前桌上就有對頁了：{rounds[0]['opp']} / {rounds[0]['you']}")
        for prev, cur in zip(rounds, rounds[1:]):
            assert len(cur["opp"]) == 2, (
                f"{lang} 第 {cur['round']} 回合選牌時對手的對頁不見了：{cur['opp']}")
            kept = next(c["nums"] for c in prev["cands"] if c["slot"] == prev["picked"])
            assert cur["you"] == kept, (
                f"{lang} 第 {cur['round']} 回合選牌時，你上一回合打出的對頁不在桌上了："
                f"桌上是 {cur['you']}，上一回合選的是 {kept}")

        # ③ 沒被選走的候選留在原槽位，新牌補進空出來的那格
        for prev, cur in zip(rounds, rounds[1:]):
            before = {c["slot"]: c["nums"] for c in prev["cands"]}
            after = {c["slot"]: c["nums"] for c in cur["cands"]}
            for slot, nums in before.items():
                if slot == prev["picked"]:
                    continue
                assert after.get(slot) == nums, (
                    f"{lang} 第 {prev['round']} → {cur['round']} 回合之間，沒被選走的候選"
                    f"換了位置：槽 {slot} 原本是 {nums}，現在是 {after.get(slot)}"
                    f"（整列：{before} → {after}）")
            refilled = after.get(prev["picked"])
            assert refilled is None or refilled != before[prev["picked"]], (
                f"{lang} 第 {cur['round']} 回合，被選走的槽 {prev['picked']} 還是原本那張"
                f"{refilled}")
