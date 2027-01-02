"""卡圖上的攻擊力：什麼時候印、什麼時候只遮（polish-battle-readout 任務 3.5）。

卡圖印的是「金色化前」的數字，而本作全卡固定金色化（攻 +1），所以卡圖那個數字一律
不作數、整塊遮掉（`.atkover`）。遮掉之後要不要補印正確值，**依場合分流**：

* **場上與候選不補。** 原作場上的卡只畫見開き的合計攻擊力、不畫單張；而且合計那顆
  星芒正落在這兩個角上，補印會疊字。
* **逐張檢視補。** 卡片詳情、牌組編輯器、挑卡視窗一次看一張，那裡問的就是「這張卡
  多少攻」——讓人去別處換算是刁難。

這支測試問的是只有瀏覽器答得出來的事：數字有沒有在該在的地方、有沒有在不該在的地方
冒出來，以及它落不落在遮罩那一格裡。比的是「數字的框在遮罩的框內」這層關係，不是
座標常數——遮罩的尺寸（29% / 15.5%）哪天重量，測試不必跟著改。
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

# 期望值自己算一次，不向前端問——向前端問等於拿它的答案對它自己的答案。
# 金色化 +1 的出處是引擎（engine/cards.py 的 GOLDEN_ATK_BONUS），這裡照著抄一個
# 常數會在它改動時悄悄錯開，所以直接匯入。
import sys
sys.path.insert(0, str(ROOT / "src"))
from golden.engine.cards import GOLDEN_ATK_BONUS   # noqa: E402

_CARDS = {c["number"]: c for c in json.loads((ROOT / "data/cards.json").read_text("utf-8"))}
EFFECTIVE_ATK = {n: c["atk"] + GOLDEN_ATK_BONUS for n, c in _CARDS.items()}

# 一張卡上「卡圖那一角」的狀態：遮罩在不在、數字在不在、兩者的框對不對得上。
# 只看載入完成的卡圖（有 .artwrap）——圖還沒到的卡用的是另一套備援數字，不是這裡的事。
PROBE = """
(card) => {
  const wrap = card.querySelector(".artwrap");
  if (!wrap) return { loaded: false };
  const over = wrap.querySelector(".atkover");
  const num = wrap.querySelector(".atk");
  const box = (e) => { const r = e.getBoundingClientRect();
    return { l: +r.left.toFixed(1), r: +r.right.toFixed(1),
             t: +r.top.toFixed(1), b: +r.bottom.toFixed(1) }; };
  const vis = (e) => { const s = getComputedStyle(e);
    return s.display !== "none" && s.visibility !== "hidden" && +s.opacity > 0; };
  const text = num && num.querySelector(".atknum");
  return {
    loaded: true,
    number: card.dataset.number,
    over: over ? box(over) : null,
    overSide: over ? (over.classList.contains("right") ? "right" : "left") : null,
    bolt: !!(num && num.querySelector(".atkbolt")),
    num: num && vis(num) && text
      ? { text: text.textContent.trim(), ...box(text), fontPx:
          +parseFloat(getComputedStyle(text).fontSize).toFixed(1) }
      : null,
    // 備援數字（.card > .atk，不在 .artwrap 裡）有沒有留下來
    stray: [...card.children].some((e) => e.classList.contains("atk")),
  };
}
"""

BOARD = f"""
(() => {{
  const probe = {PROBE};
  const grab = (sel) => [...document.querySelectorAll(sel)].map(probe);
  return JSON.stringify({{
    field: grab("#you-page .card, #opp-page .card"),
    hand: grab("#hand .cand .card"),
  }});
}})()
"""

SHELF = f"""
(() => {{
  const probe = {PROBE};
  const grab = (sel) => [...document.querySelectorAll(sel)].map(probe);
  const detail = document.querySelector("#detail-img");
  return JSON.stringify({{
    builder: grab("#builder .bd-cell .card"),
    picker: grab("#picker-list .pick-item .card"),
    detail: detail ? probe(detail) : null,
  }});
}})()
"""


async def _until(c, expr: str, what: str, tries: int = 300):
    for _ in range(tries):
        if await c.js(expr) in (True, "true"):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"等不到{what}")


@pytest.fixture(scope="module")
def seen() -> dict:
    async def go():
        out = {}
        # 1) 對局中的場上與候選
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=7) as c:
            await c.js("document.getElementById('start-btn').click(); 0")
            await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選")
            await c.js("document.querySelectorAll('#hand .cand')[0].click(); 0")
            await shot.confirm_pick(c)
            await _until(c,
                         "document.querySelectorAll('#you-page .card').length === 2"
                         " && !!document.querySelector('#hand .cand')",
                         "第二回合的選牌畫面")
            # 卡圖是後到的，等它們都進 DOM 再量
            await _until(c,
                         "[...document.querySelectorAll('#you-page .card, #hand .cand .card')]"
                         ".every((e) => e.querySelector('.artwrap'))",
                         "場上與候選的卡圖")
            out["board"] = json.loads(await c.js(BOARD))

        # 2) 牌組編輯器、挑卡視窗、卡片詳情
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=7) as c:
            await c.js("document.getElementById('new-deck-btn').click(); 0")
            await _until(c, "!document.getElementById('builder').classList.contains('hidden')",
                         "牌組編輯器")
            # 第一組放一對 L/R：兩種鏡像版面都要量到
            await c.js('(() => { draft.pages[0] = ["01-001L", "01-002R"];'
                       " renderSlots(); runValidate(); })()")
            await c.js('showCardDetail(CARDS["01-003L"]); 0')
            await c.js("document.querySelector('#builder .bd-cell').click(); 0")
            # 挑卡視窗一次列出上百張卡，圖是一張一張到的——等前十張到齊就夠，
            # 再等下去只是把測試拖慢；沒載完的那些 probe 會回 loaded:false 自己略過。
            await _until(c,
                         "[...document.querySelectorAll('#builder .bd-cell .card')]"
                         ".every((e) => e.querySelector('.artwrap'))"
                         " && document.querySelectorAll('#picker-list .artwrap').length >= 10"
                         " && !!document.querySelector('#detail-img .artwrap')",
                         "編輯器、挑卡視窗與卡片詳情的卡圖")
            out["shelf"] = json.loads(await c.js(SHELF))
        return out

    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


def _loaded(rows):
    return [r for r in rows if r.get("loaded")]


# ---------- 不該印的地方 ----------

def test_the_field_prints_no_per_card_attack(seen):
    """場上的卡 SHALL 只遮掉卡圖印的攻擊力、不補印
    （`battle-ui`〈卡圖上的攻擊力以實際值覆蓋顯示〉）。
    """
    rows = _loaded(seen["board"]["field"])
    assert rows, "場上一張載完圖的卡都沒有，這條測試什麼都沒驗到"
    for r in rows:
        assert r["over"], f"場上的 {r['number']} 卡圖上沒有遮罩"
        assert r["num"] is None, f"場上的 {r['number']} 卡圖上印了 {r['num']['text']!r}"
        assert not r["stray"], f"場上的 {r['number']} 留下了備援數字"


def test_the_candidates_print_no_per_card_attack(seen):
    """候選區同上——那裡畫的是該組的合計，不是單張。"""
    rows = _loaded(seen["board"]["hand"])
    assert rows, "候選區一張載完圖的卡都沒有，這條測試什麼都沒驗到"
    for r in rows:
        assert r["over"], f"候選的 {r['number']} 卡圖上沒有遮罩"
        assert r["num"] is None, f"候選的 {r['number']} 卡圖上印了 {r['num']['text']!r}"
        assert not r["stray"], f"候選的 {r['number']} 留下了備援數字"


# ---------- 該印的地方 ----------

@pytest.mark.parametrize("where", ["builder", "picker"])
def test_looking_at_one_card_at_a_time_shows_its_attack(seen, where):
    """牌組編輯器與挑卡視窗 SHALL 在卡圖上印出該卡的實際攻擊力（含金色化的 +1）。"""
    rows = _loaded(seen["shelf"][where])
    assert rows, f"{where} 一張載完圖的卡都沒有，這條測試什麼都沒驗到"
    for r in rows:
        assert r["num"], f"{where} 的 {r['number']} 卡圖上沒有印攻擊力"
        want = EFFECTIVE_ATK[r["number"]]
        assert r["num"]["text"] == str(want), (
            f"{where} 的 {r['number']} 印的是 {r['num']['text']}，"
            f"卡面 {_CARDS[r['number']]['atk']} ＋金色化 {GOLDEN_ATK_BONUS} 應為 {want}")


def test_the_card_detail_shows_the_attack_on_the_art(seen):
    """卡片詳情同上，而且與它自己 meta 行的數字是同一個值。"""
    r = seen["shelf"]["detail"]
    assert r and r.get("loaded"), "卡片詳情的卡圖沒載起來"
    assert r["num"], "卡片詳情的卡圖上沒有印攻擊力"
    assert r["num"]["text"] == str(EFFECTIVE_ATK["01-003L"])


@pytest.mark.parametrize("where", ["builder", "picker", "detail"])
def test_the_lightning_behind_the_number_is_drawn_back_in(seen, where):
    """補印的那一格 SHALL 同時補回卡面印在數字底下的那道閃電。

    那道閃電是卡面的一部分，而遮罩只蓋住數字那一格——它的左下尖端露在遮罩之外，
    現在就看得見。不補畫，數字底下那一截就憑空消失，接在一段斷掉的黃色上。
    """
    rows = seen["shelf"][where]
    rows = _loaded(rows if isinstance(rows, list) else [rows])
    assert rows, f"{where} 一張載完圖的卡都沒有，這條測試什麼都沒驗到"
    missing = [r["number"] for r in rows if not r["bolt"]]
    assert not missing, f"{where} 這幾張的攻擊力底下沒有閃電：{missing[:5]}"


def test_the_printed_attack_is_as_big_as_the_card_prints_it(seen):
    """字級 SHALL 照卡面的比例，而不是縮成一個角落的小字。

    原卡的數字高度約佔卡高 15%（即遮罩那一格的全高）。這裡不比絕對像素——卡在不同
    地方有不同寬度——比的是字級對卡圖寬度的比例，所以換卡寬不會讓這條失效。
    """
    rows = _loaded(seen["shelf"]["builder"])
    assert rows, "編輯器一張載完圖的卡都沒有，這條測試什麼都沒驗到"
    for r in rows:
        span = r["over"]["r"] - r["over"]["l"]          # 遮罩寬 = 卡圖寬的 29%
        cardw = span / 0.29
        ratio = r["num"]["fontPx"] / cardw
        assert 0.20 <= ratio <= 0.32, (
            f"{r['number']} 的字級是卡圖寬的 {ratio:.3f}，"
            f"照卡面量應在 0.20~0.32 之間（目前設定 0.26）")


@pytest.mark.parametrize("where", ["builder", "picker", "detail"])
def test_the_printed_attack_sits_where_the_card_printed_it(seen, where):
    """印出來的數字 SHALL 貼齊卡片外緣、落在遮罩那一格的高度內——卡面就是這樣印的。

    L 卡與 R 卡的版面是鏡像的（`battle-ui`〈卡圖經正規化為統一版面〉），所以這裡不比
    座標，比的是關係：數字的**外側**邊緣與遮罩的外側邊緣對齊，遮罩換邊，數字自動跟著換。
    內側不設限——兩位數照卡面會略微越過這一格的內緣。
    """
    rows = seen["shelf"][where]
    rows = _loaded(rows if isinstance(rows, list) else [rows])
    assert rows, f"{where} 一張載完圖的卡都沒有，這條測試什麼都沒驗到"
    sides = set()
    for r in rows:
        o, n = r["over"], r["num"]
        assert o and n, f"{where} 的 {r['number']} 少了遮罩或數字"
        span = o["r"] - o["l"]
        if r["overSide"] == "right":
            gap = o["r"] - n["r"]
        else:
            gap = n["l"] - o["l"]
        assert 0 <= gap <= span * 0.12, (
            f"{where} 的 {r['number']}：數字沒貼齊遮罩的外緣（差 {gap:.1f}px，"
            f"格寬 {span:.1f}px）")
        # 縱向比的是中心而不是外框：行內元素的外框是字型的 ascent+descent，比字身高，
        # 拿它比「有沒有超出遮罩」會把一段根本沒有筆畫的留白也算進去。
        high = o["b"] - o["t"]
        dy = abs((n["t"] + n["b"]) / 2 - (o["t"] + o["b"]) / 2)
        assert dy <= high * 0.15, (
            f"{where} 的 {r['number']}：數字的中心離遮罩的中心 {dy:.1f}px"
            f"（格高 {high:.1f}px）")
        sides.add(r["overSide"])
    # 鏡像的兩種版面由編輯器那一格驗：它固定是一對 L/R。挑卡視窗一次只列一邊
    # （左欄挑 L、右欄挑 R），卡片詳情一次只有一張，都湊不出兩邊。
    if where == "builder":
        assert sides == {"left", "right"}, (
            f"{where} 只量到 {sorted(sides)} 這一邊的版面，鏡像的另一邊沒驗到")
