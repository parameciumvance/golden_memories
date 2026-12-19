"""Task 6.1 / 6.2 / 6.3：FastAPI 服務契約、視角過濾、meta 與靜態托管。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from golden.api.app import app

client = TestClient(app)


def _new():
    r = client.post("/api/new", json={"deck": "gash", "opponent_deck": "tio", "seed": 1})
    assert r.status_code == 200, r.text
    return r.json()


def test_new_returns_snapshot():
    data = _new()
    assert "match_id" in data
    snap = data["snapshot"]
    assert snap["round"] == 1
    assert snap["you"]["hp"] > 0 and snap["opponent"]["hp"] > 0
    assert snap["awaiting_you"] is True
    assert len(snap["candidates"]) >= 1


def test_pick_advances_and_returns_events():
    data = _new()
    mid = data["match_id"]
    idx = data["snapshot"]["candidates"][0]["index"]
    r = client.post(f"/api/pick/{mid}", json={"page": idx})
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body["events"], list) and body["events"]
    assert "reveal" in {e["kind"] for e in body["events"]}


def test_illegal_pick_rejected():
    data = _new()
    mid = data["match_id"]
    r = client.post(f"/api/pick/{mid}", json={"page": 999})
    assert r.status_code == 400


def test_full_match_via_api_completes():
    data = _new()
    mid = data["match_id"]
    snap = data["snapshot"]
    for _ in range(60):
        if snap["over"]:
            break
        if snap["awaiting_you"]:
            idx = snap["candidates"][0]["index"] if snap["candidates"] else None
            snap = client.post(f"/api/pick/{mid}", json={"page": idx}).json()["snapshot"]
        else:
            snap = client.get(f"/api/state/{mid}").json()["snapshot"]
    assert snap["over"] is True
    assert snap["winner"] in (0, 1) or snap["draw"]


def test_perspective_hides_opponent_hidden_info():
    snap = _new()["snapshot"]
    opp = snap["opponent"]
    # 只暴露 pool_count，不暴露 pool 內容/pending/set 內容
    assert "pool" not in opp
    assert "pending_round" not in opp and "pending_start" not in opp
    assert "set_slot" not in opp
    assert "pool_count" in opp


def test_meta_and_static():
    meta = client.get("/api/meta").json()
    assert meta["version"]
    assert len(meta["decks"]) >= 2
    # 靜態首頁
    r = client.get("/")
    assert r.status_code == 200 and "Golden Memories" in r.text
    # 卡圖未安裝時 404（不應 500）
    r2 = client.get("/assets/cards/01-001L.jpg")
    assert r2.status_code in (200, 404)


def test_meta_says_the_crit_numbers_are_invented():
    """`/api/meta` SHALL 帶出自訂規則數值，並明說那是自訂的。

    会心率、倍率、回避率是本專案編的（原作停服後查不到，見 design 決策 13）。
    只寫在 repo 裡不夠——玩的人看得到那些數字造成的結果，就該看得到那句話。
    """
    r = client.get("/api/meta").json()["house_rules"]
    assert r["invented"] is True
    assert "自訂" in r["note"] and "不是原作數值" in r["note"]
    assert set(r) >= {"crit_base_rate_percent", "crit_damage_percent",
                      "evasion_base_rate_percent"}
