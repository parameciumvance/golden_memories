"""文字選取只開在逐字閱讀的地方（polish-phone-controls）。

為什麼要用瀏覽器：`user-select` 是繼承來的，白名單能不能蓋過 `body` 上的全域關閉，
要讓瀏覽器自己算一次串接才知道。判準寫成「這裡的文字是拿來讀的，還是拿來按的」——
散文與原文（卡片詳情、規則說明、對戰紀錄）選得起來；卡面、資訊列、候選列選不起來。

關閉的那一側斷言**樣式值**而不是實際選不選得到：`battle-ui`〈文字選取只開在逐字閱讀的
地方〉要求的就是「以樣式達成，SHALL NOT 逐個事件處理器 preventDefault」，樣式值正是
那條規則本身。開放的那一側則真的選一次並讀回字串——白名單沒蓋過去的話，那裡會是空的。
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

# 操作面：這些地方的文字是拿來按的，長按要留給手勢
_OPERATING = ["body", "#you-page .card", "#you-bar", "#hand .cand", "#roundinfo"]

_STYLES = """
(() => {
  const out = {};
  for (const sel of %s) {
    const e = document.querySelector(sel);
    out[sel] = e ? getComputedStyle(e).userSelect : null;
  }
  return JSON.stringify(out);
})()
"""

# 真的選一次。removeAllRanges 是必要的：殘留的選取會讓 toString 讀到上一次的東西。
_SELECT = """
(() => {
  const e = document.querySelector(%s);
  if (!e) return JSON.stringify({missing: true});
  const s = getSelection();
  s.removeAllRanges();
  const r = document.createRange();
  r.selectNodeContents(e);
  s.addRange(r);
  const got = s.toString().trim();
  return JSON.stringify({us: getComputedStyle(e).userSelect,
                         len: got.length, sample: got.slice(0, 30)});
})()
"""


async def _play_a_round(c):
    await c.js("document.getElementById('start-btn').click(); 0")
    await asyncio.sleep(1.4)
    got = await c.js("(() => { const c = document.querySelectorAll('#hand .cand');"
                     " if (!c.length) return 'no-cand'; c[0].click(); return 'ok'; })()")
    assert got == "ok", f"沒有候選可選：{got}"
    assert await shot.confirm_pick(c), "按住確定沒生效"
    async with asyncio.timeout(30):
        while await c.js('!!document.querySelector("#hand.busy")'):
            await asyncio.sleep(0.1)
    await asyncio.sleep(0.5)


def _run(body, w=390, h=844):
    async def go():
        async with shot.open_app(w, h, lang="zh-TW", seed=7) as c:
            return await body(c)
    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


def test_the_operating_surface_cannot_be_selected():
    """對戰畫面上拿來按的文字 SHALL NOT 可選取（長按要留給手勢）。"""
    async def body(c):
        await _play_a_round(c)
        return json.loads(await c.js(_STYLES % json.dumps(_OPERATING)))
    got = _run(body)

    missing = [s for s, v in got.items() if v is None]
    assert not missing, f"量不到這些元素，選擇器過時了？{missing}"
    bad = {s: v for s, v in got.items() if v != "none"}
    assert not bad, (
        f"這些地方的文字還選得起來：{bad}——觸控裝置上長按它們會跳出選取把手，"
        f"把開卡片詳情／按住確定的手勢吃掉")


def test_the_reading_surfaces_can_still_be_selected():
    """卡片詳情、規則說明、對戰紀錄的文字 SHALL 選得起來，可供複製。"""
    async def body(c):
        await _play_a_round(c)
        out = {}
        # 卡片詳情：走介面自己的入口（候選卡的 contextmenu），不直接呼叫內部函式
        await c.js('(() => { const k = document.querySelector("#hand .cand .card");'
                   ' k.dispatchEvent(new MouseEvent("contextmenu", {bubbles: true, cancelable: true}));'
                   ' return 1; })()')
        await asyncio.sleep(0.4)
        out["卡片詳情"] = json.loads(await c.js(_SELECT % json.dumps("#detail-eff")))
        await c.js('document.getElementById("detail-close").click(); 0')
        # 對戰紀錄：剛打完一回合，裡面有條目。直式手機上它是收起來的面板，
        # 要先按 ≡ 展開——沒渲染出來的文字，getSelection().toString() 讀不到。
        await c.js('document.getElementById("log-btn").click(); 0')
        await asyncio.sleep(0.4)
        out["對戰紀錄"] = json.loads(await c.js(_SELECT % json.dumps(".log")))
        # 傷害的推導過程：從紀錄裡的傷害數字點開（`battle-ui`〈傷害值可展開查看計算過程〉）
        opened = await c.js('(() => { const d = document.querySelector(".log .logdmg");'
                            ' if (!d) return "no-dmg"; d.click(); return "ok"; })()')
        assert opened == "ok", "這一回合的紀錄裡沒有可展開的傷害值，測試的前提變了"
        await asyncio.sleep(0.4)
        out["傷害推導"] = json.loads(await c.js(_SELECT % json.dumps("#dmg-rows")))
        await c.js('document.getElementById("dmg-close").click(); 0')
        await c.js('document.getElementById("log-close").click(); 0')
        # 規則說明：內文是首次開啟才抓的，要等
        await c.js('document.getElementById("rules-top").click(); 0')
        async with asyncio.timeout(15):
            while not await c.js('(() => { const e = document.getElementById("rules-body");'
                                 ' return !!e && e.innerText.trim().length > 50; })()'):
                await asyncio.sleep(0.2)
        out["規則說明"] = json.loads(await c.js(_SELECT % json.dumps(".rules-body")))
        return out
    got = _run(body)

    for where, r in got.items():
        assert not r.get("missing"), f"{where} 量不到元素，選擇器過時了？"
        assert r["us"] == "text", f"{where} 的 user-select 是 {r['us']}，白名單沒蓋過全域關閉"
        assert r["len"] > 0, f"{where} 選不到任何字（樣式是 {r['us']}，但選取是空的）"


def test_a_long_press_on_a_candidate_opens_the_card_detail():
    """候選卡的長按 SHALL 照常開出卡片詳情，SHALL NOT 被選取把手攔走。

    觸控裝置上的長按送到頁面時就是 `contextmenu`，所以測的是這個事件。真正會把它吃掉的
    是選取把手，而那在 headless 裡重現不了——擋住它的是候選列的 `user-select: none`，
    由 `test_the_operating_surface_cannot_be_selected` 釘住。這一條釘的是另一半：
    手勢本身的路徑沒有因為那條樣式而斷掉。
    """
    async def body(c):
        await _play_a_round(c)
        before = await c.js('document.getElementById("card-detail").classList.contains("hidden")')
        await c.js('(() => { const k = document.querySelector("#hand .cand .card");'
                   ' if (!k) return "no-cand";'
                   ' k.dispatchEvent(new MouseEvent("contextmenu", {bubbles: true, cancelable: true}));'
                   ' return "ok"; })()')
        await asyncio.sleep(0.4)
        return json.loads(await c.js("""
          JSON.stringify({
            open: !document.getElementById("card-detail").classList.contains("hidden"),
            name: document.getElementById("detail-name").innerText.trim(),
          })
        """)) | {"wasHidden": before}
    got = _run(body)
    assert got["wasHidden"], "測試開始時卡片詳情就已經開著，這一條證明不了什麼"
    assert got["open"], "長按候選卡沒有開出卡片詳情"
    assert got["name"], "卡片詳情開了，但沒有卡名——開到的是空的面板"


def test_inputs_stay_editable():
    """輸入欄位 SHALL NOT 因全域關閉而失去選取與編輯的能力。"""
    async def body(c):
        # 牌組管理畫面有改名用的輸入欄；開始畫面上先開牌組編輯器
        await c.js('document.getElementById("edit-deck-btn")?.click()'
                   ' ?? document.querySelector("[data-t=\\"start.editDeck\\"]")?.click(); 0')
        await asyncio.sleep(0.8)
        return json.loads(await c.js("""
          (() => {
            const e = document.querySelector("input[type=text], input:not([type]), textarea");
            if (!e) return JSON.stringify({missing: true});
            return JSON.stringify({tag: e.tagName, us: getComputedStyle(e).userSelect});
          })()
        """))
    got = _run(body)
    assert not got.get("missing"), "畫面上找不到任何輸入欄位，測試的前提變了"
    assert got["us"] == "text", f"{got['tag']} 的 user-select 是 {got['us']}，會不能選字編輯"


def test_copy_fallbacks_that_select_text_still_work():
    """以選取當退路的複製 SHALL NOT 因全域關閉而失效。

    `copyRoomCode()` 與牌組短碼在 `navigator.clipboard` 拿不到時（非 https、使用者拒絕）
    都改成**幫玩家把文字選起來**。全域關閉選取會讓那條退路選到空字串，那段文字在那種
    環境下就完全複製不走——全套測試是在 `test_online_ui.py` 紅掉才抓到這件事的。
    """
    async def body(c):
        return json.loads(await c.js("""
          (() => {
            const us = s => { const e = document.querySelector(s);
              return e ? getComputedStyle(e).userSelect : null; };
            return JSON.stringify({"牌組短碼": us(".codebox"), "連線房號": us(".roomcode code")});
          })()
        """))
    got = _run(body)
    for where, v in got.items():
        assert v is not None, f"{where} 量不到元素，選擇器過時了？"
        assert v == "all", (
            f"{where} 的 user-select 是 {v}——剪貼簿拿不到時那段文字會完全複製不走")
