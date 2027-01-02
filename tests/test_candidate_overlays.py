"""選擇區的合計攻擊力與標記（tidy-candidate-overlays 任務 3.2、4.3、4.4）。

這支測試問的是只有瀏覽器答得出來的事：候選那顆合計攻擊力，是不是真的與場上那顆
「同一種呈現、同一個相對位置」。

為什麼不以截圖或座標常數來驗：位置是算出來的（遮罩帶中央、兩卡交界），而算式綁著
各自的卡寬——候選 106px、場上 230px。寫死座標的測試會在改卡寬時從「紅」變成「綠得很
可疑」。所以這裡問的是關係：burst 的中心與那一組兩張卡的交界差幾個像素、與遮罩帶
中心差幾個像素，而且兩處用的是同一組節點。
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

# 一組（候選或場上）的 burst 與它那兩張卡的關係。
# 遮罩高 = 卡圖高 × 15.5%，卡圖高 = 卡圖寬 × 1.44595，卡圖寬 = 卡寬 − 左右兩道卡框。
# 這與 style.css 的算式是同一條——測試重算一次，而不是抄一個常數。
# 卡框粗細向元素問（--cbw 改了這裡就跟著改），不要寫死：原本寫死 2px／4px，
# 卡框由 2px 改成 3px 後算出來的位置差 0.78px，剛好躲在下面 ±1px 的容差裡沒被抓到。
GEOM = """
(burst, cardsRoot) => {
  if (!burst || !cardsRoot) return null;
  const cards = [...cardsRoot.querySelectorAll(".card")];
  if (cards.length !== 2) return null;
  const b = burst.getBoundingClientRect();
  const l = cards[0].getBoundingClientRect();
  const r = cards[1].getBoundingClientRect();
  const seamX = (l.right + r.left) / 2;
  const bw = parseFloat(getComputedStyle(cards[0]).borderTopWidth);
  const maskMidY = l.top + bw + (l.width - 2 * bw) * 1.44595 * 0.155 / 2;
  const shape = burst.querySelector(".atk-burst");
  if (!shape) return null;
  return {
    dx: +(((b.left + b.right) / 2) - seamX).toFixed(2),
    dy: +(((b.top + b.bottom) / 2) - maskMidY).toFixed(2),
    cardW: +l.width.toFixed(1),
    fontPx: +parseFloat(getComputedStyle(shape).fontSize).toFixed(2),
    /* 比節點時把「數字」與「增減色的 class」都抽掉：兩邊用同一個產生器畫，但顏色是
       看盤面來的，候選綠而場上沒顏色是正常的。顏色本身另有一條測試盯
       （test_battle_staging 的兩條著色測試）；這裡要確認的是**結構**同源。 */
    html: shape.outerHTML.replace(/class="atk-num[^"]*"/, 'class="atk-num"')
                         .replace(/(class="atk-num">)[^<]*/, "$1N"),
    trend: (burst.querySelector(".atk-num").className.match(/num-(?:up|down)/) || [""])[0],
    num: burst.querySelector(".atk-num").textContent,
  };
}
"""

READ = f"""
(() => {{
  const geom = {GEOM};
  const cands = [...document.querySelectorAll(".cand")].map((c, i) => Object.assign(
    {{ slot: i,
       leftovers: [...c.querySelectorAll(".cand-info, .combo, .kbd")].map((e) => e.className) }},
    geom(c.querySelector(".atk-total"), c) || {{}}));
  return JSON.stringify({{
    cands,
    field: geom(document.getElementById("atk-you"),
                document.getElementById("you-page")),
    prompt: document.querySelector(".handlabel").textContent,
    awaiting: !!(state.snapshot && state.snapshot.awaiting_you),
    // 照**視覺槽位**取伺服器給的那一組：DOM 的順序是 slotted() 排的，
    // 與 snapshot.candidates 的順序不同（候選補空位不往前遞補）。
    bySlot: (state.slotted || []).map((c) => c && {{
      atk: c.page.atk, consecutive: !!c.page.consecutive,
    }}),
  }});
}})()
"""


@pytest.fixture(scope="module")
def seen() -> dict:
    async def go():
        out = {}
        async with shot.open_app(1440, 1000, lang="zh-TW", seed=7) as c:
            await c.js("document.getElementById('start-btn').click(); 0")
            await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選")
            # 第一回合場上還是空的，所以先打一回合再讀——候選要與場上的見開き比
            await c.js("document.querySelectorAll('#hand .cand')[0].click(); 0")
            await shot.confirm_pick(c)   # 點候選只是預覽，要再確定一次才打得出去
            # 等到**畫面**回到選牌狀態為止，不只是 snapshot 的旗標：演出結束與
            # renderHand 之間有一小段時間，標題還停在「對手出牌中…」而場上正在重畫。
            await _until(c,
                         "document.querySelector('.handlabel').textContent"
                         " === I18n.t('battle.pickPrompt')"
                         " && document.querySelectorAll('#you-page .card').length === 2"
                         " && !!document.querySelector('#atk-you .atk-burst')",
                         "第二回合的選牌畫面", tries=300)
            out["board"] = json.loads(await c.js(READ))

            # 任務 3.2：真的按 2，選中的要是視覺上第二組
            want = await c.js(
                "(() => { const k = document.querySelectorAll('#hand .cand');"
                " return k[1] ? k[1].querySelector('.card').dataset.number : null; })()")
            for t in ("rawKeyDown", "keyUp"):
                await c.send("Input.dispatchKeyEvent", type=t, key="2", code="Digit2",
                             text="2" if t == "rawKeyDown" else "",
                             windowsVirtualKeyCode=50, nativeVirtualKeyCode=50)
            # 數字鍵現在是「預覽第二組」，不是「出第二組」——要確定過才看得到 .picked。
            # 測的還是同一件事：按 2 之後真的被送出去的，是視覺上的第二組。
            await shot.confirm_pick(c)
            await asyncio.sleep(0.8)
            picked = await c.js(
                "(() => { const p = document.querySelector('#hand .cand.picked');"
                " return p ? p.querySelector('.card').dataset.number : null; })()")
            out["key"] = {"want": want, "picked": picked}
        return out

    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


async def _until(c, expr: str, what: str, tries: int = 80):
    for _ in range(tries):
        if await c.js(expr) in (True, "true"):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"等不到{what}")


def test_the_candidate_total_sits_on_its_own_seam(seen):
    """候選頁的合計攻擊力 SHALL 置於該組兩卡的交界、與遮罩帶同心
    （`battle-ui`〈候選與場上的合計攻擊力長得一樣〉）。
    """
    cands = [c for c in seen["board"]["cands"] if c.get("html")]
    assert cands, "選擇區一組候選都沒有，這條測試什麼都沒驗到"
    for c in cands:
        assert abs(c["dx"]) <= 1, f"第 {c['slot'] + 1} 組的 burst 沒落在兩卡交界：橫向差 {c['dx']}px"
        assert abs(c["dy"]) <= 1, f"第 {c['slot'] + 1} 組的 burst 沒落在遮罩帶中央：縱向差 {c['dy']}px"


def test_the_candidate_and_the_field_draw_the_same_thing(seen):
    """候選與場上的合計攻擊力 SHALL 採同一種呈現方式（同上需求）。

    比的是節點本身（把數字抽掉之後的 HTML）與尺寸比例，不是看起來像不像：
    兩邊各寫一份長得像的 HTML 正是「同一個數字兩種長相」的來源。
    """
    field = seen["board"]["field"]
    cands = [c for c in seen["board"]["cands"] if c.get("html")]
    assert field and field.get("html"), "場上沒有見開き可比——這一回合沒打起來"
    vocab = {c["trend"] for c in cands} | {field["trend"]}
    assert vocab <= {"", "num-up", "num-down"}, (
        f"兩邊用到了增減色以外的 class：{sorted(vocab)}——顏色語彙要是同一套")
    for c in cands:
        assert c["html"] == field["html"], (
            f"候選與場上的節點不同：\n  候選：{c['html']}\n  場上：{field['html']}")
        assert abs(c["fontPx"] / c["cardW"] - field["fontPx"] / field["cardW"]) < 0.005, (
            f"兩邊的字級對卡寬的比例不同："
            f"候選 {c['fontPx']}/{c['cardW']}、場上 {field['fontPx']}/{field['cardW']}")
    assert field["cardW"] != cands[0]["cardW"], (
        "候選與場上的卡寬一樣大，那上面那條比例比較就什麼都沒驗到")


def test_a_consecutive_group_shows_no_badge_but_still_counts_the_bonus(seen):
    """連号組 SHALL NOT 另外顯示「連号+2」標籤，其合計攻擊力 SHALL 已包含該 +2
    （`battle-ui`〈候選組不掛連号徽章〉）。
    """
    for c in seen["board"]["cands"]:
        assert c["leftovers"] == [], f"第 {c['slot'] + 1} 組底下還留著標記：{c['leftovers']}"
    by_slot = seen["board"]["bySlot"]
    assert by_slot, "拿不到伺服器給的候選資料"
    assert [s for s in by_slot if s and s["consecutive"]], \
        "這一局沒有連号組，這條測試只驗到了一半——請換個種子"
    for c in seen["board"]["cands"]:
        want = by_slot[c["slot"]]
        assert want, f"第 {c['slot'] + 1} 槽畫面上有卡、伺服器卻沒有"
        assert c["num"] == str(want["atk"]), (
            f"第 {c['slot'] + 1} 組畫面上的合計 {c['num']} 與伺服器給的 {want['atk']} 不同"
            f"（連号：{want['consecutive']}）")


def test_the_number_keys_still_pick_the_visual_slot(seen):
    """按 2 SHALL 選中視覺上的第二組（任務 3.2：拿掉提示不等於拿掉行為）。"""
    got = seen["key"]
    assert got["want"], "選擇區沒有第二組"
    assert got["picked"] == got["want"], (
        f"按 2 選中的是 {got['picked']}，視覺上的第二組是 {got['want']}")


def test_the_prompt_says_the_shortcut_out_loud(seen):
    """選牌的鍵盤捷徑 SHALL 在畫面上有提示（`battle-ui`〈鍵盤捷徑看得到〉）。

    那個框起來的數字拿掉之後，提示只剩標題這一處。它若悄悄不見，按鍵仍然有用，
    但沒有人會知道——那正是「看起來像編號」被改掉的原因。
    """
    assert seen["board"]["awaiting"], "讀到提示時並不是玩家在選牌，這條測試讀錯了那一行"
    prompt = seen["board"]["prompt"]
    assert any(ch in prompt for ch in "123"), f"選擇區的提示沒有提到捷徑鍵：{prompt!r}"
