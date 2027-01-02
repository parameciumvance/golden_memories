"""介面在伺服器重啟後說得出對局為何不見（announce-server-restart）。

為什麼要用瀏覽器：判斷在前端，而且要**重抓** `/api/meta` 才算數——讀啟動時快取的那份
`META` 永遠比對相等，等於沒做。只有讓真的頁面跑一次，才驗得到它發的是新的請求。

三條分支都要測：boot id 變了說重啟、沒變說原話、meta 抓不到也說原話（不猜）。
第三條是最容易漏的：伺服器正在重啟時那一趟本來就會失敗。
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

# 一個長得像伺服器回應的 match_not_found 錯誤，照 api() 組出來的形狀
_FAKE_ERR = ('(() => { const e = new Error("match_not_found");'
             ' e.issue = {code: "match_not_found", values: {match_id: "nope"}};'
             ' return e; })()')


def _run(body):
    async def go():
        async with shot.open_app(1100, 820, lang="zh-TW", seed=7) as c:
            return await body(c)
    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


async def _start(c):
    await c.js("document.getElementById('start-btn').click(); 0")
    await asyncio.sleep(1.4)


def test_the_boot_id_is_recorded_when_a_match_starts():
    """開局時 SHALL 記下當時的 boot id（沒記就什麼都分辨不出來）。"""
    async def body(c):
        before = await c.js("String(bootAtStart)")
        await _start(c)
        return json.loads(await c.js(
            'JSON.stringify({before: String(%s), after: String(bootAtStart),'
            ' meta: String(META && META.boot_id)})' % json.dumps(before)))
    got = _run(body)
    assert got["before"] == "null", f"開局前就有值了：{got['before']}"
    assert got["after"] != "null" and got["after"] == got["meta"], (
        f"開局後記下的是 {got['after']}，而 META.boot_id 是 {got['meta']}")


def test_a_restarted_server_is_named_as_the_reason():
    """boot id 變了 SHALL 說是伺服器更新過，SHALL NOT 只說找不到這局對戰。"""
    async def body(c):
        await _start(c)
        # 裝成開局時連到的是另一個行程
        await c.js('bootAtStart = "0000000000000000"; 0')
        return json.loads(await c.js(
            'matchGoneText(%s).then(s => JSON.stringify({'
            ' got: s, restart: I18n.t("battle.serverRestarted"),'
            ' plain: reasonText({code: "match_not_found", values: {}})}))' % _FAKE_ERR))
    got = _run(body)
    assert got["got"] == got["restart"], f"說的是 {got['got']!r}，預期重啟的說法"
    assert got["got"] != got["plain"]


def test_an_unchanged_server_keeps_the_plain_wording():
    """伺服器沒換過 SHALL 沿用原本的說法，SHALL NOT 謊稱重啟過。"""
    async def body(c):
        await _start(c)
        return json.loads(await c.js(
            'matchGoneText(%s).then(s => JSON.stringify({'
            ' got: s, restart: I18n.t("battle.serverRestarted"),'
            ' plain: reasonText({code: "match_not_found", values: {match_id: "nope"}})}))' % _FAKE_ERR))
    got = _run(body)
    assert got["got"] == got["plain"], f"說的是 {got['got']!r}，預期原本的說法"
    assert got["got"] != got["restart"], "伺服器沒重啟卻說重啟了"


def test_an_unreachable_server_is_not_guessed_about():
    """問不到 `/api/meta` 時 SHALL 退回原本的說法——謊稱重啟與謊稱沒重啟一樣糟。"""
    async def body(c):
        await _start(c)
        await c.js('bootAtStart = "0000000000000000"; 0')
        # 伺服器正在重啟的情形：那一趟 /api/meta 也失敗
        await c.js('window.fetch = () => Promise.reject(new Error("down")); 0')
        return json.loads(await c.js(
            'matchGoneText(%s).then(s => JSON.stringify({'
            ' got: s, restart: I18n.t("battle.serverRestarted"),'
            ' plain: reasonText({code: "match_not_found", values: {match_id: "nope"}})}))' % _FAKE_ERR))
    got = _run(body)
    assert got["got"] == got["plain"], (
        f"meta 抓不到卻說 {got['got']!r}——boot id 沒比對成功就不該下結論")
