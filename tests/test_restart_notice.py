"""關機前說一句（announce-server-restart）。

對局只活在行程記憶體裡，行程一換就全數不見。保住對局不在範圍內（`TODO.md` §4 已評估並
記為刻意不做）——這個檔案測的是另一件事：**玩家被告知的內容是對的**。

兩條路：
- 連線中的客戶端在關機前收到一則帶原因的關閉通知（`rooms.close_all`，由 lifespan 呼叫）。
- 沒有長連線的單人對戰靠 boot id：客戶端記下開局時的值，查不到對局時比對一次。

另外釘住一件**沒有**改變的事：404 `match_not_found` 原封不動。`battle-api`〈對局的生存期〉
明寫「SHALL NOT 另立一種錯誤碼」，而 boot id 走的是 `/api/meta`，不是錯誤碼。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from golden.api import rooms, tables
from golden.api.app import BOOT_ID, app
from golden.engine.deck import load_deck

ROOT = Path(__file__).resolve().parents[1]
client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_rooms():
    tables.reset()
    rooms.clear()
    yield
    tables.reset()
    rooms.clear()


def _deck(name="gash"):
    return load_deck(name)


def _drain(conn):
    out = []
    while not conn.queue.empty():
        out.append(conn.queue.get_nowait())
    return out


# ---------- boot id ----------

def test_the_meta_endpoint_reports_a_boot_id():
    """中繼資訊端點 SHALL 回報 boot id。"""
    got = client.get("/api/meta").json()
    assert got.get("boot_id") == BOOT_ID
    assert re.fullmatch(r"[0-9a-f]{16}", got["boot_id"]), f"boot id 格式不對：{got['boot_id']!r}"


def test_the_boot_id_is_stable_within_one_process():
    """同一個行程內多次查詢 SHALL 得到相同的 boot id。"""
    first = client.get("/api/meta").json()["boot_id"]
    for _ in range(3):
        assert client.get("/api/meta").json()["boot_id"] == first


def test_the_boot_id_differs_after_a_restart():
    """重啟後 SHALL 與重啟前不同。

    真的起兩個行程來問，不用 `importlib.reload`——reload 會把同一個模組換掉，
    連帶影響這一輪其他測試手上的 `app`。重啟本來就是行程層級的事，就用行程來測。
    """
    code = "from golden.api.app import BOOT_ID; print(BOOT_ID)"
    seen = []
    for _ in range(2):
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr
        seen.append(r.stdout.strip())
    assert seen[0] != seen[1], f"兩次啟動拿到同一個 boot id：{seen[0]}"


def test_the_boot_id_says_nothing_about_the_deployment():
    """boot id SHALL NOT 洩漏部署資訊——它只需要不同，不需要有意義。"""
    import socket
    import time
    got = client.get("/api/meta").json()["boot_id"]
    assert socket.gethostname() not in got
    # 不是啟動時刻：十六進位的秒級時戳會以當前的 epoch 前綴開頭
    assert not got.startswith(format(int(time.time()), "x")[:5])


# ---------- 關機前的通知 ----------

def test_connected_clients_are_told_before_the_server_goes_down():
    """關機前，連線中的客戶端 SHALL 收到一則指出是伺服器關機的關閉通知。"""
    room = rooms.create(_deck("gash"))
    rooms.join(room, _deck("tio"))
    conns = [rooms.Conn() for _ in (0, 1)]
    for seat, c in enumerate(conns):
        rooms.attach(room, seat, c)
    for c in conns:
        _drain(c)

    sent = rooms.close_all("server_restart")
    assert sent == 2, f"推了 {sent} 條，預期兩個座位各一條"
    for seat, c in enumerate(conns):
        msgs = _drain(c)
        assert {"type": "closed", "reason": "server_restart"} in msgs, (
            f"座位 {seat} 沒收到關機通知，只有 {msgs}")


def test_the_notice_does_not_remove_the_rooms():
    """通知 SHALL NOT 改變任何對局狀態——房間隨行程一起消失，不必先刪。"""
    room = rooms.create(_deck("gash"))
    rooms.join(room, _deck("tio"))
    rooms.close_all("server_restart")
    assert rooms.get(room.code) is not None, "關機通知把房間刪掉了"


def test_shutting_down_with_nobody_connected_is_fine():
    """沒有任何連線時 SHALL 照常關機。"""
    assert rooms.close_all("server_restart") == 0
    rooms.create(_deck("gash"))            # 有房但沒人連著
    assert rooms.close_all("server_restart") == 0


def test_the_lifespan_sends_the_notice_on_shutdown():
    """lifespan 的 shutdown 段 SHALL 送出通知——不是只有函式對，接線也要對。"""
    with TestClient(app):
        room = rooms.create(_deck("gash"))
        rooms.join(room, _deck("tio"))
        conn = rooms.Conn()
        rooms.attach(room, 0, conn)
        _drain(conn)
    # 離開 context ＝ 跑 lifespan 的 shutdown
    assert {"type": "closed", "reason": "server_restart"} in _drain(conn), (
        "lifespan 結束了，但連線沒收到關機通知——shutdown 段沒接上？")


# ---------- 沒有被改變的事 ----------

def test_a_missing_match_still_answers_exactly_as_before():
    """404 `match_not_found` SHALL 原封不動（`battle-api`〈對局的生存期〉）。

    分辨重啟靠的是 `/api/meta` 的 boot id，不是錯誤碼。錯誤碼分不出「過期」與
    「從不存在」是刻意的，這條就是釘住那件事沒有被順手改掉。
    """
    r = client.post("/api/pick/nope", json={"page": 0})
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["code"] == "match_not_found"
    assert "boot_id" not in detail and "reason" not in detail, (
        f"404 的內容被加了東西：{detail}")
