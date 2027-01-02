"""直式手機上整場對戰不需捲動（fit-battle-on-phone）。

為什麼要用瀏覽器量：`battle-ui`〈直式手機上整場對戰不需捲動〉講的是「同時落在一個
視窗高度內」，而各區域的高度是 CSS 疊出來的——卡寬由 `--cw` 推導、效果框保證四行、
插圖吸收剩下的高度。只有讓瀏覽器真的排一次版，才知道加起來有多高。

尺寸取三個常見的直式手機，不逐一列舉機型：判準寫成「`scrollHeight` 不超過視窗高」，
機型再多也是同一個判準。高度用的是**可視高度**（扣掉瀏覽器的分頁列與網址列之後），
不是螢幕規格上的高度——`--cw` 在這個專案裡是跟著視窗高度走的，拿規格高度驗收會
量到一個沒有人看得到的版面（長按確定鈕就是這樣整顆消失過一次，見 dbf620d）。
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

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                       reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}"),
]

# 三個常見的直式手機可視尺寸：大、中、小。小的那個是最緊的一檔。
PHONES = [(430, 932), (390, 844), (360, 740)]

_FITS = """
JSON.stringify({
  vh: innerHeight,
  scrollH: document.documentElement.scrollHeight,
  over: document.documentElement.scrollHeight - innerHeight,
})
"""

# 選牌那一刻：候選與「要按住的那一頁」必須同時在視窗裡，否則每回合都要上下捲一趟。
_BOTH_VISIBLE = """
(() => {
  const R = s => { const e = document.querySelector(s); if (!e) return null;
    const r = e.getBoundingClientRect(); return {top: +r.top.toFixed(1), bottom: +r.bottom.toFixed(1)}; };
  const inView = r => r && r.top >= 0 && r.bottom <= innerHeight + 0.5;
  const hand = R("#hand .handrow"), page = R("#you-page");
  return JSON.stringify({hand, page, handIn: inView(hand), pageIn: inView(page),
                         scrollY: Math.round(scrollY), vh: innerHeight});
})()
"""


async def _open_battle(c):
    """開一場單人對局，停在第一回合的選牌。"""
    await c.js("document.getElementById('start-btn').click(); 0")
    await asyncio.sleep(1.6)


@pytest.mark.parametrize("w,h", PHONES)
def test_the_battle_screen_fits_a_phone_without_scrolling(w, h):
    """直式手機上對戰畫面 SHALL NOT 需要捲動（`battle-ui`〈直式手機上整場對戰不需捲動〉）。"""
    async def run():
        async with shot.open_app(w, h, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            return json.loads(await c.js(_FITS))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["over"] <= 0, (
        f"{w}x{h} 要捲 {got['over']}px（整頁 {got['scrollH']}，視窗 {got['vh']}）")


_AIM_AT_PAGE = """
(() => {
  const slot = document.getElementById("you-page");
  const r = slot.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const hit = document.elementFromPoint(x, y);
  return JSON.stringify({
    inView: y >= 0 && y <= innerHeight && x >= 0 && x <= innerWidth,
    onSlot: !!hit && (hit === slot || slot.contains(hit)),
    hit: hit ? hit.className || hit.tagName : null,
  });
})()
"""
_HOLD_PAGE = """
(() => {
  const slot = document.getElementById("you-page");
  const r = slot.getBoundingClientRect();
  slot.dispatchEvent(new PointerEvent("pointerdown", {
    bubbles: true, cancelable: true, clientX: r.left + r.width / 2,
    clientY: r.top + r.height / 2, pointerId: 1, pointerType: "touch",
    isPrimary: true, button: 0, buttons: 1}));
  return 1;
})()
"""


@pytest.mark.parametrize("w,h", PHONES)
def test_picking_and_confirming_happen_on_one_screen(w, h):
    """候選與要按住的那一頁 SHALL 同時可見，SHALL NOT 需要捲動才能完成確定。"""
    async def run():
        async with shot.open_app(w, h, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            before = json.loads(await c.js(_BOTH_VISIBLE))
            # 點一下候選進入預覽，再問一次——預覽會換掉主畫面那一頁，高度可能跟著變。
            await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                       " if (c.length) c[0].click(); return 1; })()")
            await asyncio.sleep(0.6)
            after = json.loads(await c.js(_BOTH_VISIBLE))
            # 真的按住那一頁把它送出去。只驗「兩區都看得見」還不算完成確定：
            # 手指只按得到螢幕上的東西，所以要先確認那個點落在視窗內、而且點到的是頁面槽。
            hold = float(await c.js("holdMs()"))
            aim = json.loads(await c.js(_AIM_AT_PAGE))
            await c.js(_HOLD_PAGE)
            await asyncio.sleep(hold / 1000 * 1.6)
            done = json.loads(await c.js(
                "JSON.stringify({playing: !!state.playing, preview: !!state.preview,"
                " scrollY: Math.round(scrollY),"
                " over: document.documentElement.scrollHeight - innerHeight})"))
            return {"before": before, "after": after, "aim": aim, "done": done}
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    for when in ("before", "after"):
        seen = got[when]
        assert seen["scrollY"] == 0, f"{w}x{h} {when}：畫面自己捲走了（scrollY={seen['scrollY']}）"
        assert seen["handIn"], f"{w}x{h} {when}：候選不在視窗裡（{seen['hand']}，視窗高 {seen['vh']}）"
        assert seen["pageIn"], f"{w}x{h} {when}：要按住的那一頁不在視窗裡（{seen['page']}）"
    aim = got["aim"]
    assert aim["inView"], f"{w}x{h}：要按住的那個點不在視窗裡（{aim}）"
    assert aim["onSlot"], f"{w}x{h}：按下去會被別的東西接走（接到的是 {aim['hit']}）"
    done = got["done"]
    assert done["scrollY"] == 0, f"{w}x{h}：確定的過程把畫面捲走了（scrollY={done['scrollY']}）"
    assert done["over"] == 0, f"{w}x{h}：送出之後整頁又溢出 {done['over']}px"
    assert not done["preview"], f"{w}x{h}：按住到時間了卻還停在預覽"
    assert done["playing"], f"{w}x{h}：按住到時間了卻沒送出"


# ---------------------------------------------------------------- 對戰記錄的面板

_LOG_STATE = """
(() => {
  const w = document.getElementById("logwrap");
  const R = s => { const e = document.querySelector(s); if (!e) return null;
    const r = e.getBoundingClientRect();
    return {top: Math.round(r.top + scrollY), h: Math.round(r.height)}; };
  return JSON.stringify({
    open: w.classList.contains("open"),
    logH: Math.round(document.getElementById("log").getBoundingClientRect().height),
    bands: {oppPage: R("#opp-page"), youPage: R("#you-page"), hand: R("#hand"),
            youBar: R("#battle > .side.you")},
    playing: !!state.playing,
    round: state.board ? state.board.round : null,
    cards: document.querySelectorAll("#log button.logcard").length,
    dmgs: document.querySelectorAll("#log button.logdmg").length,
    detailOpen: !document.getElementById("card-detail").classList.contains("hidden"),
    dmgOpen: !document.getElementById("dmg-detail").classList.contains("hidden"),
  });
})()
"""


async def _play_round(c):
    """打完一回合。確定走 Enter——這裡要的是「有記錄可看」這個前提，不是驗手勢。"""
    got = await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                     " if (!c.length) return 'no-cand'; c[0].click(); return 'ok'; })()")
    assert got == "ok", f"選不到候選：{got}"
    await shot.confirm_pick(c)
    for _ in range(140):                      # 等演出跑完
        if not await c.js("!!state.playing"):
            await asyncio.sleep(0.2)
            if not await c.js("!!state.playing"):
                return
        await asyncio.sleep(0.15)
    raise AssertionError("演出一直沒結束")


def test_the_log_is_a_panel_on_a_phone_and_costs_no_layout_height():
    """手機上結算日誌 SHALL NOT 常駐（`battle-ui`〈結算回饋〉），開合 SHALL NOT 動到版面。"""
    async def run():
        async with shot.open_app(430, 932, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            await _play_round(c)
            shut = json.loads(await c.js(_LOG_STATE))
            await c.js("document.querySelector('.logbtn').click(); 0")
            await asyncio.sleep(0.4)
            open_ = json.loads(await c.js(_LOG_STATE))
            await c.js("document.getElementById('log-close').click(); 0")
            await asyncio.sleep(0.3)
            return {"shut": shut, "open": open_,
                    "again": json.loads(await c.js(_LOG_STATE))}
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert not got["shut"]["open"] and got["shut"]["logH"] == 0, "手機上記錄一開始就佔著版面"
    assert got["open"]["open"] and got["open"]["logH"] > 0, "按了入口卻沒開出面板"
    assert not got["again"]["open"], "關不掉"
    for name in ("oppPage", "youPage", "hand", "youBar"):
        a, b = got["shut"]["bands"][name], got["open"]["bands"][name]
        assert a == b, f"開記錄把 {name} 推動了：{a} → {b}"


def test_the_panel_still_opens_card_details_and_damage_breakdowns():
    """面板裡的卡名與傷害值 SHALL 仍可分別開啟卡片詳情與計算過程。

    既有的兩條測試（`test_log_card_lookup`／`test_damage_breakdown_ui`）跑在 1280x880 的
    桌機版面上，記錄是常駐的；手機上它改成面板，是不同的呈現，要另外問一次。
    """
    async def run():
        async with shot.open_app(430, 932, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            await _play_round(c)
            await _play_round(c)              # 兩回合：卷得回上一回合的條目
            await c.js("document.querySelector('.logbtn').click(); 0")
            await asyncio.sleep(0.4)
            out = {"listed": json.loads(await c.js(_LOG_STATE))}
            # 捲到最上面＝第一回合的條目，從那裡開一張卡的詳情
            await c.js("(() => { const l = document.getElementById('log'); l.scrollTop = 0;"
                       " const b = l.querySelector('button.logcard'); if (b) b.click(); return 1; })()")
            await asyncio.sleep(0.4)
            out["afterCard"] = json.loads(await c.js(_LOG_STATE))
            await c.js("document.getElementById('detail-close').click(); 0")
            await asyncio.sleep(0.3)
            await c.js("(() => { const b = document.querySelector('#log button.logdmg');"
                       " if (b) b.click(); return 1; })()")
            await asyncio.sleep(0.4)
            out["afterDmg"] = json.loads(await c.js(_LOG_STATE))
            return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["listed"]["cards"] > 0, "面板裡沒有任何可點的卡名"
    assert got["listed"]["dmgs"] > 0, "面板裡沒有任何可點的傷害值"
    assert got["afterCard"]["detailOpen"], "從面板裡點卡名沒有開出卡片詳情"
    assert got["afterDmg"]["dmgOpen"], "從面板裡點傷害值沒有開出計算過程"
    for when in ("afterCard", "afterDmg"):
        assert got[when]["round"] == got["listed"]["round"], f"{when}：開個詳情把回合推進了"


# ---------------------------------------------------------------- 兩態版面

_PHASE = """
(() => {
  const R = s => { const e = document.querySelector(s); if (!e) return null;
    const r = e.getBoundingClientRect();
    return {top: Math.round(r.top + scrollY), h: Math.round(r.height)}; };
  const card = document.querySelector("#you-page .cardrow .card[data-number]");
  const opp = document.querySelector("#opp-page .cardrow .card[data-number]");
  const inner = (e) => e && e.getBoundingClientRect().height
                       - 2 * parseFloat(getComputedStyle(e).borderTopWidth);
  const shown = (e) => !!e && getComputedStyle(e).display !== "none";
  const art = card && card.querySelector(".art");
  return JSON.stringify({
    settling: document.getElementById("battle").classList.contains("settling"),
    playing: !!state.playing,
    handShown: shown(document.getElementById("hand")),
    cw: card ? +parseFloat(getComputedStyle(card).width).toFixed(1) : null,
    over: document.documentElement.scrollHeight - innerHeight,
    // 插圖佔卡內高度
    artShare: art && card ? +(art.getBoundingClientRect().height / inner(card)).toFixed(3) : null,
    metaShown: shown(card && card.querySelector(".meta")),
    oppCard: !!opp,
    oppBannerShown: shown(opp && opp.querySelector(".banner")),
    oppH: opp ? Math.round(opp.getBoundingClientRect().height) : null,
    youH: card ? Math.round(card.getBoundingClientRect().height) : null,
    bands: {oppSlot: R("#opp-page"), youSlot: R("#you-page"),
            oppBar: R("#battle > .side.opponent"), youBar: R("#battle > .side.you")},
    logLines: document.querySelectorAll("#log > *").length,
  });
})()
"""


@pytest.mark.parametrize("w,h", PHONES)
def test_the_candidate_strip_collapses_while_the_round_plays_out(w, h):
    """直式手機上，結算期間候選區 SHALL 收起，選牌時 SHALL 回來
    （`battle-ui`〈直式手機的版面隨對局階段切換〉；原作教學3 結算中整條不見）。
    """
    async def run():
        async with shot.open_app(w, h, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            await c.js("(() => { const e = document.querySelectorAll('#hand .cand')[0];"
                       " if (e) e.click(); return 1; })()")
            await asyncio.sleep(0.5)
            pick = json.loads(await c.js(_PHASE))
            await shot.confirm_pick(c)
            await asyncio.sleep(0.9)
            settle = json.loads(await c.js(_PHASE))
            await asyncio.sleep(4.0)
            back = json.loads(await c.js(_PHASE))
            return {"pick": pick, "settle": settle, "back": back}
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["pick"]["handShown"], f"{w}x{h} 選牌態卻看不到候選"
    assert not got["settle"]["handShown"], f"{w}x{h} 結算態候選沒有收起"
    assert got["settle"]["settling"] and got["settle"]["playing"], (
        f"{w}x{h} 量到的不是結算態：{got['settle']}")
    assert got["back"]["handShown"], f"{w}x{h} 演出結束後候選沒有回來"
    # 卡片在階段交界不改變大小——原作兩態的卡一樣大
    assert got["pick"]["cw"] == got["settle"]["cw"] == got["back"]["cw"], (
        f"{w}x{h} 卡寬隨階段變了："
        f"{got['pick']['cw']}／{got['settle']['cw']}／{got['back']['cw']}")
    for when, seen in got.items():
        assert seen["over"] == 0, f"{w}x{h} {when}：要捲 {seen['over']}px"


@pytest.mark.parametrize("w,h", PHONES)
def test_the_art_keeps_more_than_half_the_card_on_a_phone(w, h):
    """直式手機上插圖 SHALL 佔卡內高度一半以上，場上的卡 SHALL NOT 畫卡號列
    （`battle-ui`〈直式手機上場上的卡依原作取捨卡面欄位〉；原作量到 54%／沒有卡號列）。

    這條是使用者回報「主畫面卡圖被裁太多」的那件事。插圖是卡的身分，被名稱帶、效果框與
    一條原作沒有的卡號列擠到只剩三成時，看起來就不像那張卡了。
    """
    async def run():
        async with shot.open_app(w, h, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            await c.js("(() => { const e = document.querySelectorAll('#hand .cand')[0];"
                       " if (e) e.click(); return 1; })()")
            await asyncio.sleep(0.5)
            return json.loads(await c.js(_PHASE))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert not got["metaShown"], f"{w}x{h} 場上的卡還畫著卡號列"
    assert got["artShare"] >= 0.50, (
        f"{w}x{h} 插圖只佔卡內高度的 {got['artShare']:.0%}（卡寬 {got['cw']}）")


@pytest.mark.parametrize("w,h", PHONES)
def test_the_opponent_page_stays_on_the_board_as_art(w, h):
    """結算後對手那一頁 SHALL 仍留在場上，選牌態 SHALL 以插圖呈現，其名稱 SHALL 仍可由紀錄取得
    （`battle-ui`〈對頁保留至下次選牌〉的直式手機情形）。
    """
    async def run():
        async with shot.open_app(w, h, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            await _play_round(c)
            await asyncio.sleep(0.4)
            out = {"after": json.loads(await c.js(_PHASE))}
            out["log"] = json.loads(await c.js(
                "JSON.stringify({cards: [...document.querySelectorAll('#log button.logcard')]"
                ".map(e => e.textContent.trim())})"))
            return out
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    a = got["after"]
    assert a["oppCard"], f"{w}x{h} 結算後對手那一頁不在場上了"
    assert not a["oppBannerShown"], f"{w}x{h} 選牌態的對手卡還畫著名稱帶"
    assert a["oppH"] < a["youH"], (
        f"{w}x{h} 對手那一頁仍佔著一個完整卡面的高度（{a['oppH']} vs {a['youH']}）")
    assert len(got["log"]["cards"]) >= 4, (
        f"{w}x{h} 紀錄裡說不出雙方開了哪幾張（只有 {got['log']['cards']}）")


def test_nothing_shifts_inside_one_phase():
    """同一階段之內 SHALL NOT 有區域位移（`battle-ui`〈畫面佈局穩定〉的直式手機情形）。

    跨階段換版面是允許的（原作如此），同一階段內記錄一行一行長出來卻把別處推開不是。
    """
    async def run():
        async with shot.open_app(390, 844, lang="zh-TW", seed=7) as c:
            await _open_battle(c)
            await c.js("(() => { const e = document.querySelectorAll('#hand .cand')[0];"
                       " if (e) e.click(); return 1; })()")
            await asyncio.sleep(0.5)
            await shot.confirm_pick(c)
            seen = []
            for _ in range(5):                       # 演出推進中連量五次
                await asyncio.sleep(0.45)
                s = json.loads(await c.js(_PHASE))
                if s["settling"]:
                    seen.append(s)
            return seen
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert len(got) >= 3, f"結算態只量到 {len(got)} 次，不足以看出有沒有位移"
    assert got[-1]["logLines"] > got[0]["logLines"], "紀錄沒有長出新行，這條測試沒驗到東西"
    first = got[0]["bands"]
    for i, s in enumerate(got[1:], 1):
        assert s["bands"] == first, (
            f"結算態第 {i} 次量到版面動了：{s['bands']} ≠ {first}")


# ---------------------------------------------------------------- 橫向不出格

_H_OVERFLOW = """
(() => {
  const de = document.documentElement;
  const bad = [];
  for (const e of document.querySelectorAll("body *")) {
    const r = e.getBoundingClientRect();
    if (r.width === 0 || getComputedStyle(e).position === "fixed") continue;
    if (r.left < -0.5 || r.right > innerWidth + 0.5)
      bad.push({c: (e.className || e.tagName).toString().slice(0, 26),
                l: Math.round(r.left), r: Math.round(r.right)});
  }
  return JSON.stringify({over: de.scrollWidth - innerWidth, bad: bad.slice(0, 6)});
})()
"""


@pytest.mark.parametrize("w,h", PHONES + [(412, 650), (375, 667)])
@pytest.mark.parametrize("lang", ["zh-TW", "ja", "en"])
def test_the_start_screen_does_not_run_off_the_side(w, h, lang):
    """開始畫面 SHALL NOT 橫向出格。

    牌組那一列會出格是因為 `<select>` 的內在最小寬度是「最長的那個選項」，flex 的自動最小
    尺寸就釘在那裡，整列固定 404px；398px 以下的螢幕上左邊那顆頭像被切掉、整頁多一條
    橫向捲軸。所以三種語言都要驗——撐出那個寬度的是選項文字，而它隨語言變。
    """
    async def run():
        async with shot.open_app(w, h, lang=lang, seed=7) as c:
            await asyncio.sleep(0.6)
            return json.loads(await c.js(_H_OVERFLOW))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["over"] == 0, (
        f"{w}x{h} {lang}：開始畫面橫向多出 {got['over']}px，出格的是 {got['bad']}")


@pytest.mark.parametrize("w,h", PHONES)
def test_the_battle_screen_does_not_run_off_the_side(w, h):
    """對戰畫面 SHALL NOT 橫向出格——縱向不捲動不代表橫向沒問題。"""
    async def run():
        async with shot.open_app(w, h, lang="ja", seed=7) as c:
            await _open_battle(c)
            await c.js("(() => { const e = document.querySelectorAll('#hand .cand')[0];"
                       " if (e) e.click(); return 1; })()")
            await asyncio.sleep(0.5)
            return json.loads(await c.js(_H_OVERFLOW))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")
    assert got["over"] == 0, (
        f"{w}x{h}：對戰畫面橫向多出 {got['over']}px，出格的是 {got['bad']}")
