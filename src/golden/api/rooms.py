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


@dataclass
class Seat:
    """一個座位：誰坐在這裡、用什麼牌組。"""

    token: str
    deck: Deck
    nickname: str | None = None
    # 這個座位目前的連線。推送、線上人數與〈對手沒有回應〉都讀它（第 2、3 組任務）。
    conns: set = field(default_factory=set)


@dataclass
class Room:
    """一間房。包著一局引擎對局，加上「誰是誰」與「上次被碰是什麼時候」。"""

    code: str
    seats: list[Seat | None] = field(default_factory=lambda: [None, None])
    game: Game | None = None
    seen: float = field(default_factory=now)
    # 這間房屬於哪一張牌桌（第 4 組任務）。None 表示朋友房。
    table: int | None = None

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


def get(code: str) -> Room | None:
    """取房間並重新起算生存期。取不到時回 None，由呼叫端決定回什麼。"""
    room = _rooms.get(code)
    if room is not None:
        room.seen = now()
    return room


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
