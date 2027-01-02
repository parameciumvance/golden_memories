"""合計攻擊力後面那個發光體的形狀（redraw-battle-icons）。

要釘的就是出錯的那一點：原作是**兩道鋸齒閃電交叉成 X**，四個尖端落在對角線上；
舊版用 clip-path 切的八芒星長芒在上下左右，遠看是一個垂直十字。

所以這裡不比像素、也不比路徑字串（那等於把實作抄一遍），而是問形狀本身：
有幾道閃電、尖端朝哪個方向。方向是照 `教學3.jpg` 量出來的——四個尖端在
-42.4°／-143.2°／+37.9°／+140.2°，全都離兩軸 35° 以上。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import math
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

DECK, OPP = "tio", "wonrei"

# 沿著每條 path 取樣。用 getPointAtLength 而不是讀 d 屬性：要問的是**畫出來的形狀**，
# 讀 d 等於把實作抄進測試，改寫法就紅，改形狀反而不紅。
PROBE = """
(() => {
  const svg = document.querySelector(%s + " .burst-bolts");
  if (!svg) return JSON.stringify({error: "找不到 .burst-bolts"});
  const hidden = getComputedStyle(svg).display === "none";
  const paths = [...svg.querySelectorAll("path")];
  const bolts = paths.map((p) => {
    const L = p.getTotalLength(), pts = [];
    for (let i = 0; i < 360; i++) {
      const q = p.getPointAtLength(L * i / 360);
      pts.push([+q.x.toFixed(2), +q.y.toFixed(2)]);
    }
    return pts;
  });
  return JSON.stringify({hidden, count: paths.length, bolts});
})()
"""


async def _start(c, *, rounds: int = 1) -> None:
    for sel, value in (("your-deck", DECK), ("ai-deck", OPP)):
        await c.js(f"(() => {{ const s = document.getElementById('{sel}');"
                   f" s.value = {json.dumps(value)}; return s.value; }})()")
    await c.js("document.getElementById('start-btn').click(); 0")
    await asyncio.sleep(1.4)
    for _ in range(rounds):
        got = await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                         " if (!c.length) return 'no-cand'; c[0].click(); return 'ok'; })()")
        assert got == "ok", f"選不到候選：{got}"
        await shot.confirm_pick(c)
        async with asyncio.timeout(30):
            while await c.js('!!document.querySelector("#hand.busy")'):
                await asyncio.sleep(0.1)
        await asyncio.sleep(0.5)


@pytest.fixture(scope="module")
def seen():
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            out = {}
            for name, sel in (("field", "'#atk-you .atk-burst'"),
                              ("candidate", "'#hand .cand .atk-burst'")):
                out[name] = json.loads(await c.js(PROBE % sel))
            return out
    try:
        return asyncio.run(run())
    except shot.BrowserUnavailable as exc:                # pragma: no cover - 環境問題
        pytest.skip(str(exc))


def _tips(bolts):
    """四個象限裡離中心最遠的點，連同它相對於中心的角度。"""
    pts = [p for b in bolts for p in b]
    cx, cy = 50.0, 50.0
    best = {}
    for x, y in pts:
        q = ("上" if y < cy else "下") + ("左" if x < cx else "右")
        d = math.hypot(x - cx, y - cy)
        if d > best.get(q, (0,))[0]:
            best[q] = (d, math.degrees(math.atan2(y - cy, x - cx)))
    return best


@pytest.mark.parametrize("where", ["field", "candidate"])
def test_the_total_attack_sits_on_two_crossed_bolts(seen, where):
    """合計攻擊力後面 SHALL 是兩道閃電（`battle-ui`〈合計攻擊力畫在兩道交叉的閃電上〉）。"""
    got = seen[where]
    assert "error" not in got, got.get("error")
    assert not got["hidden"], f"{where} 的閃電被藏起來了"
    assert got["count"] == 2, (
        f"{where} 的發光體由 {got['count']} 條路徑組成——原作是兩道閃電交叉，"
        f"不是一個多芒星")


@pytest.mark.parametrize("where", ["field", "candidate"])
def test_the_bolt_tips_lie_on_the_diagonals(seen, where):
    """四個尖端 SHALL 在對角線上，SHALL NOT 指向上下左右（同上）。

    這一條是那個 bug 的反面：舊版的八芒星長芒正好落在 0°／90°／180°／270°。
    """
    tips = _tips(seen[where]["bolts"])
    assert set(tips) == {"上左", "上右", "下左", "下右"}, f"{where} 缺了象限：{sorted(tips)}"
    for quad, (dist, ang) in sorted(tips.items()):
        off = min(abs(((ang - a + 180) % 360) - 180) for a in (0, 90, 180, 270))
        assert off >= 20, (
            f"{where} 的「{quad}」尖端指向 {ang:.1f}°，離最近的軸只有 {off:.1f}°"
            f"——那是垂直十字，不是交叉的閃電")
        assert dist > 30, f"{where} 的「{quad}」臂只伸到離中心 {dist:.1f}（viewBox 單位）"


def test_an_empty_slot_draws_no_bolts(seen):
    """沒有合計可顯示時 SHALL NOT 畫閃電——空著的星芒比沒有星芒更難理解。"""
    async def run():
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=5) as c:
            await _start(c)
            await c.js("document.getElementById('atk-you').classList.add('empty'); 0")
            await asyncio.sleep(0.1)
            return json.loads(await c.js(PROBE % "'#atk-you .atk-burst'"))
    try:
        got = asyncio.run(run())
    except shot.BrowserUnavailable as exc:                # pragma: no cover - 環境問題
        pytest.skip(str(exc))
    assert got.get("hidden"), "空著的那一格還畫著閃電"
