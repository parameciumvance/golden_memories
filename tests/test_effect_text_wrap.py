"""卡面效果文的折行與截斷標示（wrap-set-condition 任務 3.1、3.3、4.1、4.2）。

這支測試問的是只有瀏覽器答得出來的事：一段文字在那個寬度的那一格裡，**排完之後**
是不是放得下。離屏量不準——`.eff` 的高度來自卡片的縱向彈性分配，離屏的卡片沒有被
任何東西限制高度，效果區會自由長高，於是永遠「放得下」。

所以做法是把卡池裡每一張卡的效果文，輪流塞進**真版面裡**的一張場上卡與一張候選卡，
每塞一張量一次。卡圖、卡寬、卡片高度都維持真值；插圖高度只跟卡寬有關
（`max-height: (--cw - 4px) * 0.80`），所以換卡不影響版面。

不寫死像素：行高、兩行上限、格子高度都在量測當下從 DOM 讀出來再比。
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

# 逐卡把效果文塞進真版面裡的一張卡，量它排完之後的樣子。
# 回傳的每一列都是「這張卡在這個寬度下」的事實，不含任何常數。
SWEEP = """
(where) => {
  const card = document.querySelector(where);
  if (!card) return null;
  const eff = card.querySelector(".eff");
  // 同一段文字再排一份不受高度限制的，當作「全文排出來長什麼樣」的對照。
  // 不能拿卡片資料的原字串來比：效果文裡的關鍵詞會被換成圖示，圖示的 <title>
  // 也算進 textContent，兩邊本來就不會一樣。要比就得走同一條渲染管線。
  const loose = document.createElement("div");
  loose.style.cssText = "position:absolute;left:-9999px;top:0;width:999px";
  document.body.appendChild(loose);
  const lh = parseFloat(getComputedStyle(eff).lineHeight);
  // 「被截斷」要兩個方向都看。只看縱向的話，把 white-space: nowrap 加回去
  // （也就是這次要修掉的那個寫法）會量不出來——它是橫向切的，高度一點都不會超。
  const overY = (el) => el.scrollHeight > el.clientHeight + 1;
  const overX = (el) => el.scrollWidth > el.clientWidth + 1;
  const rows = [];
  for (const num of Object.keys(CARDS)) {
    const c = CARDS[num];
    eff.textContent = "";
    const lines = effectLines(c);
    lines.forEach((line, i) => {
      const d = document.createElement("div");
      d.className = i === 0 ? "eff-do" : "eff-cond";
      fillEffect(d, line);
      eff.appendChild(d);
    });
    markClipped(card);
    loose.textContent = "";
    for (const line of lines) {
      const d = document.createElement("div");
      fillEffect(d, line);
      loose.appendChild(d);
    }
    const doEl = eff.querySelector(".eff-do");
    const cond = eff.querySelector(".eff-cond");
    const clamp = doEl ? getComputedStyle(doEl).webkitLineClamp : null;
    rows.push({
      n: num,
      set: !!cond,
      full: loose.textContent.trim(),
      // 排完之後這一格的事實
      box: eff.clientHeight,
      lh,
      clamp,
      children: eff.children.length,
      // 各段「要多高才放得完」與「實際拿到多高」
      doWant: doEl ? doEl.scrollHeight : 0,
      doGot: doEl ? doEl.clientHeight : 0,
      condWant: cond ? cond.scrollHeight : 0,
      condGot: cond ? cond.clientHeight : 0,
      // 縱向：淡出標記看的就是這個。橫向：折行之後不該再發生，發生就是被切了。
      condCut: cond ? overY(cond) : false,
      condCutSideways: cond ? overX(cond) : false,
      effCut: overY(eff),
      effCutSideways: overX(eff),
      // markClipped() 掛上去的標記
      effMarked: eff.classList.contains("clipped"),
      condMarked: cond ? cond.classList.contains("clipped") : false,
      shown: eff.textContent,
      cardH: card.getBoundingClientRect().height,
      effH: eff.getBoundingClientRect().height,
      cardW: card.getBoundingClientRect().width,
    });
  }
  loose.remove();
  return JSON.stringify(rows);
}
"""


# 量兩種視窗：寬螢幕（場上 230px／候選 132px）與窄視窗（190px／110px）。
# 一種不夠——中文在寬螢幕下一張都沒被截斷，只量那一種的話「有沒有標記」等於沒驗到。
# 兩種視窗，各自連同「場上那張卡應該有多寬」一起寫出來。寬度是這支測試的題目本身：
# narrow 要的是窄卡那一檔（120px），折行最緊，也最容易截斷。
#
# narrow 沿用 611px——同一個視窗、同一個 190px 卡寬，量的還是原來那件事。
# 變的是那裡的候選：`fit-battle-on-phone` 之後，620px 以下的候選是只有插圖的縮圖，
# 沒有名稱列、效果框與卡號列（`battle-ui`〈窄螢幕的候選以縮圖呈現〉明寫卡面相關要求
# 不適用於縮圖）。所以 narrow 只掃場上那張卡，不掃候選——那裡沒有卡面可量，
# 不是測試壞了。掃哪些位置寫在 WHERE 裡，由視窗寬度決定。
#
# 寬度一起斷言：這支測試的題目就是「那個寬度下的折行」，量錯寬度等於沒測。
# （611px 的場上卡是 190px，不是 120px——`.field { --cw: 120px }` 之外還有一條
# `@media (max-width: 620px)` 在管它。下次再有人動 `--cw`，會紅在這裡。）
WINDOWS = {"wide": (1440, 1000, "zh-TW", 230), "narrow": (611, 1500, "ja", 190)}

_FIELD = ("field", "#you-page .cardrow .card[data-number]")
_CAND = ("cand", ".cand .cardrow .card[data-number]")


@pytest.fixture(scope="module")
def swept() -> dict:
    """在真版面裡掃過卡池：場上一張、候選一張（窄視窗的候選是縮圖，沒有卡面可掃）。"""

    async def one(w, h, lang, want_cw):
        out = {}
        async with shot.open_app(w, h, lang=lang, seed=7) as c:
            await c.js("document.getElementById('start-btn').click(); 0")
            await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選")
            await c.js("document.querySelectorAll('#hand .cand')[0].click(); 0")
            await shot.confirm_pick(c)   # 點候選只是預覽，要再確定一次才打得出去
            await _until(c,
                         "document.querySelector('.handlabel').textContent"
                         " === I18n.t('battle.pickPrompt')"
                         " && document.querySelectorAll('#you-page .card').length === 2",
                         "第二回合的選牌畫面", tries=300)
            phone = await c.js('matchMedia("(max-width: 620px)").matches')
            for where, sel in ([_FIELD] if phone else [_FIELD, _CAND]):
                raw = await c.js(f"({SWEEP})({json.dumps(sel)})")
                assert raw, f"版面上找不到{where}的卡（{sel}）"
                out[where] = json.loads(raw)
            got_cw = int(out["field"][0]["cardW"])
            assert got_cw == want_cw, (
                f"{w}x{h} 的卡寬是 {got_cw}px，不是這一檔要測的 {want_cw}px"
                "——版面改過了，這支測試現在測的不是它要測的那個寬度")
            # 任務 2.3：被截斷的那張卡，詳情裡要看得到全文。
            # 「被截斷」含三種：整格溢出、條件句溢出、「做什麼」被夾在兩行上。
            # 窄視窗沒掃候選，就拿場上那張——詳情要驗的是「全文到得了」，不挑位置。
            from_where = "cand" if "cand" in out else "field"
            cut = next((r["n"] for r in out[from_where]
                        if r["condCut"] or r["effCut"] or r["doWant"] > r["doGot"] + 1), None)
            assert cut, f"{lang} {w}px 的{from_where}卡一張被截斷的都沒有，詳情那條測試會無事可驗"
            await c.js(f"showCardDetail(CARDS[{json.dumps(cut)}]); 0")
            out["detail"] = {
                "number": cut,
                "shown": await c.js("document.getElementById('detail-eff').textContent"),
                "want": next(r["full"] for r in out[from_where] if r["n"] == cut),
            }
        return out

    async def go():
        return {name: await one(*args) for name, args in WINDOWS.items()}

    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


def _rows(swept, where):
    """兩種視窗的同一個位置攤平成一串，每一列自帶寬度，訊息裡報得出來。"""
    out = []
    for win, got in swept.items():
        for r in got.get(where, ()):       # 窄視窗的候選是縮圖，沒有這一份
            out.append(dict(r, win=win))
    return out


def _wins(swept, where):
    """掃過這個位置的視窗。窄視窗的候選是縮圖，沒有卡面可掃，不該被當成「量到 0 張」。"""
    return [win for win, got in swept.items() if where in got]


async def _until(c, expr: str, what: str, tries: int = 80):
    for _ in range(tries):
        if await c.js(expr) in (True, "true"):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"等不到{what}")


def _sets(rows):
    return [r for r in rows if r["set"]]


def _where(r):
    return f"{r['win']} {r['n']}（{int(r['cardW'])}px）"


def test_a_condition_is_not_cut_while_the_box_still_has_room(swept):
    """效果區還有空行時，條件句 SHALL NOT 被截斷
    （`battle-ui`〈卡面效果文先用滿可用空間才截斷〉／還有空行就不截斷）。

    「還有空行」＝「做什麼」（最多兩行）加上條件句整段的自然高度，仍收得進這一格。
    """
    bad = []
    for where in ("field", "cand"):
        for r in _sets(_rows(swept, where)):
            room = min(r["doWant"], 2 * r["lh"]) + r["condWant"]
            # −1 是給次像素留的餘裕，而且是往「不算有空間」的方向讓：兩段的
            # scrollHeight 各自取整，加起來最多差一個像素，剛好差一兩個像素放不下的
            # 不能算成「還有空行」（實測 110px 的 01-125R 要 56px、格子 55px）。
            if room <= r["box"] - 1 and (r["condCut"] or r["condCutSideways"]):
                bad.append(f"{where} {_where(r)}："
                           f"要 {room:.0f}px、格子 {r['box']}px，卻被切了")
    assert not bad, "效果區還有空行卻把條件句切掉：\n" + "\n".join(bad)


def test_nothing_is_cut_sideways(swept):
    """效果文 SHALL 以折行容納剩餘空間，SHALL NOT 橫向切掉
    （`battle-ui`〈卡面效果文先用滿可用空間才截斷〉）。

    這條是上一條的對價。上一條只量得出縱向的溢出，而這次要修掉的舊寫法
    （`white-space: nowrap` ＋ `text-overflow: ellipsis`）是**橫向**把字切掉的——
    高度一個像素都不會超，只看縱向等於什麼都沒守。
    """
    bad = [f"{where} {_where(r)}"
           for where in ("field", "cand")
           for r in _rows(swept, where)
           if r["condCutSideways"] or r["effCutSideways"]]
    assert not bad, "效果文被橫向切掉了（該折行才對）：\n" + "\n".join(bad)


def test_a_condition_always_keeps_a_line(swept):
    """「做什麼」佔滿上限時，條件句 SHALL 仍至少取得一行
    （`battle-ui`〈卡面效果文先用滿可用空間才截斷〉／條件句保得住一行）。
    """
    crowded = []
    for where in ("field", "cand"):
        for r in _sets(_rows(swept, where)):
            if r["doGot"] >= 2 * r["lh"] - 1:
                crowded.append((where, r))
    assert crowded, "沒有任何一張卡的「做什麼」佔到兩行，這條測試什麼都沒驗到"
    for where, r in crowded:
        assert r["condGot"] >= r["lh"] - 1, (
            f"{where} {_where(r)} 的「做什麼」佔了 {r['doGot']}px，"
            f"條件句只剩 {r['condGot']}px，不到一行（{r['lh']}px）")


def test_only_a_cut_card_is_marked(swept):
    """溢出時 SHALL 有截斷標記、未溢出時 SHALL NOT 有
    （`battle-ui`〈卡面效果文先用滿可用空間才截斷〉／空間真的不夠時截斷並標示）。
    """
    wrong, marked, clean = [], [], []
    for where in ("field", "cand"):
        for r in _rows(swept, where):
            if r["effCut"] != r["effMarked"]:
                wrong.append(f"{where} {_where(r)}：整格溢出={r['effCut']} 標記={r['effMarked']}")
            if r["set"] and r["condCut"] != r["condMarked"]:
                wrong.append(f"{where} {_where(r)}："
                             f"條件句溢出={r['condCut']} 標記={r['condMarked']}")
            (marked if r["effMarked"] or r["condMarked"] else clean).append(r)
    assert not wrong, "截斷標記與實際溢出對不上：\n" + "\n".join(wrong)
    assert marked, "一張被截斷的卡都沒量到，「有標記」那半邊沒驗到"
    assert clean, "沒有一張卡是完整的，「沒標記」那半邊沒驗到"


def test_a_plain_card_still_flows(swept):
    """非 SET 卡的呈現 SHALL NOT 受這次改動影響（wrap-set-condition 決策 3）。

    非 SET 卡的效果區只有一段、不夾行數、整段流動排版——180 張裡有 157 張是這一類，
    它們今天是對的，所以要有東西釘著。
    """
    for where in ("field", "cand"):
        rows = _rows(swept, where)
        for win in _wins(swept, where):
            plain = [r for r in rows if not r["set"] and r["win"] == win]
            assert len(plain) == 157, (
                f"{win} 的 {where} 量到 {len(plain)} 張非 SET 卡，卡池有 157 張")
        for r in rows:
            if r["set"]:
                continue
            assert r["children"] == 1, f"{where} {_where(r)} 的效果區有 {r['children']} 段"
            assert r["clamp"] in (None, "none"), (
                f"{where} {_where(r)} 的效果文被夾在 {r['clamp']} 行上，"
                f"非 SET 卡不該有行數上限")
            if not r["effCut"]:
                assert r["shown"].strip() == r["full"], (
                    f"{where} {_where(r)} 放得下卻沒有完整顯示：\n"
                    f"卡面：{r['shown']!r}\n全文：{r['full']!r}")


def test_the_text_never_changes_the_card_height(swept):
    """效果區與卡片的高度 SHALL NOT 因文字長短或折行而改變
    （`battle-ui`〈卡面效果文先用滿可用空間才截斷〉／效果文的長短不改變卡片高度）。
    """
    for win, got in swept.items():
        for where in ("field", "cand"):
            if where not in got:           # 窄視窗的候選是縮圖
                continue
            for key in ("cardH", "effH"):
                seen = {round(r[key], 1) for r in got[where]}
                assert len(seen) == 1, (
                    f"{win} 的 {where} {key} 隨著卡片換了文字就變了：{sorted(seen)}")


def test_the_full_text_is_still_in_the_card_detail(swept):
    """被截斷的卡，完整效果文 SHALL 仍可於卡片詳情取得（`battle-ui`〈卡片詳情〉）。"""
    for win, got in swept.items():
        d = got["detail"]
        assert d["want"], f"{win} 的 {d['number']} 沒有效果文，這條測試什麼都沒驗到"
        # 詳情的 SET 卡會在開頭多一個 SET 圖示（圖示的 <title> 也算進 textContent），
        # 換行位置也與卡面不同，所以比的是「全文整段都在裡面」。
        squeeze = lambda t: "".join(t.split())
        assert squeeze(d["want"]) in squeeze(d["shown"]), (
            f"{win} 的 {d['number']} 詳情沒有完整效果文：\n"
            f"詳情：{d['shown']!r}\n應含：{d['want']!r}")
