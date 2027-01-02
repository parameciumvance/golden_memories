"""對戰中的操作入口在演出圖層上仍讀得出來（polish-phone-controls）。

為什麼要用瀏覽器量：合計攻擊力的閃電是絕對定位、尺寸由 `--cw` 換算，而那一列的操作入口
是 flex 排出來的——兩者會不會相交，只有讓瀏覽器真的排一次版才知道。直式手機上日誌鈕
**整顆**落在閃電的框裡（390×844 量到鈕 192.3–227.3、閃電 142.6–247.4）。

測的是規則不是座標：**相交時才**要求該入口有不透明底。日後若改成把鈕挪出中線，
相交不成立，測試照樣通過——它釘的是〈與演出圖層相交的入口自帶底〉這條規則本身。

不透明底要讀 `backgroundColor` 的 alpha，不能只看有沒有 `background`：底板是
`linear-gradient`，那是 `background-image`，單靠它時 `backgroundColor` 仍算透明
（`.roundinfo` 先前就是這樣）。實作因此在漸層後面補了實色。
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

PHONES = [(430, 932), (390, 844), (360, 740)]

# 跳過鈕在選牌階段是 .invisible（visibility: hidden，位置照佔）。量之前先把它顯示出來：
# 演出期間它就是在這個位置、這個尺寸被看到的，而演出期間合計攻擊力也正在畫。
_SHOW_SKIP = '(() => { document.getElementById("skip-btn").classList.remove("invisible"); return 1; })()'

_MEASURE = """
(() => {
  const R = e => { const r = e.getBoundingClientRect();
    return {l: +r.left.toFixed(1), t: +r.top.toFixed(1),
            r: +r.right.toFixed(1), b: +r.bottom.toFixed(1)}; };
  const meets = (a, b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;
  const alpha = c => { const m = /rgba?\\(([^)]+)\\)/.exec(c);
    if (!m) return 1; const p = m[1].split(",").map(Number);
    return p.length > 3 ? p[3] : 1; };
  /* 閃電探出它的版面方框（四個尖端落在放大過的 <svg> 裡），所以取 .burst-bolts
     這個 svg 的框，而不是 .atk-total 的文字框。 */
  const bolts = [...document.querySelectorAll(".atk-total .burst-bolts")]
    .filter(s => getComputedStyle(s).display !== "none").map(R);
  const out = [];
  for (const sel of ["#skip-btn", ".logbtn"]) {
    const e = document.querySelector(sel);
    if (!e) { out.push({sel, missing: true}); continue; }
    const cs = getComputedStyle(e);
    if (cs.display === "none") { out.push({sel, off: true}); continue; }
    const box = R(e);
    out.push({sel, box, meets: bolts.filter(b => meets(box, b)).length,
              bg: cs.backgroundColor, alpha: alpha(cs.backgroundColor)});
  }
  return JSON.stringify({bolts, controls: out});
})()
"""

_ROW = """
(() => {
  const alpha = c => { const m = /rgba?\\(([^)]+)\\)/.exec(c);
    if (!m) return 1; const p = m[1].split(",").map(Number);
    return p.length > 3 ? p[3] : 1; };
  return JSON.stringify([...document.querySelectorAll(".fieldaux > *")]
    .filter(e => getComputedStyle(e).display !== "none")
    .map(e => ({what: e.id || e.className, alpha: alpha(getComputedStyle(e).backgroundColor)})));
})()
"""


async def _play_a_round(c):
    """開一場、打完第一回合——要有人開牌，合計攻擊力才會畫出來。"""
    await c.js("document.getElementById('start-btn').click(); 0")
    await asyncio.sleep(1.4)
    got = await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                     " if (!c.length) return 'no-cand'; c[0].click(); return 'ok'; })()")
    assert got == "ok", f"沒有候選可選：{got}"
    assert await shot.confirm_pick(c), "按住確定沒生效（主畫面沒進入預覽？）"
    async with asyncio.timeout(30):
        while await c.js('!!document.querySelector("#hand.busy")'):
            await asyncio.sleep(0.1)
    await asyncio.sleep(0.5)


@pytest.mark.parametrize("w,h", PHONES)
def test_controls_that_meet_the_burst_have_an_opaque_backdrop(w, h):
    """與演出圖層相交的操作入口 SHALL 自帶不透明底，SHALL NOT 只靠堆疊順序。"""
    async def run():
        async with shot.open_app(w, h, lang="zh-TW", seed=7) as c:
            await _play_a_round(c)
            await c.js(_SHOW_SKIP)
            return json.loads(await c.js(_MEASURE))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")

    assert got["bolts"], f"{w}x{h} 量不到任何閃電，這一回合沒有人開牌？"
    seen = [k for k in got["controls"] if not k.get("off") and not k.get("missing")]
    assert seen, f"{w}x{h} 兩顆操作入口都不在畫面上"
    for k in seen:
        if not k["meets"]:
            continue
        assert k["alpha"] > 0, (
            f"{w}x{h} 的 {k['sel']} 與合計攻擊力的閃電相交，卻沒有不透明底"
            f"（backgroundColor {k['bg']}）——細筆畫壓在閃電的亮黃上讀不出來，"
            f"堆疊順序在上面也一樣")


def test_the_controls_row_is_styled_the_same_way():
    """同一列的元件 SHALL 採同一種做法，SHALL NOT 一部分有底板、一部分沒有。"""
    async def run():
        async with shot.open_app(390, 844, lang="zh-TW", seed=7) as c:
            await _play_a_round(c)
            await c.js(_SHOW_SKIP)
            return json.loads(await c.js(_ROW))
    try:
        row = asyncio.run(run())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")

    assert len(row) >= 2, f"那一列只量到 {row}"
    bare = [e["what"] for e in row if e["alpha"] <= 0]
    assert not bare, (
        f"那一列有 {len(row)} 個元件，其中 {bare} 是透明底、其餘有底板——"
        f"讀得出來的那幾個會讓人以為整列都沒問題")
