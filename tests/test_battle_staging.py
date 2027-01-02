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


async def _play_round(c, slot: int = 0) -> None:
    """打完一回合：選牌是兩步，點候選只是預覽，還要確定才送得出去。

    確定走鍵盤那條（Enter）而不是按住：按住要等 `--hold-ms`，而這裡要的是「打一回合」
    這個前提，不是驗手勢本身——手勢另有測試。
    """
    got = await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                     f" if (!c.length) return 'no-cand'; c[Math.min({slot}, c.length - 1)].click();"
                     " return 'ok'; })()")
    assert got == "ok", f"選不到候選：{got}"
    await shot.confirm_pick(c)
    await _settle(c)


async def _start(c, *, rounds: int = 1) -> None:
    """開一場對局並打完指定回合數，讓場上有頁、有合計攻擊力。"""
    for sel, value in (("your-deck", DECK), ("ai-deck", OPP)):
        await c.js(f"(() => {{ const s = document.getElementById('{sel}');"
                   f" s.value = {json.dumps(value)}; return s.value; }})()")
    await c.js("document.getElementById('start-btn').click(); 0")
    await asyncio.sleep(1.4)
    for _ in range(rounds):
        await _play_round(c)


# ---------------------------------------------------------------- 合計攻擊力的著色

# 著色的基準不是引擎給的 base_atks 本身，而是它**扣掉連號 +2** 之後的值
# （`battle-ui`〈合計攻擊力與基準的關係以顏色標示〉）。所以每一條都要把 consecutives
# 一起釘死：不釘的話讀到的是上一回合真的打出去那一頁的連號狀態，而預設牌組整副都是
# 連號，於是「等於基準」那一格會變成綠的，測試紅得莫名其妙。
_PUSH = ("(() => {{ state.atkFrozen = false;"
         " state.board.consecutives = [{consec}, false];"
         " updateBoard({{hps: state.board.hps.slice(), hearts: state.board.hearts.slice(),"
         " shields: state.board.shields.slice(), sets: [false, false],"
         " atks: [{atk}, 10], base_atks: [{base}, 10]}});"
         " state.board.consecutives = [{consec}, false];"
         " renderAtkTotal('you'); return 1; }})()")


def test_the_total_attack_shows_whether_it_was_raised_or_lowered():
    """合計攻擊力 SHALL 依與基準的大小關係上色
    （`battle-ui`〈合計攻擊力與基準的關係以顏色標示〉）。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            out = {}
            for name, atk, base in (("raised", 25, 20), ("lowered", 15, 20), ("same", 20, 20)):
                await c.js(_PUSH.format(consec="false", atk=atk, base=base))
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


def test_a_consecutive_spread_is_coloured_even_with_no_effect_on_it():
    """連號的見開き SHALL 以增加的顏色呈現，即使沒有任何效果作用其上
    （同上需求的〈連號的見開き以增加的顏色呈現〉）。

    基準扣掉連號那 +2，合計沒扣，所以連號本身就讓兩者拉開。再被扣掉正好 2 點時顏色
    歸零——那表示這一頁已經跌回兩張卡自己的攻擊力總和，連號掙來的那一份剛好被抵銷。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            out = {}
            for name, atk in (("untouched", 20), ("bonus_cancelled", 18), ("cut_more", 15)):
                await c.js(_PUSH.format(consec="true", atk=atk, base=20))
                await asyncio.sleep(0.1)
                out[name] = await c.js(
                    "getComputedStyle(document.querySelector('#atk-you .atk-num')).color")
            return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["untouched"] == UP, f"連號且未被動過時應為增色，量到 {got['untouched']}"
    assert got["bonus_cancelled"] == PLAIN, \
        f"連號加成被扣平時不該上色，量到 {got['bonus_cancelled']}"
    assert got["cut_more"] == DOWN, f"跌破兩卡自身總和時應為減色，量到 {got['cut_more']}"


def test_coming_back_to_the_baseline_clears_the_colour():
    """被調高之後又被改回基準 SHALL 回到原色——顏色說的是「現在與基準的關係」，
    不是「這回合有沒有被動過」。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            seen = []
            for atk in (26, 20):
                await c.js(_PUSH.format(consec="false", atk=atk, base=20))
                await asyncio.sleep(0.1)
                seen.append(await c.js(
                    "getComputedStyle(document.querySelector('#atk-you .atk-num')).color"))
            return seen
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got == [UP, PLAIN], f"應為先增色、改回基準後回到原色，量到 {got}"


def test_the_consecutive_candidates_are_coloured_and_the_rest_are_not():
    """候選的合計攻擊力 SHALL 與場上走同一條基準上色
    （同上需求的〈候選上的連號看得出來〉）。

    候選還沒被任何效果作用過，所以這裡上色的實際就是「這一組是連號」——那正是選牌
    當下最該一眼看出來的事。先前這裡是「候選一律不上色」，理由是沒有可比的基準；
    扣掉連號 +2 之後基準就有了，那條於是被這一條取代。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            return json.loads(await c.js(
                "JSON.stringify({cands: [...document.querySelectorAll('.cand-atk .atk-num')]"
                ".map(e => ({col: getComputedStyle(e).color, cls: e.className})),"
                " consec: (state.slotted || []).map(c => !!(c && c.page.consecutive))})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["cands"], "候選區沒有合計攻擊力可量"
    assert len(got["cands"]) == len(got["consec"]), \
        f"畫面上有 {len(got['cands'])} 組、狀態裡有 {len(got['consec'])} 組，對不起來"
    assert any(got["consec"]), "這一局沒有連號組，這條測試只驗到了一半——請換個種子"
    for i, (cand, consec) in enumerate(zip(got["cands"], got["consec"])):
        if consec:
            assert cand["col"] == UP, \
                f"第 {i + 1} 組是連號卻沒上增色：{cand['col']}（class={cand['cls']}）"
        else:
            assert cand["col"] == PLAIN, \
                f"第 {i + 1} 組不是連號卻被上色：{cand['col']}（class={cand['cls']}）"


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
            await _play_round(c)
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
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click();"
                       " return 1; })()")
            await asyncio.sleep(0.2)
            await c.js("(() => { document.getElementById('you-page').dispatchEvent("
                       "new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));"
                       " return 1; })()")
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


# ---------------------------------------------------------------- 選牌兩步

# 真的按下去，不是呼叫 holdStart()：要驗的就是「按住這個手勢會送出」，
# 繞過指標事件等於沒驗到綁定。CDP 沒有現成的長按，所以自己送 pointer 事件。
_PRESS = """
(() => {
  const slot = document.getElementById('you-page');
  const r = slot.getBoundingClientRect();
  const at = {bubbles: true, cancelable: true, clientX: r.left + r.width / 2,
              clientY: r.top + r.height / 2, pointerId: 1, pointerType: 'mouse',
              isPrimary: true, button: 0, buttons: 1};
  slot.dispatchEvent(new PointerEvent('pointerdown', at));
  return 1;
})()
"""
_RELEASE = """
(() => {
  const slot = document.getElementById('you-page');
  slot.dispatchEvent(new PointerEvent('pointerup',
    {bubbles: true, cancelable: true, pointerId: 1, pointerType: 'mouse', isPrimary: true}));
  return 1;
})()
"""
_SENT = ("(() => JSON.stringify({sent: !!window.__sent, preview: !!state.preview,"
         " playing: !!state.playing, busy:"
         " document.getElementById('hand').classList.contains('busy')}))()")


async def _spy_on_pick(c):
    """攔下送出那一刻。不看畫面而看「有沒有真的發出請求」——預覽的重點就在於沒有。"""
    await c.js("""
        (() => { window.__sent = 0;
          const real = window.fetch;
          window.fetch = (...a) => { if (String(a[0]).includes('/api/pick/')) window.__sent++;
                                     return real(...a); };
          return 1; })()""")


def test_clicking_a_candidate_only_previews_it():
    """選取候選 SHALL 把它呈現於主畫面，且 SHALL NOT 送出（`battle-ui`〈玩家操作選牌〉）。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[1].click(); return 1; })()")
            await asyncio.sleep(0.4)
            return json.loads(await c.js(
                "JSON.stringify({sent: window.__sent, preview: !!state.preview,"
                " slot: document.getElementById('you-page').className,"
                " oppEmpty: document.getElementById('opp-page').children.length === 0,"
                " shown: document.getElementById('you-page').children.length > 0,"
                " handBusy: document.getElementById('hand').classList.contains('busy')})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["sent"] == 0, "點一下就送出了，沒有預覽這一步"
    assert got["preview"], "沒有進入預覽狀態"
    assert got["shown"], "主畫面上沒有畫出預覽的那一組"
    assert "previewing" in got["slot"], f"頁面槽沒有標成預覽中：{got['slot']}"
    assert got["oppEmpty"], "對手上一回合的頁沒有清掉——並排會讀成一次對戰"
    assert not got["handBusy"], "候選列被鎖住了，這樣就改不了選擇"


def test_the_preview_can_be_changed():
    """預覽後 SHALL 可改選，主畫面 SHALL 改為呈現後選的那一組。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            seen = []
            for i in (0, 2, 1):
                await c.js(f"(() => {{ document.querySelectorAll('#hand .cand')[{i}].click();"
                           " return 1; })()")
                await asyncio.sleep(0.3)
                seen.append(json.loads(await c.js(
                    "JSON.stringify({idx: state.preview && state.preview.index,"
                    " nums: [...document.querySelectorAll('#you-page .card .num')]"
                    ".map(e => e.textContent),"
                    " marked: [...document.querySelectorAll('#hand .cand')]"
                    ".map(e => e.classList.contains('previewing'))})")))
            sent = int(await c.js("window.__sent"))
            return seen, sent
    try:
        seen, sent = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert sent == 0, "改選的過程中送出了"
    assert len({tuple(r["nums"]) for r in seen}) == 3, \
        f"主畫面沒跟著改選換頁：{[r['nums'] for r in seen]}"
    assert seen[-1]["marked"] == [False, True, False], \
        f"候選上只有最後選的那一組該標記：{seen[-1]['marked']}"


def test_holding_the_page_sends_it():
    """在主畫面上按住至所需時間 SHALL 送出。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            hold = float(await c.js("holdMs()"))
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.2)
            await c.js(_PRESS)
            await asyncio.sleep(hold / 1000 * 0.5)
            half = int(await c.js("window.__sent"))
            await asyncio.sleep(hold / 1000 * 0.8)
            after = int(await c.js("window.__sent"))
            return half, after
    try:
        half, after = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert half == 0, "按住時間還沒到就送出了"
    assert after == 1, "按住夠久了卻沒送出"


def test_letting_go_early_does_not_send_and_keeps_the_preview():
    """按住未達時間即放開 SHALL 取消該次確定並保留預覽。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            hold = float(await c.js("holdMs()"))
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.2)
            await c.js(_PRESS)
            await asyncio.sleep(hold / 1000 * 0.4)
            await c.js(_RELEASE)
            await asyncio.sleep(hold / 1000 * 1.5)
            return json.loads(await c.js(
                "JSON.stringify({sent: window.__sent, preview: !!state.preview,"
                " shown: document.getElementById('you-page').children.length > 0,"
                " slot: document.getElementById('you-page').className})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["sent"] == 0, "按到一半放開還是送出了"
    assert got["preview"] and got["shown"], "放開之後預覽不見了"
    assert "holding" not in got["slot"], f"放開了卻還在倒數：{got['slot']}"


def test_the_hold_shows_how_far_along_it_is():
    """按住期間 SHALL 呈現確定進度的回饋。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.2)
            read = ("(() => { const s = document.getElementById('you-page');"
                    " const st = getComputedStyle(s, '::after');"
                    " return JSON.stringify({cls: s.className, op: st.opacity,"
                    " tf: st.transform, label: document.querySelector('.handlabel').textContent});"
                    " })()")
            before = json.loads(await c.js(read))
            await c.js(_PRESS)
            await asyncio.sleep(0.25)
            during = json.loads(await c.js(read))
            await c.js(_RELEASE)
            await asyncio.sleep(0.2)
            after = json.loads(await c.js(read))
            return before, during, after
    try:
        before, during, after = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert float(before["op"]) == 0, "還沒按就有進度回饋"
    assert float(during["op"]) > 0, "按住時沒有任何進度回饋"
    assert during["tf"] != before["tf"], \
        f"進度條沒有在走：{before['tf']} → {during['tf']}"
    assert during["label"] != before["label"], "按住期間沒告訴玩家鬆開會取消"
    assert float(after["op"]) == 0, "放開之後進度回饋還留著"


def test_the_keyboard_walks_both_steps_without_holding():
    """鍵盤 SHALL 能完成預覽與確定兩步，且確定 SHALL NOT 要求按住。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            # 第一步：數字鍵預覽
            await c.js("""(() => { document.dispatchEvent(new KeyboardEvent('keydown',
                       {key: '1', bubbles: true})); return 1; })()""")
            await asyncio.sleep(0.3)
            mid = json.loads(await c.js(
                "JSON.stringify({sent: window.__sent, preview: !!state.preview,"
                " focused: document.activeElement.id})"))
            # 第二步：Enter 直接確定，不按住
            await c.js("""(() => { document.getElementById('you-page').dispatchEvent(
                       new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return 1; })()""")
            await asyncio.sleep(0.3)
            return mid, int(await c.js("window.__sent"))
    try:
        mid, sent = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert mid["sent"] == 0 and mid["preview"], "數字鍵沒有停在預覽，或直接送出了"
    assert mid["focused"] == "you-page", \
        f"預覽後焦點沒落在頁面槽上（在 {mid['focused']}），鍵盤走不到第二步"
    assert sent == 1, "Enter 沒有送出——鍵盤被要求按住了"


def test_escape_cancels_the_preview_and_returns_focus():
    """預覽中按 Esc SHALL 取消確定狀態，焦點 SHALL 回到候選。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.25)
            await c.js("""(() => { document.dispatchEvent(new KeyboardEvent('keydown',
                       {key: 'Escape', bubbles: true})); return 1; })()""")
            await asyncio.sleep(0.25)
            return json.loads(await c.js(
                "JSON.stringify({sent: window.__sent, preview: !!state.preview,"
                " slot: document.getElementById('you-page').className,"
                " focusedCand: document.activeElement.classList.contains('cand')})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["sent"] == 0, "Esc 竟然送出了"
    assert not got["preview"], "Esc 之後還在等確定"
    assert "previewing" not in got["slot"], f"頁面槽還標著預覽中：{got['slot']}"
    assert got["focusedCand"], "Esc 之後焦點沒回到候選，鍵盤使用者會掉在沒有焦點的畫面上"


def test_a_long_press_on_the_preview_does_not_open_the_card_detail():
    """預覽期間頁面槽上的長按屬於確定，SHALL NOT 開卡片詳情；
    但候選列上同一張卡 SHALL 仍開得起來。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await _spy_on_pick(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.25)
            menu = ("(() => { const el = document.querySelector('%s');"
                    " el.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true,"
                    " cancelable: true})); return 1; })()")
            await c.js(menu % "#you-page .card")
            await asyncio.sleep(0.25)
            onBoard = await c.js(
                "!document.getElementById('card-detail').classList.contains('hidden')")
            await c.js(menu % "#hand .cand .card")
            await asyncio.sleep(0.25)
            inHand = await c.js(
                "!document.getElementById('card-detail').classList.contains('hidden')")
            return bool(onBoard), bool(inHand)
    try:
        on_board, in_hand = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert not on_board, "預覽中長按主畫面那一頁開了卡片詳情，會跟確定手勢撞在一起"
    assert in_hand, "候選列上開不了卡片詳情——那是預覽期間唯一的入口"


# 把 `(pointer: coarse)` 答成 true，其餘查詢照舊。必須在頁面載入**之前**安裝：
# app.js 在載入時就把這個查詢的結果存成一個常數了，等它跑完再換就來不及。
COARSE = """
(() => {
  const real = window.matchMedia.bind(window);
  window.matchMedia = (q) => q.includes("pointer: coarse")
    ? { matches: true, media: q, addEventListener() {}, removeEventListener() {},
        addListener() {}, removeListener() {} }
    : real(q);
})()
"""


def test_on_touch_the_long_press_never_opens_the_detail_even_after_it_confirmed():
    """觸控裝置上頁面槽的長按 SHALL NOT 開卡片詳情，**包括確定已經送出之後**。

    這是一個時序的坑：按住確定是 600ms，而行動瀏覽器的長按選單差不多同時送達，常常
    是 commit() 跑完之後才到。那一刻 state.preview 已經被清掉，只問「還在預覽嗎」
    就會放行，於是同一個長按既確定了又跳出詳情，詳情還蓋在結算演出上面。

    所以這裡刻意**先確定、再送 contextmenu**——順序反過來就驗不到這個坑。
    """
    async def run():
        async with shot.open_app(430, 820, lang="zh-TW", seed=5, before_load=COARSE) as c:
            await _start(c)
            await _spy_on_pick(c)
            assert await c.js("COARSE.matches") in (True, "true"), \
                "補丁沒生效，這條測的其實是滑鼠那一套"
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.25)
            await c.js("(() => { commit(); return 1; })()")     # 長按到時間＝確定
            await asyncio.sleep(0.2)
            await c.js("(() => { const el = document.querySelector('#you-page .card');"
                       " el.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true,"
                       " cancelable: true})); return 1; })()")
            await asyncio.sleep(0.3)
            return json.loads(await c.js(
                "JSON.stringify({preview: !!state.preview, sent: window.__sent,"
                " detail: !document.getElementById('card-detail').classList"
                ".contains('hidden')})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["sent"] == 1, f"前提不成立：確定沒送出去（sent={got['sent']}），這條就測不到時序"
    assert not got["preview"], "前提不成立：確定之後還在預覽，那就不是這條要測的那一刻"
    assert not got["detail"], \
        "確定送出之後那一下長按還是開了卡片詳情——它會蓋在結算演出上面"


def test_on_a_mouse_the_board_page_still_opens_the_detail_on_right_click():
    """滑鼠那邊 SHALL 維持原樣：沒在預覽時，場上那一頁右鍵照樣開得起卡片詳情。

    這是上一條的對價。把攔截寫成「一律攔」最省事，但那會連桌機的右鍵一起拿掉，
    而右鍵正是桌機上看單張卡的入口。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.25)
            await c.js("(() => { commit(); return 1; })()")
            await asyncio.sleep(0.6)
            await c.js("(() => { const el = document.querySelector('#you-page .card');"
                       " el.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true,"
                       " cancelable: true})); return 1; })()")
            await asyncio.sleep(0.3)
            return json.loads(await c.js(
                "JSON.stringify({coarse: COARSE.matches, preview: !!state.preview,"
                " detail: !document.getElementById('card-detail').classList"
                ".contains('hidden')})"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert not got["coarse"], "這台瀏覽器自稱是觸控的，這條對價驗不到滑鼠那一套"
    assert not got["preview"], "前提不成立：確定之後還在預覽"
    assert got["detail"], "桌機上場上那一頁右鍵開不了卡片詳情了"


def test_the_hold_target_does_not_stop_the_page_from_scrolling():
    """`touch-action: none` SHALL 只落在預覽中的那一格，SHALL NOT 外擴到容器——
    設在容器上，窄螢幕的對戰畫面就整個捲不動了。"""
    async def run():
        async with shot.open_app(430, 820, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.3)
            return json.loads(await c.js(
                "JSON.stringify((() => {"
                " const ta = (el) => el ? getComputedStyle(el).touchAction : null;"
                " const slot = document.getElementById('you-page');"
                " const chain = [];"
                " for (let e = slot.parentElement; e; e = e.parentElement)"
                "   chain.push([e.id || e.className, ta(e)]);"
                " return {slot: ta(slot), chain,"
                "         oppSlot: ta(document.getElementById('opp-page'))};"
                "})())"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["slot"] == "none", f"預覽中的那一格沒有擋掉捲動手勢：{got['slot']}"
    assert got["oppSlot"] != "none", "對手那一格也被擋了，那裡沒有要按住的東西"
    blocked = [row for row in got["chain"] if row[1] == "none"]
    assert not blocked, f"touch-action 外擴到容器了，整個畫面會捲不動：{blocked}"


# ---------------------------------------------------------------- 中縫上的「長按確定」

#: 那顆鈕與它那一組兩卡的關係。問的是關係不是座標：直徑是卡寬的比例、鈕心落在中縫、
#: 下緣停在名稱列上——卡寬從 120 到 230 都該成立，寫死像素的測試在改卡寬時會變成
#: 「綠得很可疑」。
_BADGE = """
(() => {
  const slot = document.getElementById("you-page");
  const b = slot.querySelector(".hold-badge");
  if (!b) return JSON.stringify({ none: true });
  const cards = [...slot.querySelectorAll(".card")];
  const R = (e) => e.getBoundingClientRect();
  const bb = R(b), cc = R(cards[0]);
  const seam = (R(cards[0]).right + R(cards[1]).left) / 2;
  const banner = slot.querySelector(".card .banner");
  const burst = document.getElementById("atk-you").getBoundingClientRect();
  const num = document.querySelector("#atk-you .atk-num").getBoundingClientRect();
  return JSON.stringify({
    text: b.textContent,
    cramped: b.classList.contains("cramped"),
    opacity: +getComputedStyle(b).opacity,
    dia: +bb.width.toFixed(1),
    diaOverCardW: +(bb.width / cc.width).toFixed(3),
    dxFromSeam: +(((bb.left + bb.right) / 2) - seam).toFixed(2),
    overBanner: +(bb.bottom - R(banner).top).toFixed(1),
    overBurst: +(burst.bottom - bb.top).toFixed(1),
    round: Math.abs(bb.width - bb.height) <= 1
           && parseFloat(getComputedStyle(b).borderRadius) >= bb.width / 2 - 1,
    // 文字有沒有被圓切掉：撐破盒子就是切了
    fits: b.scrollWidth <= b.clientWidth + 1 && b.scrollHeight <= b.clientHeight + 1,
    // 鈕上的字排成幾行。文案裡寫了一個換行，所以答案只能是 2。
    // 這要單獨問，`fits` 答不了：折行不是溢出，一行放不下就再折一次，盒子永遠沒撐破。
    lines: (() => {
      const r = document.createRange();
      r.selectNodeContents(b);
      const tops = new Set([...r.getClientRects()].map((x) => Math.round(x.top)));
      return tops.size;
    })(),
    // 要問的是「有沒有蓋到合計攻擊力的數字」。#atk-you 的外框連八芒星一起量，
    // 星芒下面那根尖角本來就該被鈕蓋住一點，照外框算會冤枉半顆鈕。
    overNum: +(num.bottom - bb.top).toFixed(1),
    numH: +num.height.toFixed(1),
    // 鈕上那一點被誰收走：鈕只是說明，事件該落在頁面槽上
    hitAtCentre: (document.elementFromPoint((bb.left + bb.right) / 2,
                                            (bb.top + bb.bottom) / 2) || {}).className,
  });
})()
"""


def test_the_preview_puts_a_hold_button_on_the_seam():
    """預覽中 SHALL 於見開き中縫呈現長按提示（`battle-ui`〈玩家操作選牌〉）。

    位置與大小照原作（教學2 的中央截圖）：鈕心在兩卡交界、下緣停在名稱列上、
    直徑約卡寬的三分之一。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.5)
            return json.loads(await c.js(_BADGE))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert not got.get("none"), "預覽中卻沒有長按提示"
    assert not got["cramped"] and got["opacity"] == 1, "1440 寬的版面放得下，卻把它收起來了"
    assert got["round"], "不是一顆圓鈕"
    assert abs(got["dxFromSeam"]) <= 1, f"沒落在兩卡交界：橫向差 {got['dxFromSeam']}px"
    assert -8 <= got["overBanner"] <= 0, f"下緣沒停在名稱列上：差 {got['overBanner']}px"
    assert got["overNum"] <= 0, f"壓到合計攻擊力的數字上了：重疊 {got['overNum']}px"
    assert 0.30 <= got["diaOverCardW"] <= 0.40, f"直徑不像原作的三分之一卡寬：{got['diaOverCardW']}"
    assert got["fits"], "字被圓切掉了"
    assert got["lines"] == 2, f"鈕上的字沒排成兩行，排了 {got['lines']} 行"


def test_the_hold_button_does_not_swallow_the_press():
    """長按提示 SHALL NOT 攔下按壓——手指落在鈕上也要能開始長按。

    鈕若自己收事件，手指稍微滑出鈕外就等於放開，而鈕比那一頁小得多。
    """
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.5)
            at = json.loads(await c.js(_BADGE))
            # 正中鈕心按下去
            await c.js("""
              (() => {
                const b = document.querySelector("#you-page .hold-badge").getBoundingClientRect();
                const x = (b.left + b.right) / 2, y = (b.top + b.bottom) / 2;
                document.elementFromPoint(x, y).dispatchEvent(new PointerEvent("pointerdown",
                  {bubbles: true, cancelable: true, clientX: x, clientY: y,
                   pointerId: 1, pointerType: "touch", isPrimary: true, button: 0, buttons: 1}));
                return 1; })()""")
            await asyncio.sleep(0.15)
            return {
                "hit": at["hitAtCentre"],
                "holding": await c.js(
                    "document.getElementById('you-page').classList.contains('holding')"),
            }
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert "hold-badge" not in str(got["hit"]), f"鈕把那一點收走了：{got['hit']}"
    assert got["holding"], "按在鈕上沒有開始倒數"


def test_the_hold_button_only_exists_while_something_waits_to_be_confirmed():
    """沒有在等確定的時候，畫面上 SHALL NOT 留著一顆要人按的鈕。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            n = "document.querySelectorAll('#you-page .hold-badge').length"
            before = await c.js(n)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.4)
            during = await c.js(n)
            await c.js("(() => { document.dispatchEvent("
                       "new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); return 1; })()")
            await asyncio.sleep(0.3)
            cancelled = await c.js(n)
            await _play_round(c)
            return {"before": before, "during": during, "cancelled": cancelled,
                    "after": await c.js(n)}
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["before"] == 0, "還沒選牌就掛著一顆鈕"
    assert got["during"] == 1, f"預覽中沒有鈕，或畫了 {got['during']} 顆"
    assert got["cancelled"] == 0, "取消預覽之後鈕還留著"
    assert got["after"] == 0, "送出之後鈕還留著"


def test_the_hold_button_speaks_the_language_in_front_of_you():
    """長按提示 SHALL 隨介面語言改寫，且切語言 SHALL NOT 弄丟正在看的預覽。"""
    async def run():
        out = {}
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.5)
            out["zh-TW"] = json.loads(await c.js(_BADGE))
            for lang in ("ja", "en"):
                await c.js(f"switchLang({json.dumps(lang)}); 0")
                await asyncio.sleep(0.5)
                out[lang] = json.loads(await c.js(_BADGE))
        return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    for lang, seen in got.items():
        assert not seen.get("none"), f"{lang}：切過去之後預覽連同鈕都不見了"
        assert seen["text"].strip(), f"{lang}：鈕上沒有字"
        assert "\n" in seen["text"], f"{lang}：鈕上的字沒有斷成兩行——{seen['text']!r}"
        assert seen["fits"], f"{lang}：字被圓切掉了（{seen['text']!r}）"
        # 日文那四個全形字曾經在每個尺寸上都被折成「長押し／で／決定」三行，而 `fits` 過關，
        # 因為折行不算溢出。字級要照最長的一行訂，不是照字數最少的那個語言。
        assert seen["lines"] == 2, f"{lang}：鈕上的字排了 {seen['lines']} 行（{seen['text']!r}）"
    texts = [v["text"] for v in got.values()]
    assert len(set(texts)) == 3, f"三種語言寫的是同一句：{texts}"


def test_the_hold_button_shows_on_an_ordinary_laptop_window():
    """一般筆電視窗 SHALL 看得到這顆鈕——這是它上線第一天就被回報不見的那個版面。

    卡寬是跟著**視窗高度**走的（`--cw` 那個 clamp 裡是 100vh），而真的開一個瀏覽器
    視窗，扣掉分頁列與網址列，可視高度大多落在 620～730，卡寬只剩 96～144px。
    拿 1000px 高的無頭視窗驗收會全程看不到這一段。
    """
    async def run():
        async with shot.open_app(1366, 640, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.5)
            got = json.loads(await c.js(_BADGE))
            got["cw"] = await c.js(
                "parseFloat(getComputedStyle(document.querySelector('#you-page .card')).width)")
            return got
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert not got.get("none"), "預覽中卻沒有長按提示"
    assert got["cw"] < 130, f"這個視窗的卡寬不是矮視窗那一檔（{got['cw']}），測到的不是要測的事"
    assert not got["cramped"] and got["opacity"] == 1, "一般筆電視窗上把鈕收起來了"
    assert got["dia"] >= 30, f"縮得看不懂了：直徑只剩 {got['dia']}px"
    assert got["round"] and got["fits"], "縮過之後不是圓的，或字被切掉了"
    assert got["lines"] == 2, f"鈕上的字排了 {got['lines']} 行"
    assert abs(got["dxFromSeam"]) <= 1, f"沒落在兩卡交界：橫向差 {got['dxFromSeam']}px"
    assert -8 <= got["overBanner"] <= 0, f"下緣沒停在名稱列上：差 {got['overBanner']}px"
    # 數字那一行的行框下緣還含一截行距，看得見的字沒有那麼低；越過這一截才算蓋到字。
    assert got["overNum"] <= got["numH"] * 0.2, (
        f"蓋到合計攻擊力的數字上了：越過行框底 {got['overNum']}px（行高 {got['numH']}px）")


def test_the_hold_button_steps_aside_where_it_would_not_fit():
    """放不下的版面上 SHALL NOT 硬畫——視窗矮到卡寬被壓到 96px 的下限時就是這樣。

    那一檔數字底到名稱列只剩 21px，鈕縮到那麼小，上面一行會被合計攻擊力壓掉。
    不畫也不會讓人無從得知：選牌區標題那一行照樣寫著要按住。
    """
    async def run():
        async with shot.open_app(1152, 560, lang="ja", seed=5) as c:
            await _start(c)
            await c.js("(() => { document.querySelectorAll('#hand .cand')[0].click(); return 1; })()")
            await asyncio.sleep(0.5)
            got = json.loads(await c.js(_BADGE))
            got["label"] = await c.js("document.querySelector('.handlabel').textContent")
            got["cw"] = await c.js(
                "parseFloat(getComputedStyle(document.querySelector('#you-page .card')).width)")
            return got
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["cw"] <= 96, f"這個版面的卡寬不是 96px 的下限那一檔（{got['cw']}），測到的不是要測的事"
    assert got["cramped"] and got["opacity"] == 0, "擠不下卻還是畫了出來"
    assert got["label"].strip(), "鈕收起來了，提示那一行也空著——這樣就沒人知道要按住"
