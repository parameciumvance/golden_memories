"""連線對戰：房間、牌桌、推送與回放（add-online-play）。

這個檔案裡的測試大多要同時持有兩個 token。同時出牌的規則本來就只在「兩邊都到齊」時
才成立，單一連線的測試驗不到那一半——design 的風險那節點名這是最容易被省掉、也最不該
省的部分。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from golden.api import rooms, tables
from golden.api.app import _matches, app
from golden.engine.deck import load_deck

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_rooms():
    """每條測試從空的房間表開始。房間不持久化，清空沒有副作用。"""
    tables.reset()
    rooms.clear()
    yield
    tables.reset()
    rooms.clear()


def _deck(name="gash"):
    return load_deck(name)


# ---------- 1.1 房間的骨架與身分 ----------

def test_a_room_seats_two_people_each_with_their_own_token():
    """建房者是座位 0，加入者是座位 1，各自的 token 只認得自己那個座位。"""
    room = rooms.create(_deck("gash"), nickname="阿賢")
    assert room.status == rooms.WAITING
    assert room.game is None, "對局 SHALL NOT 在對手加入前開始"

    t0 = room.seats[0].token
    seat1 = rooms.join(room, _deck("tio"), nickname="小美")

    assert seat1 == 1
    t1 = room.seats[1].token
    assert t0 != t1
    assert room.seat_of(t0) == 0
    assert room.seat_of(t1) == 1
    assert room.seat_of("not-a-token") is None
    assert room.status == rooms.PLAYING
    assert room.game is not None, "雙方到齊 SHALL 開局"


def test_rooms_are_a_separate_table_from_single_player_matches():
    """房間不碰 `app._matches`。

    這一條看起來像在測試一件顯而易見的事，但它釘住的是 design 決策 1：單人對局的
    `match_id` 同時是房號也是身分，那條捷徑 SHALL NOT 從後門回到房間這一層。兩張表
    合併的那一天，這條會先紅。
    """
    before = dict(_matches)
    room = rooms.create(_deck())
    rooms.join(room, _deck("tio"))
    assert dict(_matches) == before
    assert room.code not in _matches


def test_a_full_room_refuses_a_third_person():
    room = rooms.create(_deck())
    rooms.join(room, _deck("tio"))
    with pytest.raises(rooms.RoomFull):
        rooms.join(room, _deck("gash"))


def test_the_room_table_hands_back_what_it_was_given():
    room = rooms.create(_deck())
    assert rooms.get(room.code) is room
    assert rooms.get("ZZZZZZ") is None
    rooms.delete(room.code)
    assert rooms.get(room.code) is None


def test_reading_a_room_restarts_its_lifetime_but_peeking_does_not():
    """`get` 續命、`peek` 不續命。

    回收與線上人數要掃全表，若那條路也續命，閒置的房間就永遠不會過期——
    掃描本身會把每一間房救活。
    """
    room = rooms.create(_deck())
    room.seen -= 100.0
    stale = room.seen

    assert rooms.peek(room.code) is room
    assert room.seen == stale, "peek SHALL NOT 重新起算"

    rooms.get(room.code)
    assert room.seen > stale, "get SHALL 重新起算"


# ---------- 1.2 房號與 token ----------

def test_room_codes_avoid_the_characters_people_mishear():
    """房號是要用講的：0/O、1/I/L 不能同時在字母表裡。"""
    for c in "01OIL":
        assert c not in rooms.ROOM_CODE_ALPHABET, f"{c} 會被聽錯或看錯"

    codes = [rooms.new_room_code() for _ in range(1000)]
    assert all(len(c) == rooms.ROOM_CODE_LENGTH for c in codes)
    assert set("".join(codes)) <= set(rooms.ROOM_CODE_ALPHABET)
    # 31^6 約 8.9 億，1000 個抽樣撞到的機率可忽略；真撞上就是亂數源壞了。
    assert len(set(codes)) == len(codes)


def test_tokens_are_much_longer_than_room_codes():
    """猜中房號只能加入一間還缺人的房；猜中 token 是冒名出手。兩者的強度不該一樣。"""
    tokens = [rooms.new_token() for _ in range(100)]
    assert len(set(tokens)) == len(tokens)
    assert all(len(t) > rooms.ROOM_CODE_LENGTH * 3 for t in tokens)


# ---------- 1.3 暱稱的清理 ----------

def test_a_nickname_is_kept_as_given_when_it_is_already_clean():
    room = rooms.create(_deck(), nickname="阿賢")
    assert room.seats[0].nickname == "阿賢"


def test_a_blank_nickname_counts_as_unset():
    """清理後為空 SHALL 視為未設，由呈現層回退到當前語言的預設稱呼。"""
    for raw in ("", "   ", "\t\n", "\u200b\u200b"):
        assert rooms.clean_nickname(raw) is None, f"{raw!r} 應視為未設"
    assert rooms.clean_nickname(None) is None


def test_an_overlong_nickname_is_truncated_rather_than_rejected():
    """過長 SHALL 截斷而非拒絕——為了一個長名字擋下整個建房請求是不成比例的。"""
    long = "賢" * (rooms.NICKNAME_MAX + 50)
    cleaned = rooms.clean_nickname(long)
    assert cleaned is not None
    assert len(cleaned) == rooms.NICKNAME_MAX


def test_control_and_direction_characters_are_removed_from_nicknames():
    """不只是 \\x00-\\x1f。

    零寬字元與方向控制碼不會在原始字串裡看出來，卻能讓一個暱稱在畫面上顯示成另一個
    暱稱——那正是「對手叫什麼」這種要用來認人的欄位最不能出的事。
    """
    assert rooms.clean_nickname("阿\x00賢\x1b") == "阿賢"
    assert rooms.clean_nickname("阿\u200b賢") == "阿賢"
    assert rooms.clean_nickname("\u202eabc") == "abc"
    assert rooms.clean_nickname("   阿賢   ") == "阿賢"


# ---------- 1.4 建房端點 ----------

def test_creating_a_room_hands_back_a_code_and_waits():
    """spec〈建立房間〉：建房回房號、token 與加入連結，且對局尚未開始。"""
    r = client.post("/api/room", json={"deck": "gash", "nickname": "阿賢"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["code"]) == rooms.ROOM_CODE_LENGTH
    assert body["token"]
    assert body["code"] in body["join_url"]
    assert body["status"] == rooms.WAITING
    assert rooms.peek(body["code"]).game is None


def test_an_illegal_deck_is_refused_and_no_room_is_created():
    """牌組違規 SHALL 回 400 並 SHALL NOT 建房——半間房比沒有房更難收拾。"""
    before = len(rooms.all_rooms())
    bad = {"character": "gash", "skills": [], "pages": [["01-001L", "01-002R"]]}
    r = client.post("/api/room", json={"deck_spec": bad})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] in ("deck_load_failed", "deck_illegal")
    assert len(rooms.all_rooms()) == before


def test_the_client_cannot_choose_the_seed():
    """夾帶 seed 欄位 SHALL 被忽略。

    在單人對局指定種子是為了可重播（`battle-api`〈建立與推進對局〉）；兩個人對打時，
    能指定種子就能預知對手會抽到什麼。
    """
    code = client.post("/api/room", json={"deck": "gash", "seed": 42}).json()["code"]
    room = rooms.peek(code)
    client.post(f"/api/room/{code}/join", json={"deck": "tio"})
    assert room.game.seed != 42, "客戶端送的種子不該被採用"


# ---------- 1.5 加入端點 ----------

def _two_player_room(nick0=None, nick1=None, deck0="gash", deck1="tio"):
    """建房 + 加入，回傳 (房號, 建房者 token, 加入者 token)。"""
    a = client.post("/api/room", json={"deck": deck0, "nickname": nick0}).json()
    b = client.post(f"/api/room/{a['code']}/join",
                    json={"deck": deck1, "nickname": nick1}).json()
    return a["code"], a["token"], b["token"]


def test_the_second_player_joining_starts_the_match():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    assert room.status == rooms.PLAYING
    assert room.seat_of(t0) == 0 and room.seat_of(t1) == 1


def test_each_side_only_sees_its_own_candidates():
    """spec〈加入房間與開局〉：雙方各用自己的牌組，各自的視角只見自己的候選。"""
    code, t0, t1 = _two_player_room(deck0="gash", deck1="tio")
    room = rooms.peek(code)
    from golden.api.views import snapshot
    s0, s1 = snapshot(room.game, 0), snapshot(room.game, 1)
    cards0 = [c["page"] for c in s0["candidates"]]
    cards1 = [c["page"] for c in s1["candidates"]]
    assert cards0 and cards1
    assert cards0 != cards1, "兩副不同的牌組不該給出同一組候選"


def test_a_full_room_refuses_the_third_person_over_http():
    code, _, _ = _two_player_room()
    r = client.post(f"/api/room/{code}/join", json={"deck": "gash"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "room_full"
    assert rooms.peek(code).status == rooms.PLAYING, "房內對局不受影響"


def test_an_unknown_room_code_is_a_404():
    r = client.post("/api/room/ZZZZZZ/join", json={"deck": "gash"})
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "room_not_found"


# ---------- 2.1 出牌：先送出的人在等 ----------

def _pick(code, token, page=None, **extra):
    """替某個 token 出牌。`page` 不給時取該座位目前第一個合法候選。"""
    room = rooms.peek(code)
    seat = room.seat_of(token)
    if page is None:
        from golden.engine.engine import legal_picks
        page = legal_picks(room.game, seat)[0]
    return client.post(f"/api/room/{code}/pick", json={"page": page, **extra},
                       headers={"X-Room-Token": token})


def test_the_first_player_to_pick_is_told_to_wait():
    """spec〈出牌與推送〉：先送出的一方得到「已記錄、等待對手」，不是結算結果。"""
    code, t0, t1 = _two_player_room()
    first = _pick(code, t0)
    assert first.status_code == 200, first.text
    assert first.json()["awaiting_opponent"] is True
    assert first.json()["events"] == [], "對手還沒出牌就不該有結算事件"


def test_the_round_resolves_when_both_have_picked():
    code, t0, t1 = _two_player_room()
    _pick(code, t0)
    second = _pick(code, t1)
    body = second.json()
    assert body["awaiting_opponent"] is False
    assert body["events"], "雙方到齊 SHALL 結算"
    assert body["snapshot"]["round"] == 2


def test_the_same_seat_cannot_pick_twice_in_a_round():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    _pick(code, t0)
    recorded = room.game.picks[0]
    again = _pick(code, t0)
    assert again.status_code == 400
    assert again.json()["detail"]["code"] == "already_picked"
    assert room.game.picks[0] == recorded, "已記錄的選擇不該被改掉"


# ---------- 1.6 token 即身分 ----------

def test_a_command_claiming_someone_elses_seat_is_handled_as_the_token_says():
    """spec〈token 即身分〉：請求自報的座位一律忽略。

    座位 0 的人夾帶 `player: 1`、`seat: 1`、`actor: 1` 送出——指令 SHALL 以座位 0
    處理，座位 1 的狀態不受影響。
    """
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    r = _pick(code, t0, player=1, seat=1, actor=1)
    assert r.status_code == 200
    assert room.game.picks[0] is not None, "指令 SHALL 記在 token 自己的座位上"
    assert room.game.picks[1] is None, "對方的座位 SHALL NOT 被動到"


def test_a_forged_token_is_refused():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    r = client.post(f"/api/room/{code}/pick", json={"page": 0},
                    headers={"X-Room-Token": "forged-" + t0})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "bad_token"
    assert room.game.picks == [None, None], "對局狀態不變"


def test_knowing_the_room_code_is_not_knowing_who_you_are():
    """這是整個變更要堵的那個洞。

    單人對局的 `match_id` 同時是房號也是身分——知道 id 就能以座位 0 出手。房間這一層
    SHALL NOT 留下同樣的後門：只有房號、沒有 token 的人出不了手。
    """
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    for headers in ({}, {"X-Room-Token": ""}, {"X-Room-Token": code}):
        r = client.post(f"/api/room/{code}/pick", json={"page": 0}, headers=headers)
        assert r.status_code == 401, f"{headers} 不該被放行"
    assert room.game.picks == [None, None]


# ---------- 2.2 事件序號與單一過濾函式 ----------

def _play_round(code, t0, t1):
    """雙方各出一張，回傳結算那一次的回應。"""
    _pick(code, t0)
    return _pick(code, t1)


def test_replaying_from_the_start_gives_back_exactly_what_was_handed_out():
    """回放與推送共用同一個出口，所以逐則對得起來（spec〈斷線重連〉）。"""
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    handed = []
    for _ in range(3):
        handed += _play_round(code, t0, t1).json()["events"]

    replayed = rooms.view_events(room, room.seat_of(t1), since=0)
    assert handed == replayed
    assert [e["seq"] for e in replayed] == list(range(1, len(replayed) + 1)), "序號 SHALL 連續"


def test_replaying_from_a_point_gives_only_what_came_after():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    _play_round(code, t0, t1)
    mark = len(room.events)
    _play_round(code, t0, t1)

    tail = rooms.view_events(room, 1, since=mark)
    assert tail, "第二回合 SHALL 有事件"
    assert all(e["seq"] > mark for e in tail)
    assert rooms.view_events(room, 1, since=len(room.events)) == []


def test_the_engine_emits_no_private_event_key_today():
    """這條是 `PRIVATE_EVENT_KEYS` 的狀態燈。

    那份名單今天一個都攔不到——事件只帶公開盤面。它哪天開始真的攔到東西，這條會先紅，
    而不是等到有人在對戰中看到對手的手牌。紅了不代表名單錯，代表該去看那則新事件是不是
    真的該帶那個欄位。
    """
    from golden.api.views import PRIVATE_EVENT_KEYS
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    while room.status == rooms.PLAYING:
        _play_round(code, t0, t1)

    assert room.events, "打完一局 SHALL 有事件"
    caught = {k for e in room.events for k in e if k in PRIVATE_EVENT_KEYS}
    assert not caught, (
        f"事件開始帶這些欄位了：{sorted(caught)}。過濾擋住了，但先去看那則事件是不是"
        "真的該帶它——擋住只是不讓它外洩，不代表它該存在。")


def test_the_damage_derivation_reads_the_same_from_both_seats():
    """傷害推導 SHALL 通過視角過濾且兩邊看到的完全相同。

    推導描述的是**雙方都已開牌之後**的結算，裡面只有已公開的東西——卡號是場上那兩張、
    數值是雙方都看得到的攻擊力與盾。但「應該沒問題」不是驗證：這條實際比對兩個座位
    拿到的同一則事件，順便讓未來有人往推導裡塞了不該塞的東西時當場紅掉。
    """
    from golden.api.views import PRIVATE_EVENT_KEYS
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    while room.status == rooms.PLAYING:
        _play_round(code, t0, t1)

    seen = 0
    a = {e["seq"]: e for e in rooms.view_events(room, 0, since=0)}
    b = {e["seq"]: e for e in rooms.view_events(room, 1, since=0)}
    assert a.keys() == b.keys(), "兩個座位拿到的事件序號不同"
    for seq, ev in a.items():
        if ev["kind"] != "attack":
            continue
        seen += 1
        assert "breakdown" in ev, "推導被視角過濾吃掉了"
        assert ev["breakdown"] == b[seq]["breakdown"], f"seq {seq} 的推導兩邊不同"
        for part in ev["breakdown"]:
            leaked = set(part) & PRIVATE_EVENT_KEYS
            assert not leaked, f"推導項目帶了不該公開的欄位：{sorted(leaked)}"
    assert seen, "打完一局 SHALL 有攻擊事件"


def test_the_room_endpoints_never_reach_past_the_single_event_exit():
    """結構性檢查：房間的端點 SHALL NOT 自己去碰 `game.log` 或 `room.events`。

    事件外送只有 `rooms.view_events` 一個出口（design 決策 3）。這條讀原始碼而不是看
    行為，因為「有人另開一條路」在行為上看不出來——今天兩條路的內容一模一樣，要等到
    有人改了其中一條才會分叉，而那時候分叉的是回放那一條（斷線回來的人走的路）。

    單人對局的 `api_pick` 不在此限：它本來就直接回 `g.log[before:]`，那是 `battle-api`
    既有的契約，而且那一局只有一個人，沒有要瞞的對象。
    """
    import ast
    src = Path("src/golden/api/app.py").read_text(encoding="utf-8")
    offenders = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith("api_room"):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Attribute) and sub.attr in ("log", "events"):
                offenders.append(f"{node.name} 碰了 .{sub.attr}（第 {sub.lineno} 行）")
    assert not offenders, (
        "事件外送只能經 rooms.view_events："
        + "；".join(offenders))


# ---------- 2.3 WebSocket 與連線登記簿 ----------

def _ws(code, token, since=None):
    """開一條連線並報身分，回傳 (context manager, welcome)。"""
    cm = client.websocket_connect(f"/api/room/{code}/ws")
    ws = cm.__enter__()
    ws.send_json({"token": token})
    return cm, ws


def test_a_connection_is_welcomed_with_its_own_view():
    code, t0, t1 = _two_player_room()
    cm, ws = _ws(code, t1)
    try:
        hello = ws.receive_json()
        assert hello["type"] == "welcome"
        assert hello["seat"] == 1
        assert hello["status"] == rooms.PLAYING
        assert hello["snapshot"]["viewer"] == 1
        assert hello["next_seq"] == 1, "還沒有事件，下一個序號是 1"
    finally:
        cm.__exit__(None, None, None)


def test_a_connection_without_a_good_token_is_closed():
    code, t0, t1 = _two_player_room()
    with client.websocket_connect(f"/api/room/{code}/ws") as ws:
        ws.send_json({"token": "forged"})
        with pytest.raises(Exception):
            ws.receive_json()


def test_both_sides_are_pushed_the_round_through_their_own_view():
    """spec〈出牌與推送〉：雙方的連線各自收到經其視角過濾的事件序列與快照。"""
    code, t0, t1 = _two_player_room()
    cm0, ws0 = _ws(code, t0)
    cm1, ws1 = _ws(code, t1)
    try:
        assert ws0.receive_json()["type"] == "welcome"
        assert ws1.receive_json()["type"] == "welcome"

        _pick(code, t0)
        # 對手還沒出牌：座位 1 該知道有人已經出手了，座位 0 不該收到結算
        notice = ws1.receive_json()
        assert notice["type"] == "opponent_picked"

        _pick(code, t1)
        m0, m1 = ws0.receive_json(), ws1.receive_json()
        assert m0["type"] == m1["type"] == "update"
        assert m0["snapshot"]["viewer"] == 0
        assert m1["snapshot"]["viewer"] == 1
        assert m0["events"] == m1["events"], "事件本身是公開的，兩邊看到同一串"
        assert m0["events"], "結算 SHALL 有事件"
    finally:
        cm1.__exit__(None, None, None)
        cm0.__exit__(None, None, None)


def test_the_waiting_host_is_told_when_the_opponent_arrives():
    """建房者盯著「等待對手」的畫面，他不會自己重新整理。"""
    a = client.post("/api/room", json={"deck": "gash"}).json()
    cm, ws = _ws(a["code"], a["token"])
    try:
        hello = ws.receive_json()
        assert hello["status"] == rooms.WAITING
        assert hello["snapshot"] is None, "還沒開局就沒有快照"

        client.post(f"/api/room/{a['code']}/join", json={"deck": "tio"})
        start = ws.receive_json()
        assert start["type"] == "start"
        assert start["status"] == rooms.PLAYING
        assert start["snapshot"]["viewer"] == 0
    finally:
        cm.__exit__(None, None, None)


def test_a_closed_connection_leaves_the_registry():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    cm, ws = _ws(code, t0)
    ws.receive_json()
    assert len(rooms.conns_of(room, 0)) == 1
    cm.__exit__(None, None, None)
    assert len(rooms.conns_of(room, 0)) == 0, "斷線 SHALL 從登記簿移除"


# ---------- 2.4 結算前看不到對手選了什麼 ----------

def test_picking_first_tells_the_opponent_nothing_about_what_you_picked():
    """spec〈出牌與推送〉：一方已出牌、另一方未出牌時，對手的視角 SHALL NOT 多出東西。

    這裡比對的是整個 `opponent` 區塊而不是挑幾個欄位——挑欄位只能擋住想得到的洩漏，
    比整塊才擋得住「有人新增了一個欄位」。

    `current_page` 剛好幫了忙：它要到結算時才更新（對頁保留到下次選牌），所以在對手還沒
    出牌的那段時間，雙方看到的都還是上一回合那組。這不是新做的，是現成的。
    """
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    from golden.api.views import snapshot

    before = snapshot(room.game, 1)["opponent"]
    _pick(code, t0)
    after = snapshot(room.game, 1)["opponent"]

    assert after == before, (
        "座位 0 出牌之後，座位 1 眼中的對手區塊變了：\n"
        f"  多出來的鍵：{sorted(set(after) - set(before))}\n"
        f"  值變了的鍵：{sorted(k for k in before if before[k] != after.get(k))}")


def test_a_reconnecting_player_still_cannot_see_the_pending_pick():
    """重連是另一條路。走 WebSocket 回來的人拿到的快照同樣不該洩漏。"""
    code, t0, t1 = _two_player_room()
    cm, ws = _ws(code, t1)
    try:
        clean = ws.receive_json()["snapshot"]["opponent"]
    finally:
        cm.__exit__(None, None, None)

    _pick(code, t0)

    cm, ws = _ws(code, t1)
    try:
        after = ws.receive_json()["snapshot"]["opponent"]
    finally:
        cm.__exit__(None, None, None)
    assert after == clean


# ---------- 2.5 增量回放 ----------

def test_the_replay_endpoint_matches_what_was_pushed():
    """斷線期間推出去的事件，回來以序號查詢要拿到同一串（spec〈斷線重連〉）。"""
    code, t0, t1 = _two_player_room()
    cm, ws = _ws(code, t1)
    ws.receive_json()
    mark = 0

    pushed = []
    try:
        _pick(code, t0); ws.receive_json()          # opponent_picked
        _pick(code, t1)
        pushed += ws.receive_json()["events"]
        _pick(code, t0); ws.receive_json()
        _pick(code, t1)
        pushed += ws.receive_json()["events"]
    finally:
        cm.__exit__(None, None, None)

    r = client.get(f"/api/room/{code}/events", params={"since": mark},
                   headers={"X-Room-Token": t1})
    assert r.status_code == 200, r.text
    assert r.json()["events"] == pushed
    assert r.json()["next_seq"] == len(pushed) + 1


def test_the_replay_endpoint_needs_the_right_token():
    code, t0, t1 = _two_player_room()
    r = client.get(f"/api/room/{code}/events", headers={"X-Room-Token": "forged"})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "bad_token"


# ---------- 2.6 心跳 ----------

def test_an_idle_connection_still_hears_from_the_server(monkeypatch):
    """閒置的連線 SHALL 收得到心跳。

    等待對手的房間可能很久都沒有事件，而通道與中介會關掉看起來沒事的連線。沒有心跳的
    話，我們這一端要到下一次推送失敗才發現——而那時候玩家已經乾等很久了。
    """
    from golden.api import app as app_module
    monkeypatch.setattr(app_module, "WS_HEARTBEAT_SECONDS", 0.05)

    a = client.post("/api/room", json={"deck": "gash"}).json()
    cm, ws = _ws(a["code"], a["token"])
    try:
        assert ws.receive_json()["type"] == "welcome"
        assert ws.receive_json()["type"] == "ping", "閒置了卻沒有心跳"
        assert ws.receive_json()["type"] == "ping", "心跳 SHALL 持續"
    finally:
        cm.__exit__(None, None, None)


# ---------- 3.1 棄權 ----------

def test_forfeiting_hands_the_win_to_the_opponent():
    """spec〈棄權〉：隨時可棄權，不限於自己尚未出牌時。"""
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    _pick(code, t1)   # 對手已出牌、還沒結算，照樣可以棄權

    r = client.post(f"/api/room/{code}/forfeit", headers={"X-Room-Token": t0})
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "forfeit"
    assert room.status == rooms.FINISHED
    assert room.game.winner == 1
    over = [e for e in room.events if e["kind"] == "game_over"]
    assert over and over[-1]["reason"] == "forfeit"


def test_both_sides_are_told_about_the_forfeit():
    code, t0, t1 = _two_player_room()
    cm0, ws0 = _ws(code, t0)
    cm1, ws1 = _ws(code, t1)
    try:
        ws0.receive_json(); ws1.receive_json()
        client.post(f"/api/room/{code}/forfeit", headers={"X-Room-Token": t0})
        for ws in (ws0, ws1):
            m = ws.receive_json()
            assert m["type"] == "update"
            assert m["status"] == rooms.FINISHED
            assert m["snapshot"]["over"] is True
    finally:
        cm1.__exit__(None, None, None); cm0.__exit__(None, None, None)


def test_you_cannot_forfeit_a_match_that_has_not_started():
    a = client.post("/api/room", json={"deck": "gash"}).json()
    r = client.post(f"/api/room/{a['code']}/forfeit", headers={"X-Room-Token": a["token"]})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "room_not_started"
    assert rooms.peek(a["code"]).status == rooms.WAITING


# ---------- 3.2 「沒有回應」的判定 ----------

def _go_quiet(room, seat, seconds):
    """讓某個座位看起來已經離線 `seconds` 秒。"""
    room.seats[seat].conns.clear()
    room.seats[seat].gone_since = rooms.now() - seconds


def test_a_seat_with_no_connection_for_long_enough_is_marked():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)

    _go_quiet(room, 1, rooms.UNRESPONSIVE_SECONDS - 1)
    assert rooms.refresh_unresponsive(room) is False
    assert room.unresponsive == [False, False], "還沒到門檻就不該判"

    _go_quiet(room, 1, rooms.UNRESPONSIVE_SECONDS + 1)
    assert rooms.refresh_unresponsive(room) is True
    assert room.unresponsive == [False, True]


def test_coming_back_clears_the_mark():
    """spec〈對手沒有回應〉：被標示的一方重新連線 SHALL 清除判定。"""
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    _go_quiet(room, 1, rooms.UNRESPONSIVE_SECONDS + 1)
    rooms.refresh_unresponsive(room)
    assert room.unresponsive[1] is True

    cm, ws = _ws(code, t1)
    try:
        ws.receive_json()
        assert room.unresponsive[1] is False
        assert rooms.is_unresponsive(room, 1) is False
    finally:
        cm.__exit__(None, None, None)


def test_the_judgement_only_applies_during_a_match():
    """還沒開局時沒有對手可以等——等待中的牌桌有它自己的規則。"""
    a = client.post("/api/room", json={"deck": "gash"}).json()
    room = rooms.peek(a["code"])
    _go_quiet(room, 0, rooms.UNRESPONSIVE_SECONDS * 10)
    assert rooms.refresh_unresponsive(room) is False
    assert room.unresponsive == [False, False]


# ---------- 3.3 結束與繼續等 ----------

def test_ending_an_absent_opponents_match_gives_you_the_win():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    _go_quiet(room, 1, rooms.UNRESPONSIVE_SECONDS + 1)

    r = client.post(f"/api/room/{code}/absent", json={"action": "end"},
                    headers={"X-Room-Token": t0})
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "absent"
    assert room.game.winner == 0
    assert [e for e in room.events if e.get("reason") == "absent"]


def test_keeping_waiting_clears_the_mark_and_restarts_the_clock():
    """「繼續等」不是只清旗標——不然下一拍心跳會立刻又判一次，等於沒按。"""
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    _go_quiet(room, 1, rooms.UNRESPONSIVE_SECONDS + 1)
    rooms.refresh_unresponsive(room)

    r = client.post(f"/api/room/{code}/absent", json={"action": "keep_waiting"},
                    headers={"X-Room-Token": t0})
    assert r.status_code == 200, r.text
    assert room.unresponsive[1] is False
    assert rooms.is_unresponsive(room, 1) is False, "計時 SHALL 從現在重新起算"
    assert room.status == rooms.PLAYING

    _go_quiet(room, 1, rooms.UNRESPONSIVE_SECONDS + 1)
    assert rooms.refresh_unresponsive(room) is True, "再滿一次 SHALL 再次判定"


def test_you_cannot_end_a_match_whose_opponent_is_right_there():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    cm, ws = _ws(code, t1)
    try:
        ws.receive_json()
        r = client.post(f"/api/room/{code}/absent", json={"action": "end"},
                        headers={"X-Room-Token": t0})
        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "opponent_present"
        assert room.status == rooms.PLAYING
    finally:
        cm.__exit__(None, None, None)


# ---------- 3.4 雙方都沒有回應 ----------

def test_a_room_both_players_walked_away_from_is_closed():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    for seat in (0, 1):
        _go_quiet(room, seat, rooms.UNRESPONSIVE_SECONDS + 1)

    assert rooms.abandoned(room) is True
    assert rooms.get(code) is None, "碰到它的時候 SHALL 當場收掉"
    r = client.get(f"/api/room/{code}")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "room_not_found"


# ---------- 3.5 房間的生存期 ----------

def test_the_room_lifetime_comes_from_the_environment():
    assert rooms._ttl_from_env(None) == 3600.0
    assert rooms._ttl_from_env("") == 3600.0
    assert rooms._ttl_from_env("5") == 5.0
    for bad in ("0", "-1", "一小時"):
        with pytest.raises(ValueError):
            rooms._ttl_from_env(bad)


def test_an_idle_room_is_reaped():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    room.seen -= rooms.ROOM_TTL_SECONDS + 1
    assert rooms.get(code) is None
    assert client.get(f"/api/room/{code}").status_code == 404


def test_a_room_still_being_played_is_not_reaped():
    code, t0, t1 = _two_player_room()
    room = rooms.peek(code)
    for _ in range(4):
        room.seen -= rooms.ROOM_TTL_SECONDS * 0.9
        _play_round(code, t0, t1)
        assert rooms.peek(code) is not None, "還在打的房間被收掉了"


def test_an_expired_room_and_an_unknown_room_look_the_same():
    code, t0, t1 = _two_player_room()
    rooms.peek(code).seen -= rooms.ROOM_TTL_SECONDS + 1
    gone = client.get(f"/api/room/{code}")
    never = client.get("/api/room/ZZZZZZ")
    assert gone.status_code == never.status_code == 404
    assert gone.json()["detail"]["code"] == never.json()["detail"]["code"]
    assert set(gone.json()["detail"]["values"]) == set(never.json()["detail"]["values"])


# ---------- 3.6 關閉房間 ----------

def test_the_host_can_close_a_room_nobody_joined():
    a = client.post("/api/room", json={"deck": "gash"}).json()
    r = client.post(f"/api/room/{a['code']}/close", headers={"X-Room-Token": a["token"]})
    assert r.status_code == 200
    assert client.post(f"/api/room/{a['code']}/join", json={"deck": "tio"}).status_code == 404


def test_a_started_room_cannot_be_closed():
    code, t0, t1 = _two_player_room()
    r = client.post(f"/api/room/{code}/close", headers={"X-Room-Token": t0})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "room_close_started"
    assert rooms.peek(code).status == rooms.PLAYING


# ---------- 3.7 房間資訊 ----------

def test_room_info_needs_no_token_and_leaks_nothing():
    code, t0, t1 = _two_player_room(nick0="阿賢", nick1="小美")
    body = client.get(f"/api/room/{code}").json()
    assert body["status"] == rooms.PLAYING
    assert body["nicknames"] == ["阿賢", "小美"]
    assert body["unresponsive"] == [False, False]

    flat = json.dumps(body, ensure_ascii=False)
    assert t0 not in flat and t1 not in flat, "回應 SHALL NOT 含 token"
    for forbidden in ("deck", "pages", "candidates", "pool", "token"):
        assert forbidden not in body, f"房間資訊不該有 {forbidden}"


# ---------- 3.8 線上人數 ----------

def test_two_players_connected_count_as_two():
    code, t0, t1 = _two_player_room()
    cm0, ws0 = _ws(code, t0); ws0.receive_json()
    cm1, ws1 = _ws(code, t1); ws1.receive_json()
    try:
        assert client.get("/api/online").json() == {"count": 2}
    finally:
        cm1.__exit__(None, None, None); cm0.__exit__(None, None, None)


def test_the_same_seat_twice_is_still_one_person():
    code, t0, t1 = _two_player_room()
    cm_a, ws_a = _ws(code, t0); ws_a.receive_json()
    cm_b, ws_b = _ws(code, t0); ws_b.receive_json()
    try:
        assert client.get("/api/online").json()["count"] == 1
    finally:
        cm_b.__exit__(None, None, None); cm_a.__exit__(None, None, None)


def test_a_host_waiting_for_an_opponent_counts():
    a = client.post("/api/room", json={"deck": "gash"}).json()
    cm, ws = _ws(a["code"], a["token"]); ws.receive_json()
    try:
        assert client.get("/api/online").json()["count"] == 1
    finally:
        cm.__exit__(None, None, None)


def test_rooms_with_nobody_connected_do_not_count():
    _two_player_room()
    _two_player_room()
    assert client.get("/api/online").json() == {"count": 0}


def test_closing_the_last_connection_drops_the_count():
    code, t0, t1 = _two_player_room()
    cm, ws = _ws(code, t0); ws.receive_json()
    assert client.get("/api/online").json()["count"] == 1
    cm.__exit__(None, None, None)
    assert client.get("/api/online").json()["count"] == 0


def test_the_online_count_says_nothing_about_rooms():
    code, t0, t1 = _two_player_room(nick0="阿賢")
    cm, ws = _ws(code, t0); ws.receive_json()
    try:
        body = client.get("/api/online").json()
        assert set(body) == {"count"}, f"回應只該有 count，實際有 {sorted(body)}"
        assert code not in json.dumps(body)
    finally:
        cm.__exit__(None, None, None)


# ---------- 4. 牌桌 ----------

def _sit(number, expect=tables.EMPTY, deck="gash", nickname=None):
    return client.post(f"/api/tables/{number}/sit",
                       json={"deck": deck, "nickname": nickname, "expect": expect})


def _table_pair(number=1, nick0="阿賢", nick1="小美"):
    """開桌 + 入座，回傳 (房號, token0, token1)。"""
    a = _sit(number, tables.EMPTY, "gash", nick0).json()
    b = _sit(number, tables.WAITING, "tio", nick1).json()
    return a["code"], a["token"], b["token"]


def test_there_are_five_tables_and_they_start_empty():
    body = client.get("/api/tables").json()["tables"]
    assert [t["table"] for t in body] == [1, 2, 3, 4, 5]
    assert all(t["status"] == tables.EMPTY for t in body)


def test_the_table_list_shows_each_state_without_leaking_a_way_in():
    """spec〈固定牌桌與列表〉：回應 SHALL NOT 含 token 或房號。

    房號一旦出現在一個不需要 token 的端點上，排隊就形同虛設——誰都能拿它直接 join。
    """
    a = _sit(2, tables.EMPTY, "gash", "小明").json()
    code3, t0, t1 = _table_pair(3, "阿華", "小美")

    body = client.get("/api/tables").json()
    rows = {t["table"]: t for t in body["tables"]}
    assert rows[1]["status"] == tables.EMPTY
    assert rows[2]["status"] == tables.WAITING
    assert rows[2]["nicknames"][0] == "小明"
    assert rows[2]["waiting_seconds"] >= 0
    assert rows[3]["status"] == tables.PLAYING
    assert rows[3]["nicknames"] == ["阿華", "小美"]

    flat = json.dumps(body, ensure_ascii=False)
    for secret in (a["code"], a["token"], code3, t0, t1):
        assert secret not in flat, "牌桌列表洩漏了房號或 token"


def test_sitting_at_an_empty_table_opens_it():
    r = _sit(4, tables.EMPTY, "gash", "阿賢")
    assert r.status_code == 200, r.text
    assert r.json()["seat"] == 0
    assert r.json()["snapshot"] is None, "還沒有對手就還沒開局"
    assert tables.status(tables.get(4)) == tables.WAITING


def test_sitting_at_a_waiting_table_starts_the_match():
    code, t0, t1 = _table_pair(2)
    room = rooms.peek(code)
    assert room.status == rooms.PLAYING
    assert room.seat_of(t0) == 0 and room.seat_of(t1) == 1
    assert tables.status(tables.get(2)) == tables.PLAYING


def test_the_second_person_to_think_a_table_is_empty_does_not_sit():
    """spec〈入座〉：先到者開桌，後到者收到 table_taken 並附先到者的暱稱。"""
    _sit(5, tables.EMPTY, "gash", "先到的人")
    r = _sit(5, tables.EMPTY, "tio", "後到的人")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "table_taken"
    assert r.json()["detail"]["values"]["host"] == "先到的人"

    row = [t for t in client.get("/api/tables").json()["tables"] if t["table"] == 5][0]
    assert row["status"] == tables.WAITING
    assert row["nicknames"][0] == "先到的人", "後到者 SHALL NOT 入座"


def test_a_table_already_playing_refuses_a_newcomer():
    _table_pair(1)
    r = _sit(1, tables.WAITING, "gash", "第三個人")
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "table_busy"


def test_an_illegal_deck_leaves_the_table_alone():
    bad = {"character": "gash", "skills": [], "pages": [["01-001L", "01-002R"]]}
    r = client.post("/api/tables/1/sit",
                    json={"deck_spec": bad, "expect": tables.EMPTY})
    assert r.status_code == 400
    assert tables.status(tables.get(1)) == tables.EMPTY


def test_the_table_room_cannot_be_joined_by_its_code():
    """spec〈加入房間與開局〉：牌桌的房間 MUST NOT 以房號加入。"""
    a = _sit(1, tables.EMPTY, "gash", "阿賢").json()
    r = client.post(f"/api/room/{a['code']}/join", json={"deck": "tio"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "room_table_only"
    assert tables.status(tables.get(1)) == tables.WAITING


def test_a_table_room_cannot_be_closed_like_a_friend_room():
    """任務 3.6 欠的那一條：牌桌的房間要走牌桌的離開規則。"""
    a = _sit(1, tables.EMPTY, "gash", "阿賢").json()
    r = client.post(f"/api/room/{a['code']}/close", headers={"X-Room-Token": a["token"]})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "room_close_table"
    assert tables.status(tables.get(1)) == tables.WAITING


def test_the_host_can_leave_a_waiting_table():
    a = _sit(3, tables.EMPTY, "gash", "阿賢").json()
    r = client.post("/api/tables/3/leave", headers={"X-Room-Token": a["token"]})
    assert r.status_code == 200
    assert tables.status(tables.get(3)) == tables.EMPTY
    assert rooms.peek(a["code"]) is None, "原房間 SHALL NOT 再接受加入"


def test_a_short_disconnection_keeps_the_table_waiting():
    a = _sit(3, tables.EMPTY, "gash", "阿賢").json()
    room = rooms.peek(a["code"])
    _go_quiet(room, 0, tables.GRACE_SECONDS - 10)
    assert tables.status(tables.get(3)) == tables.WAITING


def test_a_long_disconnection_empties_the_table():
    a = _sit(3, tables.EMPTY, "gash", "阿賢").json()
    room = rooms.peek(a["code"])
    _go_quiet(room, 0, tables.GRACE_SECONDS + 1)
    assert tables.status(tables.get(3)) == tables.EMPTY


def test_a_finished_table_moves_to_choosing():
    code, t0, t1 = _table_pair(2)
    client.post(f"/api/room/{code}/forfeit", headers={"X-Room-Token": t0})
    assert tables.status(tables.get(2)) == tables.CHOOSING


def test_an_absent_player_at_a_table_is_not_played_for():
    """牌桌 SHALL NOT 自行把對局走完——我們沒有逾時代打（spec〈對戰中〉）。"""
    code, t0, t1 = _table_pair(2)
    room = rooms.peek(code)
    _go_quiet(room, 1, rooms.UNRESPONSIVE_SECONDS + 1)
    rooms.refresh_unresponsive(room)

    assert room.status == rooms.PLAYING, "沒有人替他出牌，對局就還在那裡"
    assert room.game.round == 1
    client.post(f"/api/room/{code}/absent", json={"action": "end"},
                headers={"X-Room-Token": t0})
    assert tables.status(tables.get(2)) == tables.CHOOSING


def test_both_choosing_rematch_starts_a_new_room_on_the_same_table():
    """spec〈結束後的再戰與離開〉：新房號與各自的 token 經原房間的連線通知。"""
    code, t0, t1 = _table_pair(4, "阿賢", "小美")
    cm0, ws0 = _ws(code, t0); ws0.receive_json()
    cm1, ws1 = _ws(code, t1); ws1.receive_json()
    try:
        client.post(f"/api/room/{code}/forfeit", headers={"X-Room-Token": t0})
        ws0.receive_json(); ws1.receive_json()        # update（結束）

        client.post("/api/tables/4/choose", json={"action": "rematch"},
                    headers={"X-Room-Token": t0})
        client.post("/api/tables/4/choose", json={"action": "rematch"},
                    headers={"X-Room-Token": t1})

        m0, m1 = ws0.receive_json(), ws1.receive_json()
        assert m0["type"] == m1["type"] == "moved"
        assert m0["code"] == m1["code"] != code, "SHALL 是新的一間房"
        assert m0["token"] != m1["token"]
        assert {m0["seat"], m1["seat"]} == {0, 1}
    finally:
        cm1.__exit__(None, None, None); cm0.__exit__(None, None, None)

    fresh = rooms.peek(m0["code"])
    assert fresh.status == rooms.PLAYING
    assert [s.nickname for s in fresh.seats] == ["阿賢", "小美"], "暱稱 SHALL 沿用"
    assert tables.status(tables.get(4)) == tables.PLAYING


def test_sitting_opposite_tells_the_one_who_was_waiting_that_the_match_started():
    """spec〈等待對手時看得出在等〉：開桌者 SHALL 從連線上知道對局開始了。

    這一條是兩個分頁的介面測試（test_online_ui）先踩出來的：牌桌那條路原本沒有推
    「start」，於是開桌者一直停在等待畫面上，而對手已經在打了。房號那條路（join）一直
    都有推——入口有兩個，而漏掉的永遠是後加的那一個。
    """
    a = _sit(1, tables.EMPTY, "gash", "阿賢").json()
    cm, ws = _ws(a["code"], a["token"])
    try:
        assert ws.receive_json()["type"] == "welcome"
        b = _sit(1, tables.WAITING, "tio", "小美").json()
        msg = ws.receive_json()
        assert msg["type"] == "start"
        assert msg["status"] == rooms.PLAYING
        assert msg["snapshot"]["viewer"] == 0, "推給開桌者的是他自己的視角"
        assert b["seat"] == 1
    finally:
        cm.__exit__(None, None, None)


def test_one_leaving_leaves_the_other_waiting_at_the_table():
    code, t0, t1 = _table_pair(4, "阿賢", "小美")
    client.post(f"/api/room/{code}/forfeit", headers={"X-Room-Token": t0})
    client.post("/api/tables/4/choose", json={"action": "leave"},
                headers={"X-Room-Token": t0})
    client.post("/api/tables/4/choose", json={"action": "rematch"},
                headers={"X-Room-Token": t1})

    table = tables.get(4)
    assert tables.status(table) == tables.WAITING
    fresh = rooms.peek(table.room)
    assert fresh.seats[0].nickname == "小美", "選再戰的人成為開桌者"
    assert fresh.seats[1] is None


def test_both_leaving_empties_the_table():
    code, t0, t1 = _table_pair(4)
    client.post(f"/api/room/{code}/forfeit", headers={"X-Room-Token": t0})
    for t in (t0, t1):
        client.post("/api/tables/4/choose", json={"action": "leave"},
                    headers={"X-Room-Token": t})
    assert tables.status(tables.get(4)) == tables.EMPTY


def test_taking_too_long_to_choose_counts_as_leaving():
    code, t0, t1 = _table_pair(4, "阿賢", "小美")
    client.post(f"/api/room/{code}/forfeit", headers={"X-Room-Token": t0})
    client.post("/api/tables/4/choose", json={"action": "rematch"},
                headers={"X-Room-Token": t0})

    table = tables.get(4)
    table.finished_at -= tables.CHOICE_SECONDS + 1
    assert tables.status(table) == tables.WAITING
    assert rooms.peek(table.room).seats[0].nickname == "阿賢"


def test_a_table_whose_room_was_reaped_goes_empty():
    """spec〈牌桌房間的回收〉：牌桌 SHALL NOT 停在一個指向已不存在的房間的狀態。"""
    code, t0, t1 = _table_pair(5)
    rooms.peek(code).seen -= rooms.ROOM_TTL_SECONDS + 1
    assert tables.status(tables.get(5)) == tables.EMPTY


def test_a_table_both_players_walked_away_from_goes_empty():
    code, t0, t1 = _table_pair(5)
    room = rooms.peek(code)
    for seat in (0, 1):
        _go_quiet(room, seat, rooms.UNRESPONSIVE_SECONDS + 1)
    assert tables.status(tables.get(5)) == tables.EMPTY
    assert rooms.peek(code) is None


# ---------- 隨機牌組來源（random-deck） ----------

def test_all_three_online_entrances_take_a_random_source():
    """建房、加入、入座共用同一條 `_deck_or_400`，所以三個入口都該吃得到。"""
    build = {"kind": "build"}
    a = client.post("/api/room", json={"random_deck": build})
    assert a.status_code == 200
    b = client.post(f"/api/room/{a.json()['code']}/join", json={"random_deck": build})
    assert b.status_code == 200
    room = rooms.peek(a.json()["code"])
    assert room.status == rooms.PLAYING
    for seat in room.seats:
        assert len(seat.deck.pages) == 12
        assert {s.side for s in seat.deck.skills} == {"mamodo", "partner"}

    s = client.post("/api/tables/1/sit",
                    json={"random_deck": build, "expect": tables.EMPTY})
    assert s.status_code == 200


def test_an_online_random_deck_does_not_come_from_a_client_seed():
    """能指定種子就能預知對手會抽到什麼——連線這條路的隨機不吃客戶端的種子。

    送 200 次還是同一副的機率小到可以當成零；真正釘住的是「不照 seed 走」。
    """
    seen = set()
    for _ in range(12):
        rooms.clear()
        code = client.post("/api/room",
                           json={"random_deck": {"kind": "build"}, "seed": 42}).json()["code"]
        deck = rooms.peek(code).seats[0].deck
        seen.add((deck.character.id, tuple(p.left.number for p in deck.pages)))
    assert len(seen) > 1, "連線建房的隨機牌組不該由客戶端的種子決定"


def test_an_online_random_pick_draws_from_what_the_caller_sent():
    code = client.post("/api/room", json={
        "random_deck": {"kind": "pick", "decks": ["wonrei"]}}).json()["code"]
    assert rooms.peek(code).seats[0].deck.character.id == "wonrei"
