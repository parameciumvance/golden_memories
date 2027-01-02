"""房間：兩個人用房號約戰時，誰是誰、打到哪裡。

為什麼不塞進 `app.py` 既有的 `_matches`：單人對局的 `match_id` 同時是房號也是身分，
知道 id 的人就能以座位 0 出手。那在單人情境下無所謂（那一局只有你一個人），但房間裡
有兩個人，身分 MUST 與房號分開——房號是要念給朋友聽的，token 不是。兩者的生存期規則、
視角模型與可見性都不同，共用一張表只會讓「這個 id 現在是哪一種」變成每個呼叫點都要
判斷的事（見 add-online-play design 決策 1）。

引擎在這一層是無感的：`submit_pick` 本來就是雙方都到齊才結算，這裡只是把第二個呼叫者
從 NPC 換成另一個人。
"""

from __future__ import annotations

import asyncio
import os
import secrets
import time
import unicodedata
from dataclasses import dataclass, field

from ..engine.deck import Deck
from ..engine.state import Game

# 房號的字母表：大寫英數，拿掉 0/O、1/I/L。房號是要用講的、用手打的——
# 「零還是歐」這種來回一次就夠毀掉約戰的興致。32 個字元、6 碼，約 10 億種組合。
ROOM_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
ROOM_CODE_LENGTH = 6

# 暱稱長度上限。這個數字同時是版面的事：`battle-ui`〈畫面佈局穩定〉要求各區域固定
# 高度，而暱稱會出現在對戰畫面的資訊列裡，一個沒有上限的暱稱能把那一列撐開。
NICKNAME_MAX = 16

# 一個座位沒有任何連線多久，算「沒有回應」。
#
# 姊妹案的判定是「輪到該方時該方沒有連線超過 60 秒」。我們是雙方同時出牌，沒有「輪到
# 誰」，所以判定簡化為「這個座位沒有任何連線超過 60 秒」（design 決策 4）。連著但發呆的
# 人不會被判定——那是刻意的：我們沒有辦法替人出一張沒有後果的牌，所以也不該假裝可以。
UNRESPONSIVE_SECONDS = 60.0


def _ttl_from_env(raw: str | None) -> float:
    """房間的生存期（秒），自最後一次存取起算。缺省 1 小時，與單人對局同一個數量級。

    壞值在匯入時就炸掉，不默默退回預設：打錯一個字就讓房間永遠不過期，而記憶體長出來
    之前沒有任何徵兆（spec〈房間的生存期〉）。
    """
    if not raw:
        return 3600.0
    ttl = float(raw)
    if ttl <= 0:
        raise ValueError(f"GOLDEN_ROOM_TTL_SECONDS 必須為正數，得到 {raw!r}")
    return ttl


ROOM_TTL_SECONDS = _ttl_from_env(os.environ.get("GOLDEN_ROOM_TTL_SECONDS"))

# 房間狀態。
WAITING = "waiting"     # 建好了，對手還沒加入
PLAYING = "playing"     # 雙方到齊，對局進行中
FINISHED = "finished"   # 分出勝負


def now() -> float:
    """房間這一層的時鐘。

    用 monotonic 而非 wall clock：NTP 校正會讓 wall clock 倒退，而這裡量的全是
    「過了多久」——閒置多久、斷線多久。倒退一次就能讓一間還在打的房間被判定成閒置。

    獨立成一個函式是為了測試：〈對手沒有回應〉的門檻是 60 秒，沒有可注入的時鐘就得
    讓測試真的睡 60 秒。
    """
    return time.monotonic()


def clean_nickname(raw: str | None) -> str | None:
    """暱稱的清理：去頭尾空白、移除控制字元、限長；清理後為空視為未設。

    暱稱是使用者輸入，一路會到對戰畫面、房間資訊與牌桌列表三個地方。清理放在伺服器端
    而不是只靠前端，理由跟牌組驗證一樣：前端的檢查是為了即時回饋，不是把關，直接 POST
    就繞過去了。

    控制字元用 unicodedata 的分類判斷而不是列舉——`\\x00`-`\\x1f` 只是其中一段，
    還有零寬字元與方向控制碼，後者能讓一個暱稱在畫面上看起來是另一個暱稱。

    回傳 None 表示「未設」，由呈現層決定在當前語言要顯示什麼（SHALL NOT 在這裡釘中文）。
    """
    if raw is None:
        return None
    kept = "".join(c for c in raw if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co"))
    kept = kept.strip()
    if not kept:
        return None
    return kept[:NICKNAME_MAX]


def new_room_code() -> str:
    """產生一個房號。不保證唯一——唯一性由 `create` 在插入時負責。"""
    return "".join(secrets.choice(ROOM_CODE_ALPHABET) for _ in range(ROOM_CODE_LENGTH))


def new_token() -> str:
    """座位的 token。

    長度刻意遠大於房號：房號要能用講的，token 不必，而 token 是真正的身分憑證——
    猜中房號只能加入一間還缺人的房（而且加入後就滿了），猜中 token 卻是冒名出手。
    """
    return secrets.token_urlsafe(24)


@dataclass(eq=False)
class Conn:
    """一條連線。

    只是一個佇列加上它屬於誰。WebSocket 本身留在端點那一層——這一層不該知道訊息是怎麼
    送出去的，日後若換成 SSE，換掉的是端點，這個登記簿原封不動（design 決策 2 的退路）。

    `eq=False` 是為了放進 set：兩條連線即使內容一樣也是不同的連線。
    """

    queue: asyncio.Queue = field(default_factory=asyncio.Queue)


@dataclass
class Seat:
    """一個座位：誰坐在這裡、用什麼牌組。"""

    token: str
    deck: Deck
    nickname: str | None = None
    # 這個座位目前的連線。推送、線上人數與〈對手沒有回應〉都讀它。
    conns: set[Conn] = field(default_factory=set)
    # 從什麼時候起沒有任何連線。None 表示現在連著。
    #
    # 預設是「現在」而不是 None：一個從來沒有連上來的人就是沒有在回應，和連過又走掉的
    # 人沒有分別。把沒連過當成「還好好的」會讓一個開了房就關掉分頁的人把對手卡在那裡。
    gone_since: float | None = field(default_factory=now)


@dataclass
class Room:
    """一間房。包著一局引擎對局，加上「誰是誰」與「上次被碰是什麼時候」。"""

    code: str
    seats: list[Seat | None] = field(default_factory=lambda: [None, None])
    game: Game | None = None
    seen: float = field(default_factory=now)
    # 這間房屬於哪一張牌桌（第 4 組任務）。None 表示朋友房。
    table: int | None = None
    # 已發生的事件，每則帶一個房內單調遞增的序號。引擎的 `game.log` 是真相，這份是它的
    # 「已送出」副本——斷線的人回來時要能從某個序號接下去，而 `game.log` 的索引會因為
    # 房間重建（牌桌再戰）而歸零，序號不會。
    events: list[dict] = field(default_factory=list)
    # 每個座位目前是否被判定沒有回應。存起來而不是每次重算，是為了知道它「變了」——
    # 變了才推送，不然每次心跳都推一次同樣的東西。
    unresponsive: list[bool] = field(default_factory=lambda: [False, False])
    # 這一局怎麼結束的。正常打完為 None；棄權為 "forfeit"，對手沒有回應被結束為 "absent"。
    outcome: str | None = None

    @property
    def status(self) -> str:
        if self.game is None:
            return WAITING
        from ..engine.state import GAME_OVER
        return FINISHED if self.game.phase == GAME_OVER else PLAYING

    def seat_of(self, token: str) -> int | None:
        """token 對應的座位；不是這間房的 token 時回 None。

        這是「token 即身分」的唯一入口：呼叫端 SHALL NOT 從請求裡讀座位編號。
        """
        for i, s in enumerate(self.seats):
            if s is not None and secrets.compare_digest(s.token, token):
                return i
        return None

    def occupied(self) -> int:
        return sum(1 for s in self.seats if s is not None)


def record(room: Room, raw: list[dict]) -> list[dict]:
    """把引擎剛產生的事件收進房間的事件流，配上序號。回傳新收的那幾則（含序號）。"""
    out = []
    for e in raw:
        out.append({"seq": len(room.events) + 1, **e})
        room.events.append(out[-1])
    return out


def submit(room: Room, seat: int, page: int | None) -> list[dict]:
    """替某個座位出牌，回傳**這個座位看得到**的新事件（空的就表示對手還沒送出）。

    引擎的 `submit_pick` 在雙方都到齊時才 `_resolve_round`，所以「有沒有結算」看事件
    有沒有長出來就知道，不必另外記狀態。`IllegalCommand` 原樣往上拋，由 API 那一層轉
    成帶原因碼的 400。

    收事件與過濾都在這裡，端點拿到的已經是能直接送出去的東西——端點 SHALL NOT 自己去
    碰 `game.log` 或 `room.events`（design 決策 3，test_online 有一條結構性測試釘著）。
    """
    from ..engine.engine import submit_pick
    g = room.game
    before = len(g.log)
    submit_pick(g, seat, page)
    fresh = record(room, g.log[before:])
    room.seen = now()
    return view_events(room, seat, since=fresh[0]["seq"] - 1) if fresh else []


def view_events(room: Room, seat: int, since: int = 0) -> list[dict]:
    """某個座位從 `since` 之後該看到的事件。

    **事件離開房間的唯一出口。** 推送走它，`events?since=N` 的回放也走它——兩條路共用
    同一個過濾（`views.event_view`）是 design 決策 3 的全部重點。今天兩者的內容相同，
    所以分成兩條各自切 `room.events` 的程式碼不會有人看出問題；會出問題的是日後有人加
    一則帶私有資料的事件，想到了推送那條路，沒想到回放那條。
    """
    from .views import event_view
    return [event_view(e, seat) for e in room.events if e["seq"] > since]


def latest_seq(room: Room) -> int:
    """目前最後一則事件的序號。重連的人從這裡知道自己落後多少。"""
    return room.events[-1]["seq"] if room.events else 0


def attach(room: Room, seat: int, conn: Conn) -> None:
    s = room.seats[seat]
    s.conns.add(conn)
    # 回來了就不再是沒有回應。清的是判定本身，不只是計時——spec〈對手沒有回應〉的
    # 「回來就清除判定」釘的是這一句。
    s.gone_since = None
    room.unresponsive[seat] = False
    room.seen = now()


def detach(room: Room, seat: int, conn: Conn) -> None:
    s = room.seats[seat]
    if s is None:
        return
    s.conns.discard(conn)
    if not s.conns and s.gone_since is None:
        s.gone_since = now()


def conns_of(room: Room, seat: int) -> set[Conn]:
    s = room.seats[seat]
    return set(s.conns) if s is not None else set()


def push(room: Room, per_seat) -> None:
    """推給房裡的每一條連線。`per_seat(seat)` 回傳該座位該收到的訊息，回 None 表示不推。

    推給**每一條**連線，包括剛剛送出指令的那個人自己——他的 HTTP 回應裡已經有同樣的
    事件了，所以會收到兩次。這是刻意的：客戶端依序號去重（事件都帶 `seq`），而「同一則
    事件可能從兩條路到達」比「某些情況下不推給自己」好推理得多——後者要在每個呼叫點判斷
    誰是自己，而那正是漏推的來源。
    """
    for i, s in enumerate(room.seats):
        if s is None or not s.conns:
            continue
        msg = per_seat(i)
        if msg is None:
            continue
        for c in list(s.conns):
            c.queue.put_nowait(msg)


def end_match(room: Room, winner: int, reason: str) -> list[dict]:
    """由房間這一層宣告對局結束。回傳新產生的事件（已收進事件流）。

    **為什麼不是引擎做這件事**：`battle-engine`〈對戰長度與勝負判定〉講的是 HP 歸零與
    10 回合——那是**打出來的**結局。棄權與「對手不在了」不是遊戲規則，是房間層的事件，
    和姊妹案把計時器與逾時代打放在 API 層、引擎無感是同一個哲學。

    這裡只用 `Game` 的公開欄位與 `emit`，沒有動到任何規則：沒有任何卡、能力或結算會因為
    這個函式而算出不同的數字。`game_over` 事件多帶一個 `reason`，正常打完的那條沒有它。
    """
    g = room.game
    from ..engine.state import GAME_OVER
    before = len(g.log)
    g.phase = GAME_OVER
    g.winner = winner
    g.draw = False
    g.emit("game_over", winner=winner, reason=reason,
           hps=[p.hp for p in g.players])
    room.outcome = reason
    room.seen = now()
    return record(room, g.log[before:])


def is_unresponsive(room: Room, seat: int) -> bool:
    """這個座位現在是否沒有回應。連著就不是，不管之前離開多久。"""
    s = room.seats[seat]
    if s is None or s.conns:
        return False
    return s.gone_since is not None and now() - s.gone_since >= UNRESPONSIVE_SECONDS


def keep_waiting(room: Room, seat: int) -> None:
    """「繼續等」：清掉這次的判定，並從現在起重新計時。

    重新計時而不是單純清旗標——spec〈對手沒有回應〉說「自那時起再次沒有連線滿 60 秒」。
    只清旗標的話，下一次心跳會立刻又判一次，「繼續等」就等於沒按。
    """
    room.unresponsive[seat] = False
    s = room.seats[seat]
    if s is not None and not s.conns:
        s.gone_since = now()


def refresh_unresponsive(room: Room) -> bool:
    """重算兩個座位的判定，回傳有沒有變。

    只在對局進行中判定：還沒開局時沒有對手可以等，而等待中的牌桌有它自己的規則
    （`game-tables`〈等待中的離開與斷線〉）。
    """
    if room.status != PLAYING:
        return False
    fresh = [is_unresponsive(room, i) for i in range(len(room.seats))]
    if fresh == room.unresponsive:
        return False
    room.unresponsive = fresh
    return True


# 房間表（單行程，見 openspec deployment〈容器化單行程服務〉）。
# 與 `app.py` 的 `_matches` 刻意分開，理由見模組 docstring。
_rooms: dict[str, Room] = {}


def create(deck: Deck, nickname: str | None = None, table: int | None = None) -> Room:
    """建一間房，建房者坐座位 0。對局 SHALL NOT 在這裡開始——要等第二個人。"""
    for _ in range(100):
        code = new_room_code()
        if code not in _rooms:
            break
    else:  # pragma: no cover - 10 億種組合連撞 100 次，先讓它炸比悄悄覆蓋好
        raise RuntimeError("room code space exhausted")
    room = Room(code=code, table=table)
    room.seats[0] = Seat(token=new_token(), deck=deck, nickname=clean_nickname(nickname))
    _rooms[code] = room
    return room


class RoomFull(Exception):
    """房間已滿。呼叫端轉成 409 `room_full`。"""


def join(room: Room, deck: Deck, nickname: str | None = None) -> int:
    """第二個人入座並開局，回傳其座位編號。房間已滿時以 `RoomFull` 回報。

    種子由伺服器取得，**不接受客戶端指定**。`battle-api`〈建立與推進對局〉允許單人
    對局指定種子是為了可重播；在兩個人對打的房間裡，能指定種子就能預知對手會抽到什麼。
    """
    free = next((i for i, s in enumerate(room.seats) if s is None), None)
    if free is None:
        raise RoomFull()
    room.seats[free] = Seat(token=new_token(), deck=deck, nickname=clean_nickname(nickname))
    if room.occupied() == len(room.seats):
        from ..engine.engine import new_game
        room.game = new_game(room.seats[0].deck, room.seats[1].deck,
                             seed=secrets.randbelow(2**31))
    room.seen = now()
    return free


def expired(room: Room) -> bool:
    return now() - room.seen > ROOM_TTL_SECONDS


def abandoned(room: Room) -> bool:
    """對局中但兩個座位都沒有回應——沒有人會回來按任何按鈕了（spec〈雙方都沒有回應〉）。

    這種房間不能靠心跳發現：兩邊都沒有連線，就沒有任何一條 `_ws_pump` 在跑。所以它只能
    在有人來碰的時候、或下一次掃描時被收掉。
    """
    return room.status == PLAYING and all(is_unresponsive(room, i)
                                          for i in range(len(room.seats)))


def get(code: str) -> Room | None:
    """取房間並重新起算生存期。取不到、已過期、或已被丟下的房間都回 None。

    過期與不存在回同一個結果：對客戶端而言那是同一件事，不需要新的處理路徑
    （spec〈房間的生存期〉）。
    """
    room = _rooms.get(code)
    if room is None:
        return None
    if expired(room) or abandoned(room):
        _close(room)
        return None
    room.seen = now()
    return room


def close_all(reason: str) -> int:
    """對每一間房的每一條連線推一則關閉訊息。回傳推了幾條。

    關機時用（`app.py` 的 lifespan）。房間**不刪**：這裡不是在收掉房間，而是在行程死掉
    之前說一聲。房間本來就會隨行程一起消失，再 pop 一次只是多做白工。

    同步、不 await：`Conn.queue` 是 `asyncio.Queue`，`put_nowait` 不碰 I/O，所以走完
    所有連線的時間有界，沒有卡住關機的機會。真正把訊息送出去的是各自的 `_ws_pump`，
    它們在 uvicorn 關閉連線之前還有一輪機會跑。

    送不出去（佇列滿、連線已斷）不處理，也不讓它中斷迴圈——關機是盡力而為，一條推不掉
    不該連累其餘的人，更不該讓關機本身失敗。
    """
    n = 0
    for room in list(_rooms.values()):
        for s in room.seats:
            if s is None:
                continue
            for c in list(s.conns):
                try:
                    c.queue.put_nowait({"type": "closed", "reason": reason})
                except Exception:   # noqa: BLE001 - 關機時不讓任何一條連線擋住其餘的
                    continue
                n += 1
    return n


def _close(room: Room) -> None:
    """刪掉房間並踢掉還連著的人。牌桌的回收由 `game-tables` 那一層接手（第 4 組）。"""
    for s in room.seats:
        if s is None:
            continue
        for c in list(s.conns):
            c.queue.put_nowait({"type": "closed", "reason": "room_gone"})
    _rooms.pop(room.code, None)


def close(room: Room) -> None:
    """關掉房間並告知還連著的人。牌桌的回收走這一條，不走 `delete`。

    `delete` 只是把它從表裡拿掉，還連著的人會對著一間已經不存在的房間繼續等——
    而他們在等的那件事永遠不會發生。
    """
    _close(room)


def sweep() -> list[Room]:
    """掃掉過期與被丟下的房間，回傳被收掉的那些。

    只在建房與查線上人數時呼叫，不在每次出牌時掃——出牌很頻繁，掃全表是白費的 O(n)
    （與單人對局的 `_evict_expired` 同一個理由）。沒有人來碰的房間由這裡收，有人來碰的
    由 `get` 當場收。
    """
    dead = [r for r in _rooms.values() if expired(r) or abandoned(r)]
    for r in dead:
        _close(r)
    return dead


def peek(code: str) -> Room | None:
    """取房間但**不**重新起算生存期。給回收與統計用，免得掃一次表就把全部續命。"""
    return _rooms.get(code)


def delete(code: str) -> None:
    _rooms.pop(code, None)


def all_rooms() -> list[Room]:
    """目前所有房間。給線上人數與回收用；同樣不碰 `seen`。"""
    return list(_rooms.values())


def clear() -> None:
    """清空。給測試用——房間不持久化，正式執行時沒有人需要呼叫它。"""
    _rooms.clear()
