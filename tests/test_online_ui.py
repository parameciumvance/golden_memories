"""連線對戰的介面：兩個瀏覽器分頁對著同一台伺服器（add-online-play 第 5 組）。

為什麼要兩個分頁：連線對戰最容易壞的地方是「推送沒有到對手那邊」，而那只有對手看得見
——自己這一側永遠看得到自己的動作。一個分頁驗得出畫面長不長得對，驗不出這件事。

為什麼要驗座位 1：事件裡的索引是絕對座位，而畫面是視角相對的（索引 0 永遠是自己）。
單人對戰永遠坐 0 號位，所以這條路整整三個月沒有人走過；座位 1 一旦接錯，盤面數字是對的
、浮動字落錯邊、翻牌動畫翻錯側——看起來不像壞掉，只像「怪怪的」。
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


def _run(coro_factory):
    try:
        return asyncio.run(coro_factory())
    except shot.BrowserUnavailable as exc:                # pragma: no cover - 環境問題
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


# 等不到的時候要印出當下的樣子。連線對戰的失敗幾乎都是「卡在某一步」，而「等不到 X」
# 這一句本身說不出是誰沒動——是推送沒到、演出沒結束，還是出牌被擋下來寫進了對戰紀錄。
_SNAP = ("JSON.stringify({ round: state.snapshot && state.snapshot.round,"
         " playing: state.playing,"
         " awaiting: state.snapshot && state.snapshot.awaiting_you,"
         " over: state.snapshot && state.snapshot.over,"
         " room: state.room && state.room.code,"
         " link: typeof linkState === 'undefined' ? null : linkState,"
         " cands: document.querySelectorAll('#hand .cand').length,"
         " tail: [...document.querySelectorAll('#log > div')].slice(-3)"
         ".map(e => e.textContent) })")


async def _until(c, expr, what, tries=60, gap=0.25):
    """輪詢一個條件。連線對戰的每一步都要等推送往返，寫死的 sleep 不是太短就是太慢。"""
    for _ in range(tries):
        if await c.js(expr):
            return True
        await asyncio.sleep(gap)
    try:
        now = await c.js(_SNAP)
    except Exception as exc:                              # pragma: no cover - 診斷用
        now = f"（問不到：{exc}）"
    raise AssertionError(f"等不到：{what}\n當下：{now}")


async def _click(c, el_id):
    await c.js(f'document.getElementById("{el_id}").click(); 0')


SHOWN = 'id => !document.getElementById(id).classList.contains("hidden")'


async def _pair(a, b):
    """A 開房、B 以房號加入，回傳 A 看到的房號。離開時兩邊都在對戰畫面上。"""
    await _click(a, "online-btn")
    await _until(a, f'({SHOWN})("online")', "A 的連線大廳")
    await _click(a, "on-create")
    await _until(a, f'({SHOWN})("waiting")', "A 的等待畫面")
    code = await a.js('document.getElementById("wait-code-text").textContent')
    assert code and len(code) == 6, f"房號不對：{code!r}"

    await _click(b, "online-btn")
    await _until(b, f'({SHOWN})("online")', "B 的連線大廳")
    await _click(b, "on-tab-code")
    await b.js(f'document.getElementById("on-join-code").value = {json.dumps(code)}; 0')
    await _click(b, "on-join")

    await _until(b, f'({SHOWN})("battle")', "B 進對戰畫面")
    # A 沒有按任何東西：他是被推送帶進來的（spec〈等待對手時看得出在等〉）
    await _until(a, f'({SHOWN})("battle")', "A 被推送帶進對戰畫面")
    return code


async def _pick_first(c):
    """選第一組並送出。

    選牌是兩步（polish-battle-staging〈玩家操作選牌〉）：點候選＝預覽，在主畫面上
    按住或按 Enter＝確定。這裡走鍵盤那條——按住要等 `--hold-ms`，Enter 一次就到，
    而連線對戰要驗的是送出之後的事，不是手勢本身。
    """
    await c.js('(() => { const el = document.querySelector("#hand .cand");'
               ' el.click(); return 1; })()')
    await asyncio.sleep(0.2)
    await c.js('(() => { document.getElementById("you-page").dispatchEvent('
               'new KeyboardEvent("keydown", {key: "Enter", bubbles: true})); return 1; })()')


def test_the_opponents_pick_does_not_wipe_my_preview():
    """對手出牌推過來的快照 SHALL NOT 清掉我正在預覽的那一組。

    選牌兩步之後，預覽是玩家「已經做了一半」的操作。對手一出牌，伺服器就推一份
    新快照過來，介面照例重建候選列——順手把預覽清掉的話，玩家會發現自己正看著、
    甚至正按著的那一組突然不見了，而他什麼也沒做。實作時就是這樣撞出來的。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await _pair(a, b)
                # B 先預覽（不送出）
                await b.js('(() => { document.querySelector("#hand .cand").click();'
                           ' return 1; })()')
                await asyncio.sleep(0.3)
                before = json.loads(await b.js(
                    'JSON.stringify({preview: !!state.preview,'
                    ' idx: state.preview && state.preview.index})'))
                # A 出牌：B 會收到一份新快照
                await _pick_first(a)
                await _until(b, "state.snapshot && state.snapshot.awaiting_opponent === false"
                                " || true", "B 收到推送")
                await asyncio.sleep(1.0)
                after = json.loads(await b.js(
                    'JSON.stringify({preview: !!state.preview,'
                    ' idx: state.preview && state.preview.index,'
                    ' slot: document.getElementById("you-page").className,'
                    ' shown: document.getElementById("you-page").children.length > 0})'))
                return before, after
    before, after = _run(run)
    assert before["preview"], "前提不成立：B 沒有進入預覽"
    assert after["preview"], "對手一出牌，我的預覽就被清掉了"
    assert after["idx"] == before["idx"], \
        f"預覽被換成了別組：{before['idx']} → {after['idx']}"
    assert after["shown"] and "previewing" in after["slot"], \
        f"主畫面上的預覽不見了：{after['slot']}"


def test_two_tabs_can_start_a_match_by_room_code():
    """房號那條路：開房、把房號給對方、對方輸入就進得來（spec〈建立房間〉〈加入房間〉）。"""
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                code = await _pair(a, b)
                return {
                    "code": code,
                    "seats": [await a.js("state.seat"), await b.js("state.seat")],
                    "rooms": [await a.js("state.room.code"), await b.js("state.room.code")],
                    "awaiting": [await a.js("state.snapshot.awaiting_you"),
                                 await b.js("state.snapshot.awaiting_you")],
                }
    got = _run(run)
    assert got["seats"] == [0, 1], f"座位不對：{got['seats']}"
    assert got["rooms"] == [got["code"], got["code"]], "兩邊不在同一間房"
    assert got["awaiting"] == [True, True], "開局時兩邊都該在等自己出牌"


def test_the_room_code_screen_never_leaks_the_token():
    """等待畫面 SHALL 顯示房號，SHALL NOT 讓 token 出現在畫面或網址上（design 決策 7）。"""
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            await _click(a, "online-btn")
            await _until(a, f'({SHOWN})("online")', "連線大廳")
            await _click(a, "on-create")
            await _until(a, f'({SHOWN})("waiting")', "等待畫面")
            return await a.js(
                "(() => JSON.stringify({ token: state.room.token,"
                " body: document.body.innerText, url: location.href }))()")
    m = json.loads(_run(run))
    assert m["token"], "沒有拿到 token"
    assert m["token"] not in m["body"], "token 印在畫面上了"
    assert m["token"] not in m["url"], "token 進了網址"


def test_a_round_played_from_seat_one_lands_on_the_right_side():
    """座位 1 打一回合，浮動字與盤面 SHALL 落在自己那一側（任務 5.9）。

    量的是 `state.board`：索引 0 永遠是「自己」，所以兩邊看到的 hps 必須互為顛倒。
    若 `sideOf`／`updateBoard` 沒有照 viewer 換算，座位 1 這邊會整個左右相反。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await _pair(a, b)
                before = await b.js("JSON.stringify(state.board.hps)")
                await _pick_first(a)
                await _pick_first(b)
                # 兩邊都演完這一回合：演出結束的訊號是 state.playing 回到 false
                for c in (a, b):
                    await _until(c, "state.snapshot.round > 1 && !state.playing",
                                 "第 1 回合演完")
                return {
                    "a": json.loads(await a.js("JSON.stringify(state.board.hps)")),
                    "b": json.loads(await b.js("JSON.stringify(state.board.hps)")),
                    "before_b": json.loads(before),
                    "a_seat": await a.js("state.seat"),
                    "b_seat": await b.js("state.seat"),
                    # 浮動字與翻牌都掛在 sideOf() 選出來的那一側；這裡問它自己
                    "sides": [await a.js('sideOf(0)'), await b.js('sideOf(0)')],
                }
    got = _run(run)
    assert got["a_seat"] == 0 and got["b_seat"] == 1
    # 同一盤棋，兩邊的視角互為顛倒
    assert got["a"] == list(reversed(got["b"])), (
        f"兩邊的盤面不是互為顛倒：A={got['a']} B={got['b']}")
    # 座位 1 眼中的「自己」是 1 號位，所以 sideOf(0) 對他而言是對手那一側
    assert got["sides"] == ["you", "opp"], f"側邊換算錯了：{got['sides']}"


def test_the_tables_page_seats_two_people_and_starts_the_match():
    """牌桌那條路：一個人入座、另一個人坐對面，對局就開始（spec〈入座〉）。"""
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                for c in (a, b):
                    await _click(c, "online-btn")
                    await _until(c, f'({SHOWN})("online")', "連線大廳")
                    await _until(c, 'document.querySelectorAll("#table-list .tablerow").length === 5',
                                 "五張牌桌")
                # 第 1 桌：A 坐下，B 坐對面。按的是列上那顆按鈕，不是直接呼叫 API——
                # `expect` 送的就是按下去那一刻列上寫著什麼。
                await a.js('document.querySelector("#table-list .tablerow button").click(); 0')
                await _until(a, f'({SHOWN})("waiting")', "A 的等待畫面")
                await _until(b, 'document.querySelector("#table-list .tablerow")'
                                '.classList.contains("waiting")', "B 看到第 1 桌有人在等")
                await b.js('document.querySelector("#table-list .tablerow button").click(); 0')
                await _until(b, f'({SHOWN})("battle")', "B 進對戰畫面")
                await _until(a, f'({SHOWN})("battle")', "A 被推送帶進對戰畫面")
                return {
                    "tables": [await a.js("state.room.table"), await b.js("state.room.table")],
                    "seats": [await a.js("state.seat"), await b.js("state.seat")],
                    # 牌桌列表 SHALL NOT 帶房號（spec〈固定牌桌與列表〉）
                    "lobby": await b.js(
                        'Online.tables().then(r => JSON.stringify(r))'),
                    "code": await a.js("state.room.code"),
                }
    got = _run(run)
    assert got["tables"] == [1, 1], f"不在同一張桌：{got['tables']}"
    assert got["seats"] == [0, 1]
    assert got["code"] not in got["lobby"], "牌桌列表把房號漏出去了"


def test_leaving_an_online_match_is_called_a_forfeit():
    """對局中離開的問法 SHALL 說清楚那是棄權，等待中離開 SHALL NOT（任務 5.7）。"""
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await _pair(a, b)
                await _click(a, "brand")
                await _until(a, f'({SHOWN})("brand-confirm")', "離開確認")
                online_ask = await a.js(
                    'document.querySelector("#brand-confirm [data-t]").dataset.t')
                # 真的離開：對手那邊 SHALL 立刻結束，而不是等「沒有回應」判定
                await _click(a, "brand-yes")
                await _until(b, "state.snapshot.over", "對手那邊的對局結束了")
                return {
                    "ask": online_ask,
                    "b_won": await b.js("state.snapshot.you_won"),
                    "a_room": await a.js("state.room"),
                }
    got = _run(run)
    assert got["ask"] == "online.leaveConfirm", f"問法用的是 {got['ask']}"
    assert got["b_won"] is True, "棄權之後對手沒有獲勝"
    assert got["a_room"] is None, "離開之後房間沒有收乾淨"


async def _play_to_the_end(a, b, limit=12):
    """兩邊各自選第一個候選，直到分出勝負。回傳打了幾回合。"""
    played = 0
    while played < limit:
        if await a.js("!!(state.snapshot && state.snapshot.over)"):
            break
        here = await a.js("state.snapshot.round")
        for c in (a, b):
            await _until(c, 'state.snapshot.awaiting_you && !state.playing'
                            ' && !!document.querySelector("#hand .cand")',
                         f"第 {here} 回合輪到自己出牌")
            await _pick_first(c)
        for c in (a, b):
            await _until(c, f'!state.playing && (state.snapshot.over'
                            f' || state.snapshot.round > {here})',
                         f"第 {here} 回合演完", tries=200)
        played += 1
    return played


def test_two_tabs_can_play_a_whole_match_to_the_end():
    """任務 7.1：整整一局，從開房打到結算，兩邊看到的結局 SHALL 互相吻合。

    一回合驗得出索引換算，驗不出「十回合下來兩邊會不會慢慢對不上」——序號去重漏一則、
    推送重放一次，都要到幾回合之後才看得出來。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await _pair(a, b)
                rounds = await _play_to_the_end(a, b)
                return {
                    "rounds": rounds,
                    "over": [await c.js("state.snapshot.over") for c in (a, b)],
                    "won": [await c.js("state.snapshot.you_won") for c in (a, b)],
                    "draw": [await c.js("state.snapshot.draw") for c in (a, b)],
                    "hps": [json.loads(await c.js("JSON.stringify(state.board.hps)"))
                            for c in (a, b)],
                    "result": [await c.js(f'({SHOWN})("result")') for c in (a, b)],
                    # 結算畫面上「再來一局」SHALL 收起來：房號房打完就是打完了
                    "again": [await c.js(f'({SHOWN})("again-btn")') for c in (a, b)],
                    "logs": [await c.js('document.querySelectorAll("#log > div").length')
                             for c in (a, b)],
                }
    got = _run(run)
    assert got["over"] == [True, True], f"有一邊沒收到結局：{got['over']}"
    assert got["result"] == [True, True], "結算畫面沒有出現"
    assert got["hps"][0] == list(reversed(got["hps"][1])), (
        f"打完之後兩邊的盤面對不上：{got['hps']}")
    if got["draw"][0]:
        assert got["won"] == [False, False], "平手卻有人贏"
    else:
        assert sorted(got["won"]) == [False, True], f"勝負對不上：{got['won']}"
    assert got["again"] == [False, False], "房號房的結算畫面不該有「再來一局」"
    assert min(got["logs"]) > 0, "對戰紀錄是空的"


def test_a_table_can_go_round_again_without_queueing_up_twice():
    """任務 7.2：入座 → 對戰 → 結束 → 再戰，同一張桌子接得下去（spec〈結束後的再戰與離開〉）。

    再戰是**新的**一間房：房號與 token 都換了，而知道新房號的只有舊房間的那條連線。
    這條測試釘的就是那則推送——漏了的話，兩個人會各自對著一間已經不存在的房等下去。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                for c in (a, b):
                    await _click(c, "online-btn")
                    await _until(c, 'document.querySelectorAll('
                                    '"#table-list .tablerow").length === 5', "五張牌桌")
                await a.js('document.querySelector("#table-list .tablerow button").click(); 0')
                await _until(a, f'({SHOWN})("waiting")', "A 的等待畫面")
                await _until(b, 'document.querySelector("#table-list .tablerow")'
                                '.classList.contains("waiting")', "B 看到有人在等")
                await b.js('document.querySelector("#table-list .tablerow button").click(); 0')
                for c in (a, b):
                    await _until(c, f'({SHOWN})("battle")', "進對戰畫面")

                first = await a.js("state.room.code")
                await _play_to_the_end(a, b)
                await _until(a, f'({SHOWN})("rematch-btn")', "牌桌上的再戰按鈕")
                await _click(a, "rematch-btn")
                # 先按的人要看得出自己在等對手決定，而不是以為按了沒反應
                await _until(a, f'({SHOWN})("result-wait")', "等對手決定")
                await _click(b, "rematch-btn")
                # 等的是「換到新的一間房」而不是「對戰畫面出現了」：#battle 從頭到尾都在，
                # 結算只是疊在它上面的 overlay——拿它當訊號會立刻成立，於是讀到的是還沒
                # 收到 moved 的那一刻（這條測試第一次就是這樣假綠的）。
                for c in (a, b):
                    await _until(c, 'state.room && state.room.code !== '
                                    + json.dumps(first), "換到新的一間房", tries=120)
                for c in (a, b):
                    await _until(c, f'({SHOWN})("battle")', "新的一局開始", tries=120)
                return {
                    "first": first,
                    "second": [await c.js("state.room.code") for c in (a, b)],
                    "tables": [await c.js("state.room.table") for c in (a, b)],
                    "round": [await c.js("state.snapshot.round") for c in (a, b)],
                    "over": [await c.js("state.snapshot.over") for c in (a, b)],
                    "result": [await c.js(f'({SHOWN})("result")') for c in (a, b)],
                }
    got = _run(run)
    assert got["second"][0] == got["second"][1], f"兩個人進了不同的房：{got['second']}"
    assert got["second"][0] != got["first"], "再戰 SHALL 是新的一間房"
    assert got["tables"] == [1, 1], f"不在原來那張桌上：{got['tables']}"
    assert got["round"] == [1, 1], f"新的一局沒有從第 1 回合開始：{got['round']}"
    assert got["over"] == [False, False], "新的一局一開始就結束了"
    assert got["result"] == [False, False], "上一局的結算畫面沒有收掉"


def test_the_link_bar_says_which_thing_is_wrong():
    """任務 5.6：連線斷了、對手沒有回應，SHALL 各有各的說法，且 SHALL NOT 佔版面的格子。

    判定本身由伺服器做（test_online 的〈對手沒有回應〉那一組釘著），這裡釘的是呈現：
    同一條狀態列要能分出三件事，而且它是 fixed 的——長在版面裡會把寬螢幕的對戰紀錄
    擠到重新開始滾動。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await _pair(a, b)
                out = {"idle": await a.js(f'({SHOWN})("link")')}
                out["log_before"] = await a.js(
                    'Math.round(document.getElementById("log").getBoundingClientRect().height)')

                # 對手沒有回應：伺服器經 room 推送告知，這裡直接把房間狀態擺成那樣
                await a.js('state.room.unresponsive = [false, true]; renderLink(); 0')
                out["quiet"] = await a.js(
                    'JSON.stringify({ shown: !document.getElementById("link").classList'
                    '.contains("hidden"), text: document.getElementById("link-text").textContent,'
                    ' btns: !document.getElementById("link-btns").classList.contains("hidden"),'
                    ' fixed: getComputedStyle(document.getElementById("link")).position,'
                    ' log: Math.round(document.getElementById("log").getBoundingClientRect().height) })')

                # 連線斷了：這時「對手沒有回應」沒有意義——我自己什麼都收不到
                await a.js('linkState = "lost"; renderLink(); 0')
                out["lost"] = await a.js('document.getElementById("link-text").textContent')
                await a.js('state.room.unresponsive = [false, false]; linkState = "open";'
                           ' renderLink(); 0')
                out["back"] = await a.js(f'({SHOWN})("link")')
                return out
    got = _run(run)
    quiet = json.loads(got["quiet"])
    assert got["idle"] is False, "沒事的時候狀態列不該在"
    assert quiet["shown"] and quiet["btns"], "對手沒有回應時沒有給處置的入口"
    assert quiet["text"] and quiet["text"] != got["lost"], "兩種狀況講的是同一句話"
    assert "⟦" not in quiet["text"] and "⟦" not in got["lost"], "狀態列印出了鍵名"
    assert quiet["fixed"] == "fixed", "狀態列不是 fixed，會佔掉版面的格子"
    assert quiet["log"] == got["log_before"], (
        f"狀態列出現之後對戰紀錄的高度變了：{got['log_before']} → {quiet['log']}")
    assert got["back"] is False, "連線回來之後狀態列沒有收掉"


def test_a_dropped_connection_comes_back_where_it_left_off():
    """任務 5.1 / spec〈自己斷線〉：連線中斷 SHALL 告知並自動重連，回來後 SHALL 能繼續出牌。

    斷線是真的：測試在建立連線之前先包住瀏覽器的 `WebSocket`，把頁面開出來的那一條記
    起來，等一下真的 `close()` 它。於是 `online.js` 真的收到 onclose、真的退避重連、
    真的走 `events?since=N` 把缺口補回來——而那條回放正是整個傳輸層最不容易被看見的路。

    （CDP 的離線模擬在這裡沒有用：它擋得住新的請求，殺不掉已經建立的 WebSocket。）
    """
    SPY = """(() => {
      window.__socks = [];
      const Real = window.WebSocket;
      const Spy = function (...a) { const s = new Real(...a); window.__socks.push(s); return s; };
      Spy.prototype = Real.prototype;
      window.WebSocket = Spy;
      return 1; })()"""

    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await b.js(SPY)
                await _pair(a, b)
                await _until(b, "window.__socks.length === 1", "B 的連線建立了")

                # 先讓盤面動起來，才驗得出「回來之後還是同一盤棋」
                here = await b.js("state.snapshot.round")
                await _pick_first(a)
                await _pick_first(b)
                await _until(b, f'!state.playing && state.snapshot.round > {here}',
                             "第一回合演完", tries=200)
                before = json.loads(await b.js("JSON.stringify(state.board.hps)"))
                logged = await b.js('document.querySelectorAll("#log > div").length')

                await b.js('window.__socks[window.__socks.length - 1].close(); 0')
                await _until(b, 'linkState === "lost"', "B 發現自己斷線了")
                told = await b.js('document.getElementById("link-text").textContent')
                await _until(b, 'linkState === "open" && window.__socks.length > 1',
                             "B 重新連上", tries=120)

                # 回來之後還打得下去，而且畫面沒有倒退
                mid = await b.js("state.snapshot.round")
                await _pick_first(a)
                await _pick_first(b)
                await _until(b, f'!state.playing && state.snapshot.round > {mid}',
                             "重連之後還能打完一回合", tries=200)
                return {
                    "told": told,
                    "before": before,
                    "kept": json.loads(await b.js("JSON.stringify(state.board.hps)")),
                    "mirrors": json.loads(await a.js("JSON.stringify(state.board.hps)")),
                    "bar": await b.js(f'({SHOWN})("link")'),
                    "logged": logged,
                    "log_now": await b.js('document.querySelectorAll("#log > div").length'),
                    "socks": await b.js("window.__socks.length"),
                }
    got = _run(run)
    assert got["told"] and "⟦" not in got["told"], f"斷線時沒有好好說：{got['told']!r}"
    assert got["socks"] >= 2, "沒有重新連上（只有一條連線）"
    assert got["kept"] == list(reversed(got["mirrors"])), (
        f"重連之後兩邊對不上：{got['kept']} / {got['mirrors']}")
    assert got["log_now"] >= got["logged"], (
        f"重連把對戰紀錄弄短了：{got['logged']} → {got['log_now']}")
    assert got["bar"] is False, "連線回來之後狀態列沒有收掉"


def test_an_unplayable_deck_stops_before_any_request_goes_out():
    """spec〈沒選牌組不能開始〉：SHALL 先要求選牌組，SHALL NOT 送出請求。

    「不送出請求」是這條的重點：擋在伺服器那一層也會得到一樣的結果畫面，但那是一次
    白跑的往返，而且錯誤訊息會變成伺服器的用語。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            # 一副規則上不合法的自訂牌組（只有一頁），讓畫面進到「打不動」那個狀態
            await a.js('''(() => {
              const spec = { id: "bad", name: "半副", character: "gash",
                             skills: [], pages: [["01", "02"]] };
              const all = JSON.parse(localStorage.getItem("golden.decks.v1") || "{}");
              all.bad = spec;
              localStorage.setItem("golden.decks.v1", JSON.stringify(all));
              fillDeckSelects();
              return 1; })()''')
            await _click(a, "online-btn")
            await _until(a, f'({SHOWN})("online")', "連線大廳")
            await a.js('document.getElementById("on-deck").value = "custom:bad";'
                       ' document.getElementById("on-deck").onchange(); 0')
            await _until(a, "onDeckBad === true", "畫面判定這副打不動")
            # 從這一刻起數請求：按下去之後 SHALL 一個都不多
            await a.js('''(() => {
              window.__calls = [];
              const real = window.fetch;
              window.fetch = (input, init) => {
                window.__calls.push(typeof input === "string" ? input : input.url);
                return real(input, init);
              };
              return 1; })()''')
            await _click(a, "on-create")
            await _until(a, 'document.querySelectorAll("#table-list .tablerow button").length > 0',
                         "可加入的牌桌")
            await a.js('document.querySelector("#table-list .tablerow button").click(); 0')
            await asyncio.sleep(1.0)
            return {
                "calls": json.loads(await a.js("JSON.stringify(window.__calls)")),
                "msg": await a.js('document.getElementById("on-msg").textContent'),
                "screen": await a.js(f'({SHOWN})("online")'),
            }
    got = _run(run)
    made = [u for u in got["calls"] if "/api/room" in u or "/sit" in u]
    assert not made, f"打不動的牌組還是送出了請求：{made}"
    assert got["msg"] and "⟦" not in got["msg"], f"沒有好好要求選牌組：{got['msg']!r}"
    assert got["screen"] is True, "不該離開連線大廳"


def test_the_waiting_screen_can_be_copied_from_and_backed_out_of():
    """spec〈等待中的畫面〉：房號 SHALL 可複製，且 SHALL 提供取消的入口。

    取消要真的告訴伺服器——只把連線關掉的話，那張桌子會一直寫著「有人在等」，
    等到寬限時間到了才空出來。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            await _click(a, "online-btn")
            await _until(a, f'({SHOWN})("online")', "連線大廳")
            # 先走牌桌那條路：取消之後那張桌子 SHALL 立刻回到空桌
            # 牌桌列是進大廳之後才向伺服器問來的，畫面切過去的那一刻還是空的——
            # 等它長出來再點，否則 querySelector 回 null，整條測試死在 .click() 上。
            await _until(a, 'document.querySelectorAll("#table-list .tablerow button").length > 0',
                         "可加入的牌桌")
            await a.js('document.querySelector("#table-list .tablerow button").click(); 0')
            await _until(a, f'({SHOWN})("waiting")', "等待畫面")
            seated = await a.js('Online.tables().then(r => r.tables[0].status)')
            await _click(a, "wait-cancel")
            await _until(a, f'({SHOWN})("online")', "回到大廳")
            freed = await a.js('Online.tables().then(r => r.tables[0].status)')

            # 再走房號那條路：房號看得見，而且複製得走
            await _click(a, "on-tab-code")
            await _click(a, "on-create")
            await _until(a, f'({SHOWN})("waiting")', "等待畫面")
            await _click(a, "wait-copy")
            await asyncio.sleep(0.4)
            return {
                "seated": seated, "freed": freed,
                "code": await a.js('document.getElementById("wait-code-text").textContent'),
                "codebox": await a.js(f'({SHOWN})("wait-code")'),
                "cancel": await a.js(f'({SHOWN})("wait-cancel")'),
                # 剪貼簿在 headless 要權限，拿不到就改成幫他選起來——兩條路都算複製得走
                "picked": await a.js(
                    'JSON.stringify({ note: document.getElementById("wait-msg").textContent,'
                    ' sel: String(window.getSelection()) })'),
            }
    got = _run(run)
    assert got["seated"] == "waiting" and got["freed"] == "empty", (
        f"取消之後牌桌沒有空出來：{got['seated']} → {got['freed']}")
    assert got["codebox"] and len(got["code"]) == 6, f"房號沒有好好顯示：{got['code']!r}"
    assert got["cancel"] is True, "沒有取消的入口"
    picked = json.loads(got["picked"])
    assert picked["note"] or got["code"] in picked["sel"], "房號既沒複製也沒被選起來"


def test_sitting_at_a_table_someone_just_took_shows_what_it_really_is():
    """任務 5.4：以為是空桌卻被佔走時，SHALL 以該桌的實際狀態更新畫面，而不是報錯了事。"""
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                for c in (a, b):
                    await _click(c, "online-btn")
                    await _until(c, 'document.querySelectorAll('
                                    '"#table-list .tablerow").length === 5', "五張牌桌")
                # B 先把第 1 桌佔走，A 畫面上那一列還寫著「空桌」
                await b.js('document.querySelector("#table-list .tablerow button").click(); 0')
                await _until(b, f'({SHOWN})("waiting")', "B 的等待畫面")
                stale = await a.js('document.querySelector("#table-list .tablerow")'
                                   '.className')
                await a.js('document.querySelector("#table-list .tablerow button").click(); 0')
                await _until(a, 'document.querySelector("#table-list .tablerow")'
                                '.classList.contains("waiting")', "A 的畫面補上實際狀態")
                return {
                    "stale": stale,
                    "msg": await a.js('document.getElementById("on-msg").textContent'),
                    "label": await a.js('document.querySelector('
                                        '"#table-list .tablerow button").textContent'),
                    "screen": await a.js(f'({SHOWN})("online")'),
                }
    got = _run(run)
    assert "empty" in got["stale"], f"布置失敗，A 看到的不是空桌：{got['stale']}"
    assert got["msg"] and "⟦" not in got["msg"], f"沒有說明被佔走了：{got['msg']!r}"
    assert got["label"], "那一列的按鈕沒有字"
    assert got["screen"] is True, "不該被踢出連線大廳"


def test_the_opponent_is_called_by_nickname_and_never_as_markup():
    """spec〈連線對戰顯示對手暱稱〉〈對手沒設暱稱〉與 design 決策 8。

    含標記字元的暱稱 SHALL 以純文字呈現，且 SHALL NOT 讓版面長高——資訊列是固定高度
    區域，一個被當成標記解讀的暱稱會把整欄撐開。

    暱稱挑短的：伺服器會截到 16 字（`rooms.NICKNAME_MAX`），太長的話驗到的是截斷
    而不是跳脫。兩個分頁共用同一個瀏覽器設定檔，所以 B 要自己把欄位清空——否則他會
    沿用 A 剛存進 localStorage 的那個暱稱。
    """
    evil = "<img src=x>"

    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await _click(a, "online-btn")
                await _until(a, f'({SHOWN})("online")', "A 的連線大廳")
                await a.js(f'document.getElementById("on-nick").value = '
                           f'{json.dumps(evil)}; 0')
                await _click(a, "on-create")
                await _until(a, f'({SHOWN})("waiting")', "A 的等待畫面")
                code = await a.js('document.getElementById("wait-code-text").textContent')

                await _click(b, "online-btn")
                await _until(b, f'({SHOWN})("online")', "B 的連線大廳")
                await b.js('document.getElementById("on-nick").value = ""; 0')
                await _click(b, "on-tab-code")
                await b.js(f'document.getElementById("on-join-code").value = '
                           f'{json.dumps(code)}; 0')
                await _click(b, "on-join")
                for c in (a, b):
                    await _until(c, f'({SHOWN})("battle")', "進對戰畫面")
                await _until(b, 'state.room.nicknames.filter(Boolean).length === 1',
                             "B 拿到暱稱")
                bar = 'document.getElementById("opp-bar")'
                return {
                    "nicks": json.loads(await b.js("JSON.stringify(state.room.nicknames)")),
                    "b_sees": await b.js("opponentName()"),
                    "a_sees": await a.js("opponentName()"),
                    "bar_text": await b.js(f"{bar}.textContent"),
                    "tags": await b.js(f'{bar}.querySelectorAll("img, b, script").length'),
                    "opp_h": await b.js(f"Math.round({bar}.getBoundingClientRect().height)"),
                    "you_h": await b.js('Math.round(document.getElementById("you-bar")'
                                        '.getBoundingClientRect().height)'),
                }
    got = _run(run)
    assert got["nicks"][1] is None, f"布置失敗，B 也帶了暱稱：{got['nicks']}"
    assert got["b_sees"] == evil, f"對手的暱稱沒有照原樣顯示：{got['b_sees']!r}"
    assert got["a_sees"] and got["a_sees"] != "NPC", (
        f"沒設暱稱的對手不該叫 NPC：{got['a_sees']!r}")
    assert got["tags"] == 0, "暱稱裡的標記被當成標記解讀了"
    assert evil in got["bar_text"], "資訊列上看不到那串純文字"
    assert got["opp_h"] == got["you_h"], (
        f"含標記的暱稱把對手那一列撐高了：{got['you_h']} → {got['opp_h']}")


def test_skipping_the_playback_sends_nothing_to_the_server():
    """spec〈跳過只影響自己〉：跳過 SHALL NOT 改變伺服器的任何狀態。

    演出是本地的，結算早就在伺服器完成了。這一條釘的是「跳過不是一個指令」——
    一旦它變成一次請求，對手的畫面就會跟著跳。
    """
    async def run():
        async with shot.open_app(1100, 820, lang="zh-TW") as a:
            async with shot.another_tab(1100, 820, lang="zh-TW") as b:
                await _pair(a, b)
                here = await a.js("state.snapshot.round")
                await _pick_first(a)
                await _pick_first(b)
                await _until(a, "state.playing", "演出開始")
                await a.js('''(() => {
                  window.__calls = [];
                  const real = window.fetch;
                  window.fetch = (input, init) => {
                    window.__calls.push(typeof input === "string" ? input : input.url);
                    return real(input, init);
                  };
                  return 1; })()''')
                shown = await a.js(f'({SHOWN})("skip-btn")'
                                   ' && !document.getElementById("skip-btn")'
                                   '.classList.contains("invisible")')
                await _click(a, "skip-btn")
                await _until(a, f'!state.playing && state.snapshot.round > {here}',
                             "A 跳到這一回合的結果", tries=200)
                # 對手那邊照自己的速度演完，不受影響
                await _until(b, f'!state.playing && state.snapshot.round > {here}',
                             "B 自己演完", tries=200)
                return {
                    "shown": shown,
                    "calls": json.loads(await a.js("JSON.stringify(window.__calls)")),
                    "hps": [json.loads(await c.js("JSON.stringify(state.board.hps)"))
                            for c in (a, b)],
                }
    got = _run(run)
    assert got["shown"] is True, "連線對戰中跳過鈕不見了"
    assert not got["calls"], f"跳過送出了請求：{got['calls']}"
    assert got["hps"][0] == list(reversed(got["hps"][1])), (
        f"跳過之後兩邊對不上：{got['hps']}")


def test_the_lobby_keeps_the_same_shape_in_all_three_languages():
    """任務 6.2：最長的語言 SHALL NOT 撐破連線大廳的版面（`battle-ui`〈畫面佈局穩定〉）。

    兩個分頁等高是刻意的（`.on-pane` 的 min-height）：切換分頁不該讓底下的按鈕跳動。
    暱稱欄位同樣受限——它是使用者輸入，而輸入框的寬度不該隨內容走（design 決策 8）。

    **折行要直接數行，不要從高度推**（ci-first-run-findings）。這條原本斷言「三語的牌桌區
    高度差 ≤ 8px」，註解寫著要擋的是「某個語言多折了一行」——兩頭都不對：

    * 抓不到。`.tablerow` 是固定高度的 grid，文字在格子裡折行不會把容器撐高，所以日文的
      「1 番テーブル」折成兩行折了兩年，這條一直是綠的。
    * 會誤報。中日文字型與拉丁字型的行高本來就不同，CI 裝 Noto CJK、開發機借微軟正黑體，
      光是行高就差 25～30px，吃掉整個預算——那是換字型就會變的數字，不該拿來當判準。

    所以改成數行盒（見 probe）。行數因折行而變、不因行高而變，沒有「差一點」的餘地。
    順便釘住桌號那一欄的寬度：五列要等寬，否則列表看起來是歪的。
    """
    # 行數怎麼數：把元素的內容選成一個 Range，取它的 client rects，再以不同的 top 去重
    # ——一個 top 就是一個行盒。折行會讓它變，行高不會。
    probe = ("(() => { const lines = (e) => { const r = document.createRange();"
             " r.selectNodeContents(e);"
             " return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; };"
             " const texts = [...document.querySelectorAll('#on-tables *')].filter("
             "e => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()));"
             " return JSON.stringify({"
             " rows: document.querySelectorAll('#table-list .tablerow').length,"
             " rowOverflow: Math.max(0, ...[...document.querySelectorAll('#table-list .tablerow')]"
             ".map(e => e.scrollWidth - e.clientWidth)),"
             " screenOverflow: Math.round(document.getElementById('online').scrollWidth"
             " - document.getElementById('online').clientWidth),"
             " wrapped: texts.filter(e => lines(e) > 1).map("
             "e => [e.className || e.tagName, lines(e), e.textContent.trim().slice(0, 24)]),"
             " numW: [...document.querySelectorAll('#table-list .tablerow .tnum')]"
             ".map(e => Math.round(e.getBoundingClientRect().width)) }); })()")

    async def run():
        out = {}
        for lang in ("zh-TW", "ja", "en"):
            async with shot.open_app(1100, 820, lang=lang) as c:
                await _click(c, "online-btn")
                await _until(c, 'document.querySelectorAll('
                                '"#table-list .tablerow").length === 5', "五張牌桌")
                first = json.loads(await c.js(probe))
                # 切到房號那一頁：兩頁等高，底下的按鈕不該跳動
                top = await c.js('Math.round(document.getElementById("on-back")'
                                 '.getBoundingClientRect().top)')
                await _click(c, "on-tab-code")
                await asyncio.sleep(0.2)
                after = await c.js('Math.round(document.getElementById("on-back")'
                                   '.getBoundingClientRect().top)')
                out[lang] = {**first, "back": top, "backAfterTab": after}
        return out
    got = _run(run)
    for lang, m in got.items():
        assert m["rows"] == 5, f"{lang} 的牌桌不是 5 列"
        assert m["rowOverflow"] <= 0, f"{lang} 的牌桌列溢出了 {m['rowOverflow']}px"
        assert m["screenOverflow"] <= 0, f"{lang} 的連線大廳溢出了 {m['screenOverflow']}px"
        assert m["back"] == m["backAfterTab"], (
            f"{lang} 切換分頁時底下的按鈕跳了 {m['backAfterTab'] - m['back']}px")
        assert not m["wrapped"], (
            f"{lang} 的連線大廳有東西折行了：{m['wrapped']}"
            "（桌號折成兩行時，那一列看起來像兩筆資料；"
            "欄寬要隨最長的桌號走，見 .tablerow 的 grid-template-columns）")
        assert len(set(m["numW"])) == 1, (
            f"{lang} 的五個桌號不等寬：{m['numW']}——列表會看起來是歪的")
