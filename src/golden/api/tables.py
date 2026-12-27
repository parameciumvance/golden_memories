"""牌桌：不必交換房號就能跟別人對上。

每張牌桌底下對應一間房（見 `rooms`），一間房只打一局。牌桌本身不存對局，只存「現在是
哪一間房」與選擇狀態——再戰時建**新的**一間房、把格子改指過去，而不是重用舊房間：舊房間
有已結束的對局與用過的事件序號，重用它等於要處理「同一個房號有兩局」這種狀態
（add-online-play design 決策 5）。

牌桌沒有計時器。姊妹案的牌桌規定「MUST NOT 不計時」，因為它的牌桌靠逾時代打推進；我們的
引擎沒有 pass，替人逾時出牌就得替他打出一張真的牌，所以這裡改由「沒有連線」收場
（proposal「刻意不做的」）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..engine.deck import Deck
from . import rooms

# 固定 5 張，桌號 1 起算。固定而不是動態開桌，是為了讓「有沒有人在」一眼看得完。
TABLE_COUNT = 5
TABLE_NUMBERS = tuple(range(1, TABLE_COUNT + 1))

# 多久沒有連線就放棄等你。與 `rooms.UNRESPONSIVE_SECONDS` 刻意共用同一個數字與同一個
# 意思：等待中的開桌者、結束後還沒選的人、對局中不見的人，對系統而言是同一件事。
GRACE_SECONDS = rooms.UNRESPONSIVE_SECONDS

# 對局結束後多久沒做選擇就視為離開。比 GRACE 長：人要看完結算畫面才會決定要不要再來一局。
CHOICE_SECONDS = 120.0

# 牌桌狀態。
EMPTY = "empty"
WAITING = "waiting"
PLAYING = "playing"
CHOOSING = "choosing"   # 結束後選擇中

REMATCH = "rematch"
LEAVE = "leave"


@dataclass
class Table:
    """一張牌桌。`room` 是房號，None 表示空桌。"""

    number: int
    room: str | None = None
    # 開桌的時刻，用來回報「已經等了多久」。
    opened_at: float | None = None
    # 對局結束的時刻，用來算 CHOICE_SECONDS。
    finished_at: float | None = None
    # 雙方的選擇：None 還沒選、"rematch"、"leave"。
    choices: list[str | None] = field(default_factory=lambda: [None, None])
    # 再戰沿用的東西。房間會被換掉，這些不會。
    decks: list[Deck | None] = field(default_factory=lambda: [None, None])
    nicknames: list[str | None] = field(default_factory=lambda: [None, None])


_tables: dict[int, Table] = {n: Table(number=n) for n in TABLE_NUMBERS}


class TableError(Exception):
    """牌桌拒絕了這個請求。`code` 是給客戶端的原因碼，`values` 是它所需的具名值。"""

    def __init__(self, code: str, **values: object) -> None:
        self.code = code
        self.values = values
        super().__init__(code)


def get(number: int) -> Table:
    table = _tables.get(number)
    if table is None:
        raise TableError("table_not_found", table=number)
    return table


def all_tables() -> list[Table]:
    return [_tables[n] for n in TABLE_NUMBERS]


def reset() -> None:
    """清空所有牌桌。給測試用。"""
    for n in TABLE_NUMBERS:
        _tables[n] = Table(number=n)


def _clear_all() -> None:
    for t in _tables.values():
        _clear(t)


def _clear(table: Table) -> None:
    """把牌桌空出來，連同它底下的房間。

    **就地重設，不換物件**：呼叫端常常是先 `get` 拿到 table、再問 `status`，而 `status`
    會觸發回收。換掉 `_tables[n]` 的話，呼叫端手上那個 table 就成了孤兒——它之後寫進去
    的東西沒有人看得到，而且不會有任何錯誤訊息。
    """
    if table.room is not None:
        room = rooms.peek(table.room)
        if room is not None:
            rooms.close(room)
        else:
            rooms.delete(table.room)
    table.room = None
    table.opened_at = None
    table.finished_at = None
    table.choices = [None, None]
    table.decks = [None, None]
    table.nicknames = [None, None]


def status(table: Table) -> str:
    """牌桌現在的狀態。先跑一次回收——指向一間已經不存在的房間的牌桌不該存在。"""
    refresh(table)
    if table.room is None:
        return EMPTY
    room = rooms.peek(table.room)
    if room is None:
        return EMPTY
    return {rooms.WAITING: WAITING, rooms.PLAYING: PLAYING,
            rooms.FINISHED: CHOOSING}[room.status]


def refresh(table: Table) -> None:
    """把時間造成的狀態改變補上。

    牌桌的幾條規則都是「過了多久沒怎樣」，沒有任何請求會在那一刻到達來觸發它們，所以只能
    在有人來看的時候補算（與房間的回收同一個做法，不開背景任務）。
    """
    if table.room is None:
        return
    room = rooms.peek(table.room)
    if room is None or rooms.expired(room) or rooms.abandoned(room):
        # 房間沒了（閒置回收、雙方都沒有回應），牌桌 SHALL 一併空出
        # （spec〈牌桌房間的回收〉）。
        _clear(table)
        return

    if room.status == rooms.WAITING:
        seat = room.seats[0]
        if seat is not None and not seat.conns and seat.gone_since is not None \
                and rooms.now() - seat.gone_since >= GRACE_SECONDS:
            # 開桌者走了。空出牌桌，原房間 MUST NOT 再接受加入——`_clear` 連房間一起刪，
            # 所以「不再接受加入」是自然的結果，不是另外要記的狀態。
            _clear(table)
        return

    if room.status == rooms.FINISHED:
        if table.finished_at is None:
            table.finished_at = rooms.now()
            table.choices = [None, None]
        _resolve_choices(table, room)


def _timed_out_choices(table: Table, room: rooms.Room) -> None:
    """把「沒選又不在」與「選太久」算成離開。"""
    overdue = (table.finished_at is not None
               and rooms.now() - table.finished_at >= CHOICE_SECONDS)
    for i, choice in enumerate(table.choices):
        if choice is not None:
            continue
        seat = room.seats[i]
        gone = (seat is not None and not seat.conns and seat.gone_since is not None
                and rooms.now() - seat.gone_since >= GRACE_SECONDS)
        if overdue or gone:
            table.choices[i] = LEAVE


def _resolve_choices(table: Table, room: rooms.Room) -> None:
    """雙方都有決定時，把牌桌帶到下一個狀態。"""
    _timed_out_choices(table, room)
    if any(c is None for c in table.choices):
        return

    stay = [i for i, c in enumerate(table.choices) if c == REMATCH]
    if not stay:
        _clear(table)
        return

    # 再戰：建**新的**一間房，把格子改指過去。新房號與各自的新 token 要經**原房間**的
    # 連線通知出去——玩家無從得知自己該連到哪裡（spec〈結束後的再戰與離開〉）。
    old = room
    first = stay[0]
    fresh = rooms.create(table.decks[first], nickname=table.nicknames[first],
                         table=table.number)
    mapping = {first: 0}
    if len(stay) == 2:
        other = stay[1]
        rooms.join(fresh, table.decks[other], nickname=table.nicknames[other])
        mapping[other] = 1

    table.room = fresh.code
    table.opened_at = rooms.now()
    table.finished_at = None
    table.choices = [None, None]
    table.decks = [fresh.seats[i].deck if fresh.seats[i] else None for i in range(2)]
    table.nicknames = [fresh.seats[i].nickname if fresh.seats[i] else None
                       for i in range(2)]

    rooms.push(old, lambda i: None if i not in mapping else {
        "type": "moved",
        "table": table.number,
        "code": fresh.code,
        "token": fresh.seats[mapping[i]].token,
        "seat": mapping[i],
    })
    rooms.delete(old.code)


def sit(number: int, deck: Deck, nickname: str | None, expect: str) -> tuple[rooms.Room, int]:
    """入座。回傳 (房間, 座位)。

    `expect` 是**玩家以為的牌桌狀態**。帶著它是為了兩個人幾乎同時點同一張空桌：先到的人
    開桌，後到的人該收到「這桌被佔走了」而不是莫名其妙地變成加入者——他按下去的時候以為
    自己要開一桌新的（spec〈入座〉）。
    """
    table = get(number)
    now_status = status(table)

    if now_status == EMPTY:
        if expect != EMPTY:
            raise TableError("table_gone", table=number)
        room = rooms.create(deck, nickname=nickname, table=number)
        table.room = room.code
        table.opened_at = rooms.now()
        table.finished_at = None
        table.choices = [None, None]
        table.decks = [room.seats[0].deck, None]
        table.nicknames = [room.seats[0].nickname, None]
        return room, 0

    if now_status == WAITING:
        room = rooms.peek(table.room)
        if expect != WAITING:
            raise TableError("table_taken", table=number,
                             host=room.seats[0].nickname)
        seat = rooms.join(room, deck, nickname=nickname)
        table.decks[seat] = room.seats[seat].deck
        table.nicknames[seat] = room.seats[seat].nickname
        # 「對局開始了」的推送在 API 那一層（api_table_sit），和 /api/room/{code}/join
        # 同一個位置：那則訊息要帶各自視角的快照，而快照是 views 的事——這個模組不認得
        # views，一度就因此推了一則沒有快照的 start，開桌者收到了也進不了對戰畫面。
        return room, seat

    raise TableError("table_busy", table=number)


def leave_waiting(number: int, token: str) -> None:
    """等待中的開桌者主動離開，牌桌立刻為空（spec〈等待中的離開與斷線〉）。"""
    table = get(number)
    if status(table) != WAITING:
        raise TableError("table_not_waiting", table=number)
    room = rooms.peek(table.room)
    if room is None or room.seat_of(token) is None:
        raise TableError("bad_token")
    _clear(table)


def choose(number: int, token: str, action: str) -> Table:
    """結束後的選擇：再戰或離開。"""
    if action not in (REMATCH, LEAVE):
        raise TableError("bad_choice", action=action)
    table = get(number)
    if status(table) != CHOOSING:
        raise TableError("table_not_choosing", table=number)
    room = rooms.peek(table.room)
    seat = room.seat_of(token) if room is not None else None
    if seat is None:
        raise TableError("bad_token")
    table.choices[seat] = action
    _resolve_choices(table, room)
    return table


def view(table: Table) -> dict:
    """牌桌列表裡的一筆。

    SHALL NOT 含 token 或房號：牌桌的房間只能經入座進入，而房號一旦出現在一個不需要
    token 的端點上，排隊就形同虛設（spec〈固定牌桌與列表〉）。
    """
    st = status(table)
    room = rooms.peek(table.room) if table.room else None
    out: dict[str, object] = {"table": table.number, "status": st}
    if st == EMPTY or room is None:
        return out
    out["nicknames"] = [s.nickname if s is not None else None for s in room.seats]
    if st == WAITING and table.opened_at is not None:
        out["waiting_seconds"] = int(rooms.now() - table.opened_at)
    if st == CHOOSING:
        out["choices"] = list(table.choices)
    return out
