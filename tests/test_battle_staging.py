"""對戰演出的強化（polish-battle-staging）。

這支測試問的是只有瀏覽器答得出來的事：顏色、字幕、數字怎麼走、按住多久才算。

合計攻擊力的著色刻意用**合成事件**驅動 `updateBoard()`，而不是去找一場剛好有加攻
與減攻的真實對局：顏色有三種狀態（高於／低於／等於基準），要在一場真實對局裡湊齊
三種又要能重播，得把測試綁在特定卡與特定種子上——那樣測到的其實是那場對局，
不是著色規則。合成事件走的仍是正式碼那條路（`updateBoard` → `renderAtkTotal`），
CSS 也是真的。

至於「基準值真的從引擎流到前端」，另有一條測試打一場真的對局來看。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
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

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                       reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}"),
]

# style.css 的 --n-up／--n-down，與卡面效果文的 +N／-N 同一組。
UP = "rgb(77, 224, 59)"
DOWN = "rgb(210, 21, 26)"
PLAIN = "rgb(255, 255, 255)"      # .atk-num 的預設白

DECK, OPP = "tio", "wonrei"


async def _settle(c, timeout: float = 20.0) -> None:
    """等演出跑完。

    固定 sleep 不夠：一回合的事件數隨效果多寡而變，睡到一半注入合成事件，剩下的
    真事件會把它蓋掉——第一版就是這樣量到一片白的。`state.playing` 由 playEvents
    自己維護，問它才準。
    """
    end = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < end:
        if not await c.js("!!state.playing"):
            await asyncio.sleep(0.15)       # 讓 playEvents 之後的 applySnapshot 也落地
            if not await c.js("!!state.playing"):
                return
        await asyncio.sleep(0.1)
    raise AssertionError("等不到演出結束")


async def _start(c, *, rounds: int = 1) -> None:
    """開一場對局並打完指定回合數，讓場上有頁、有合計攻擊力。"""
    for sel, value in (("your-deck", DECK), ("ai-deck", OPP)):
        await c.js(f"(() => {{ const s = document.getElementById('{sel}');"
                   f" s.value = {json.dumps(value)}; return s.value; }})()")
    await c.js("document.getElementById('start-btn').click(); 0")
    await asyncio.sleep(1.4)
    for _ in range(rounds):
        got = await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                         " if (!c.length) return 'no-cand'; c[0].click(); return 'ok'; })()")
        assert got == "ok", f"選不到候選：{got}"
        await _settle(c)


# ---------------------------------------------------------------- 合計攻擊力的著色

def test_the_total_attack_shows_whether_it_was_raised_or_lowered():
    """合計攻擊力 SHALL 依與基準的大小關係上色（`battle-ui`〈合計攻擊力的增減看得出來〉）。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            out = {}
            for name, atk, base in (("raised", 25, 20), ("lowered", 15, 20), ("same", 20, 20)):
                await c.js(
                    "(() => { state.atkFrozen = false;"
                    f" updateBoard({{hps: state.board.hps.slice(), hearts: state.board.hearts.slice(),"
                    f" shields: state.board.shields.slice(), sets: [false, false],"
                    f" atks: [{atk}, 10], base_atks: [{base}, 10]}}); return 1; }})()")
                await asyncio.sleep(0.1)
                out[name] = await c.js(
                    "getComputedStyle(document.querySelector('#atk-you .atk-num')).color")
            return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["raised"] == UP, f"高於基準時應為增色，量到 {got['raised']}"
    assert got["lowered"] == DOWN, f"低於基準時應為減色，量到 {got['lowered']}"
    assert got["same"] == PLAIN, f"等於基準時不該上色，量到 {got['same']}"


def test_coming_back_to_the_baseline_clears_the_colour():
    """被調高之後又被改回基準 SHALL 回到原色——顏色說的是「現在與基準的關係」，
    不是「這回合有沒有被動過」。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            seen = []
            for atk in (26, 20):
                await c.js(
                    "(() => { state.atkFrozen = false;"
                    f" updateBoard({{hps: state.board.hps.slice(), hearts: state.board.hearts.slice(),"
                    f" shields: state.board.shields.slice(), sets: [false, false],"
                    f" atks: [{atk}, 10], base_atks: [20, 10]}}); return 1; }})()")
                await asyncio.sleep(0.1)
                seen.append(await c.js(
                    "getComputedStyle(document.querySelector('#atk-you .atk-num')).color"))
            return seen
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got == [UP, PLAIN], f"應為先增色、改回基準後回到原色，量到 {got}"


def test_the_candidates_are_never_coloured():
    """候選區的合計攻擊力 SHALL NOT 上色：那是還沒開出的頁，沒有可比的基準。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            # 場上的那顆被染成綠的同時，候選那幾顆要毫無動靜。
            await c.js(
                "(() => { state.atkFrozen = false;"
                " updateBoard({hps: state.board.hps.slice(), hearts: state.board.hearts.slice(),"
                " shields: state.board.shields.slice(), sets: [false, false],"
                " atks: [99, 10], base_atks: [20, 10]}); return 1; })()")
            await asyncio.sleep(0.1)
            return json.loads(await c.js(
                "JSON.stringify({field: getComputedStyle("
                "document.querySelector('#atk-you .atk-num')).color,"
                " cands: [...document.querySelectorAll('.cand-atk .atk-num')]"
                ".map(e => getComputedStyle(e).color),"
                " classes: [...document.querySelectorAll('.cand-atk .atk-num')]"
                ".map(e => e.className)})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["field"] == UP, "前提不成立：場上那顆沒被染色，這條就測不到東西"
    assert got["cands"], "候選區沒有合計攻擊力可量"
    assert all(col == PLAIN for col in got["cands"]), f"候選被上色了：{got['cands']}"
    assert not any("num-up" in cl or "num-down" in cl for cl in got["classes"]), \
        f"候選的合計攻擊力掛上了增減 class：{got['classes']}"


def test_the_baseline_really_travels_from_the_engine_to_the_board():
    """基準值 SHALL 由引擎經快照與事件送達前端，而非前端自己記。

    上面三條用合成事件驗著色規則；這一條打一場真的對局，確認那個欄位真的流得到。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            return json.loads(await c.js(
                "JSON.stringify({base: state.board.baseAtks, atks: state.board.atks,"
                " snapYou: state.snapshot.you.round_initial_atk,"
                " snapOpp: state.snapshot.opponent.round_initial_atk})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert isinstance(got["base"], list) and len(got["base"]) == 2, \
        f"board 沒有基準攻擊力：{got['base']}"
    assert all(isinstance(v, int) for v in got["base"]), f"基準不是數字：{got['base']}"
    assert isinstance(got["snapYou"], int) and isinstance(got["snapOpp"], int), \
        "快照裡沒有 round_initial_atk"


# ---------------------------------------------------------------- 逐格跳號

# 錄下畫面上那個數字的每一次變動。跳號是時間上的行為，只看頭尾等於沒看。
#
# 用 MutationObserver 而不是定時取樣：最快的那一格只有 10ms，12ms 的輪詢會漏掉中間值，
# 於是看起來像「一次跳了兩格」——第一版就是這樣誤判的。重繪本身是離散事件，直接聽它。
_REC = """
(() => {
  window.__samples = [];
  const root = document.getElementById('%s');
  const read = () => {
    const el = root.querySelector('%s');
    return el ? el.textContent : null;
  };
  const push = () => { const v = read(); if (v !== null) window.__samples.push(v); };
  push();
  window.__obs = new MutationObserver(push);
  window.__obs.observe(root, { childList: true, subtree: true, characterData: true });
  return 1;
})()
"""
_REC_START = _REC % ("atk-you", ".atk-num")
_REC_STOP = "(() => { window.__obs.disconnect(); return JSON.stringify(window.__samples); })()"


def _event(atks, base=None, hps=None):
    """合成一則事件：沒指定的欄位沿用當下盤面。"""
    base = base if base is not None else atks
    hp = f"[{hps[0]}, {hps[1]}]" if hps else "state.board.hps.slice()"
    return ("(() => { state.atkFrozen = false;"
            f" updateBoard({{hps: {hp}, hearts: state.board.hearts.slice(),"
            f" shields: state.board.shields.slice(), sets: [false, false],"
            f" atks: [{atks[0]}, {atks[1]}], base_atks: [{base[0]}, {base[1]}]}});"
            " return 1; })()")


def _runs(samples):
    """把連續取樣壓成「值的變化序列」（連續重複只留一個）。"""
    out = []
    for v in samples:
        if not out or out[-1] != v:
            out.append(v)
    return [int(v) for v in out if v.lstrip("-").isdigit()]


def test_the_total_attack_walks_to_its_new_value_one_step_at_a_time():
    """合計攻擊力的變化 SHALL 逐格走過去（`battle-ui`〈數值變化逐格跳到新值〉）。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            start = int(await c.js("state.display.atks[PLAYER]"))
            await c.js(_REC_START)
            await c.js(_event([start + 20, 10], base=[start, 10]))
            await asyncio.sleep(1.2)
            return start, json.loads(await c.js(_REC_STOP))
    try:
        start, samples = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    seq = _runs(samples)
    assert seq[-1] == start + 20, f"最後沒走到目標：{seq[-3:]}"
    assert len(seq) >= 15, f"只看到 {len(seq)} 個中間值，這不叫逐格：{seq}"
    steps = {b - a for a, b in zip(seq, seq[1:])}
    assert steps == {1}, f"不是一格一格走：{sorted(steps)}"


def test_a_new_target_mid_flight_continues_instead_of_restarting():
    """跳號途中又被改動 SHALL 由當前顯示的值續跳，SHALL NOT 回頭重來。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            start = int(await c.js("state.display.atks[PLAYER]"))
            await c.js(_REC_START)
            await c.js(_event([start + 40, 10], base=[start, 10]))
            await asyncio.sleep(0.25)                  # 走到一半
            mid = int(await c.js("state.display.atks[PLAYER]"))
            await c.js(_event([start + 2, 10], base=[start, 10]))
            await asyncio.sleep(1.5)
            return start, mid, json.loads(await c.js(_REC_STOP))
    try:
        start, mid, samples = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    seq = _runs(samples)
    assert start < mid < start + 40, f"前提不成立：換目標時還沒走到半路（{start} → {mid}）"
    assert seq[-1] == start + 2, f"最後沒走到新目標：{seq[-3:]}"
    assert max(seq) < start + 40, f"走到了舊目標才回頭，不是續跳：{seq}"
    steps = {b - a for a, b in zip(seq, seq[1:])}
    assert steps <= {1, -1}, f"換目標時跳了格：{sorted(steps)}"


def test_skipping_puts_every_number_straight_at_its_final_value():
    """按下跳過 SHALL 讓各數值直接顯示最終值。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            start = int(await c.js("state.display.atks[PLAYER]"))
            await c.js("state.skip = true; 0")
            await c.js(_REC_START)
            await c.js(_event([start + 30, 10], base=[start, 10]))
            await asyncio.sleep(0.4)
            return start, json.loads(await c.js(_REC_STOP))
    try:
        start, samples = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    seq = _runs(samples)
    assert seq[-1] == start + 30, f"沒到最終值：{seq}"
    assert len(seq) <= 2, f"跳過了還在逐格跳：{seq}"


def test_hp_does_not_walk():
    """HP SHALL NOT 逐格跳：單次傷害動輒數十點，逐格跳會把一次攻擊拖成好幾秒。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            hp = int(await c.js("state.board.hps[PLAYER]"))
            await c.js(_REC % ("you-bar", "#hpnum-you"))
            await c.js(_event([20, 10], hps=[hp - 30, 100]))
            await asyncio.sleep(0.8)
            return hp, json.loads(await c.js(_REC_STOP))
    try:
        hp, samples = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    seq = _runs(samples)
    assert seq[-1] == hp - 30, f"HP 沒更新：{seq}"
    assert len(seq) <= 2, f"HP 逐格跳了，中間值有 {len(seq)} 個：{seq}"


def test_the_layout_holds_while_a_number_gains_a_digit():
    """跳號跨越位數 SHALL NOT 改變版面（見〈畫面佈局穩定〉）。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            box = "(() => { const r = (id) => { const e = document.getElementById(id);" \
                  " const b = e.getBoundingClientRect();" \
                  " return [Math.round(b.top), Math.round(b.height)]; };" \
                  " return JSON.stringify({you: r('you-bar'), opp: r('opp-bar')," \
                  " atk: r('atk-you'), hand: r('hand')}); })()"
            await c.js(_event([9, 9], base=[9, 9]))
            await asyncio.sleep(0.6)
            before = json.loads(await c.js(box))
            await c.js(_event([120, 9], base=[9, 9]))
            await asyncio.sleep(0.15)                  # 跳號途中，正跨過位數
            during = json.loads(await c.js(box))
            await asyncio.sleep(2.0)
            after = json.loads(await c.js(box))
            return before, during, after
    try:
        before, during, after = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert before == during == after, \
        f"跳號改動了版面：\n前 {before}\n中 {during}\n後 {after}"


def test_a_big_change_does_not_take_proportionally_longer():
    """跳號的時間由預算分攤，SHALL NOT 隨差值線性成長。

    差 1 格時是一次看得見的停頓（每格有下限），差 20 格時整段仍在預算內——
    不這麼做的話，大招把攻擊力改動二三十點就會跳上好幾秒，與 `effect_applied`
    那 520ms 的節拍完全脫節。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            out = {}
            for name, dist in (("one", 1), ("twenty", 20)):
                base = int(await c.js("state.display.atks[PLAYER]"))
                await c.js("""
                    (() => { window.__t = []; const root = document.getElementById('atk-you');
                      window.__obs = new MutationObserver(() => {
                        const el = root.querySelector('.atk-num');
                        if (el) window.__t.push([el.textContent, performance.now()]);
                      });
                      window.__obs.observe(root, {childList: true, subtree: true, characterData: true});
                      window.__t0 = performance.now(); return 1; })()""")
                await c.js(_event([base + dist, 10], base=[base, 10]))
                await asyncio.sleep(1.6)
                rec = json.loads(await c.js(
                    "(() => { window.__obs.disconnect();"
                    " return JSON.stringify({t0: window.__t0, rows: window.__t}); })()"))
                rows = [r for r in rec["rows"] if r[0] == str(base + dist)]
                assert rows, f"{name}: 沒走到目標 {base + dist}"
                out[name] = rows[0][1] - rec["t0"]
            return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    # 上限留了餘裕：這是在 headless 瀏覽器裡量的牆鐘時間，不是節拍器。
    assert got["one"] <= 300, f"差 1 格花了 {got['one']:.0f}ms，比一格的上限還久"
    assert got["twenty"] <= 700, f"差 20 格花了 {got['twenty']:.0f}ms，超出預算太多"
    assert got["twenty"] < got["one"] * 8, (
        f"差 20 格花了 {got['twenty']:.0f}ms、差 1 格 {got['one']:.0f}ms——"
        "時間跟著差值線性成長了，預算沒有發揮作用")


def test_a_running_tick_does_not_hold_up_the_next_event():
    """跳號 SHALL NOT 阻塞演出：ticker 自己跑，`step()` 照原本的節拍走。

    寫成 `await tick(...)` 的話，每一則改動數值的事件都會被拉長一次跳號的時間，
    一回合下來就是好幾秒。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            base = int(await c.js("state.display.atks[PLAYER]"))
            # 先起一段長跳號，再在它跑的途中丟下一則事件，量那一則花了多久。
            await c.js(_event([base + 40, 10], base=[base, 10]))
            await asyncio.sleep(0.08)
            took = await c.js(
                "(() => { const t = performance.now();"
                + _event([base + 41, 10], base=[base, 10])[len("(() => { "):-len(" })()")]
                + " return performance.now() - t; })()")
            mid = int(await c.js("state.display.atks[PLAYER]"))
            return float(took), base, mid
    try:
        took, base, mid = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert base < mid < base + 40, f"前提不成立：第二則事件丟出時跳號已經走完（{base} → {mid}）"
    assert took < 50, f"套用一則事件花了 {took:.0f}ms——演出被跳號擋住了"


# ---------------------------------------------------------------- 回合開場字幕

_WATCH_BANNER = """
(() => {
  window.__banner = [];
  const el = document.getElementById('round-banner');
  const push = () => window.__banner.push(
    {show: el.classList.contains('show'), text: el.innerText.trim()});
  push();
  window.__bobs = new MutationObserver(push);
  window.__bobs.observe(el, {attributes: true, childList: true, subtree: true,
                            characterData: true});
  return 1;
})()
"""
_BANNER_STOP = "(() => { window.__bobs.disconnect(); return JSON.stringify(window.__banner); })()"


def test_each_round_opens_with_a_banner():
    """每回合的演出 SHALL 以標示回合數的字幕開場（`battle-ui`〈回合開場有字幕〉）。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)                       # 第 1 回合打完，場上有頁
            await c.js(_WATCH_BANNER)
            await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                       " c[0].click(); return 1; })()")
            await _settle(c)
            # round_start 帶的是**下一個**要打的回合，演完之後 board.round 就是它。
            now = int(await c.js("state.board.round"))
            return now, json.loads(await c.js(_BANNER_STOP))
    try:
        now, seen = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    shown = [row for row in seen if row["show"] and row["text"]]
    assert shown, f"整回合都沒有字幕出現：{seen}"
    nums = {int(n) for row in shown for n in re.findall(r"\d+", row["text"])}
    assert now in nums, \
        f"字幕說的回合數與盤面對不上：字幕 {[r['text'] for r in shown]}、盤面第 {now} 回合"
    assert not seen[-1]["show"], "字幕沒有自行消失"


def test_the_final_round_says_so():
    """最終回合的字幕 SHALL 標示它是最終回合，且判定讀快照的 max_rounds。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            out = {}
            out["middle"] = await c.js(
                "(() => { showRoundBanner(2);"
                " return document.getElementById('round-banner').innerText.trim(); })()")
            out["final"] = await c.js(
                "(() => { showRoundBanner(state.snapshot.max_rounds);"
                " return document.getElementById('round-banner').innerText.trim(); })()")
            # max_rounds 若改成 3，第 3 回合就該是最終回合——判定不是寫死的 10。
            out["moved"] = await c.js(
                "(() => { state.snapshot.max_rounds = 3; showRoundBanner(3);"
                " return document.getElementById('round-banner').innerText.trim(); })()")
            out["notYet"] = await c.js(
                "(() => { showRoundBanner(2);"
                " return document.getElementById('round-banner').innerText.trim(); })()")
            return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert "\n" not in got["middle"], f"一般回合不該有第二行：{got['middle']!r}"
    assert "\n" in got["final"], f"最終回合沒有標示：{got['final']!r}"
    assert "\n" in got["moved"], \
        f"max_rounds 改成 3 之後第 3 回合仍不是最終回合，判定寫死了：{got['moved']!r}"
    assert "\n" not in got["notYet"], \
        f"max_rounds 為 3 時第 2 回合不該標成最終回合：{got['notYet']!r}"


def test_skipping_skips_the_banner_too():
    """跳過演出時 SHALL NOT 出現字幕。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js(_WATCH_BANNER)
            await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                       " c[0].click(); return 1; })()")
            await asyncio.sleep(0.05)
            await c.js("document.getElementById('skip-btn').click(); 0")
            await _settle(c)
            return json.loads(await c.js(_BANNER_STOP))
    try:
        seen = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert not any(row["show"] for row in seen), f"按了跳過字幕還是出現了：{seen}"


def test_the_banner_does_not_move_anything():
    """字幕 SHALL NOT 改變任何區域的位置或高度（見〈畫面佈局穩定〉）。"""
    box = ("(() => { const r = (id) => { const e = document.getElementById(id);"
           " const b = e.getBoundingClientRect();"
           " return [Math.round(b.top), Math.round(b.left),"
           " Math.round(b.width), Math.round(b.height)]; };"
           " return JSON.stringify({you: r('you-bar'), opp: r('opp-bar'),"
           " pages: r('you-page'), hand: r('hand'), log: r('log')}); })()")

    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            before = json.loads(await c.js(box))
            await c.js("(() => { showRoundBanner(state.snapshot.max_rounds); return 1; })()")
            await asyncio.sleep(0.3)
            during = json.loads(await c.js(box))
            await c.js("(() => { hideRoundBanner(); return 1; })()")
            await asyncio.sleep(0.3)
            after = json.loads(await c.js(box))
            return before, during, after
    try:
        before, during, after = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert before == during == after, \
        f"字幕動到了版面：\n前 {before}\n中 {during}\n後 {after}"
