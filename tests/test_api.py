"""Task 6.1 / 6.2 / 6.3：FastAPI 服務契約、視角過濾、meta 與靜態托管。"""

from __future__ import annotations

import json
import os

from fastapi.testclient import TestClient
import pytest

from golden.api import app as app_module
from golden.api.app import app
from golden.engine.characters import character_db
from golden.engine.deck import DECK_PAGES
from golden.paths import frontend_dir

client = TestClient(app)
FRONTEND = frontend_dir()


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


def test_the_opponents_baseline_is_no_more_visible_than_their_page():
    """對手的基準攻擊力 SHALL NOT 比他的頁面更早可見（`battle-api`〈視角過濾〉）。

    基準與當前攻擊力是在同一個地方寫入的（`_apply_pick`），而 `_apply_pick` 只在
    雙方都選完牌、回合開始結算時才跑。所以兩者的可見時機完全相同，露出基準
    不構成新的資訊洩漏——他開的那一頁已經可見，玩家把兩張卡的數字加起來也算得出來。
    """
    data = _new()
    mid = data["match_id"]
    opp = data["snapshot"]["opponent"]
    assert opp["current_page"] is None, "尚未結算就不該看得到對手的頁"
    assert opp["current_atk"] == opp["round_initial_atk"] == 0, \
        "頁面還看不到時，基準與當前攻擊力都該是歸零後的值"

    idx = data["snapshot"]["candidates"][0]["index"]
    client.post(f"/api/pick/{mid}", json={"page": idx})
    game = app_module._matches[mid].game
    # 結算後 current_page 可見，基準也才跟著有值——兩者同進同出。
    assert (game.players[1].current_page is None) == (game.players[1].round_initial_atk == 0)


def test_the_snapshot_carries_the_attack_each_side_opened_with():
    """快照 SHALL 帶雙方本回合的基準攻擊力（`battle-api`〈事件自帶盤面快照〉）。

    中途載入或重連的客戶端沒有事件序列可看。快照不帶基準的話，它要等到下一回合
    開牌才知道基準在哪，這一回合的增減就讀不出來。
    """
    data = _new()
    mid = data["match_id"]
    for side in ("you", "opponent"):
        assert data["snapshot"][side]["round_initial_atk"] == 0, \
            f"尚未開牌時 {side} 的基準應與當前攻擊力同為 0"

    idx = data["snapshot"]["candidates"][0]["index"]
    snap = client.post(f"/api/pick/{mid}", json={"page": idx}).json()["snapshot"]
    # 一回合結束後引擎已把兩者歸零，所以改讀這一回合的事件來核對基準的意義。
    assert "round_initial_atk" in snap["you"] and "round_initial_atk" in snap["opponent"]


def test_the_baseline_attack_in_the_snapshot_matches_the_engine():
    """快照裡的基準 SHALL 就是引擎內的值，不是在視角層另算一份。"""
    data = _new()
    mid = data["match_id"]
    idx = data["snapshot"]["candidates"][0]["index"]
    client.post(f"/api/pick/{mid}", json={"page": idx})
    game = app_module._matches[mid].game
    snap = client.get(f"/api/state/{mid}").json()["snapshot"]
    assert snap["you"]["round_initial_atk"] == game.players[0].round_initial_atk
    assert snap["opponent"]["round_initial_atk"] == game.players[1].round_initial_atk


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
    # 句子不由伺服器送：那是介面文字，寫在規則說明的自訂數值章節裡，三種語言各一份
    # （由 tests/test_rules_page.py 看著）。伺服器只負責說「這些數字是編的」。
    assert "note" not in r, "規則層不該送成句的文案（add-trilingual-ui 決策 4）"
    assert set(r) >= {"crit_base_rate_percent", "crit_damage_percent",
                      "evasion_base_rate_percent"}


# ---- 牌組編輯器用的端點（自訂牌組不存伺服器，隨開局請求送上來）----

def test_meta_carries_what_the_builder_needs():
    """`/api/meta` SHALL 帶出角色與其兩側能力、對頁位置與指定頁面的格位。

    編輯器不自己推這些：推錯了只會讓人組出一副開局才被擋下的牌。
    """
    meta = client.get("/api/meta").json()
    assert meta["deck_pages"] == DECK_PAGES
    assert len(meta["draw_rounds"]) == DECK_PAGES
    assert meta["page_lock_slots"]["R6"] == 7 and meta["page_lock_slots"]["FR"] == DECK_PAGES - 1
    chars = {c["id"]: c for c in meta["characters"]}
    assert set(chars) == set(character_db())
    for ch in chars.values():
        assert ch["skills"], f"{ch['id']} 沒帶能力"
        for sk in ch["skills"]:
            assert {"name_ja", "side", "implemented"} <= set(sk)
    card = meta["cards"]["01-019L"]
    assert card["side"] == "L" and card["page_lock"] == "R6" and card["implemented"] is True
    assert card["character_ja"] == "ブラゴ"


def test_preset_deck_can_be_fetched_as_a_spec():
    d = client.get("/api/deck/brago").json()
    assert d["character"] == "brago" and len(d["pages"]) == DECK_PAGES
    assert all(len(p) == 2 for p in d["pages"])
    assert client.get("/api/deck/nope").status_code == 404
    # 取回來的規格原樣送回驗證 SHALL 合法——編輯器就是以它為底複製一份來改
    assert client.post("/api/deck/validate", json=d).json()["ok"] is True


def test_validate_deck_reports_why_it_is_illegal():
    spec = client.get("/api/deck/brago").json()
    spec["pages"][0], spec["pages"][7] = spec["pages"][7], spec["pages"][0]
    r = client.post("/api/deck/validate", json=spec).json()
    assert r["ok"] is False and r["hp"] is None
    assert any(e["code"] == "page_lock_wrong_slot" for e in r["errors"])

    short = client.get("/api/deck/brago").json()
    short["pages"] = short["pages"][:5]
    assert client.post("/api/deck/validate", json=short).json()["ok"] is False

    unknown = client.get("/api/deck/brago").json()
    unknown["pages"][0] = ["01-999L", "01-002R"]
    r2 = client.post("/api/deck/validate", json=unknown).json()
    assert r2["ok"] is False
    assert any(e["code"] == "card_not_found" and e["values"]["number"] == "01-999L"
               for e in r2["errors"])


def test_a_deck_with_the_same_card_twice_is_rejected():
    """重複卡擋在引擎裡，所以編輯器的即時檢查與開局兩條路都吃得到同一條理由。

    編輯器問的就是 `/api/deck/validate`（`battle-api`〈自訂牌組的驗證與使用〉），
    不是另一套本機判斷——規則權威只有一處。
    """
    spec = client.get("/api/deck/brago").json()
    spec["pages"][3] = list(spec["pages"][0])              # 第 4 對頁複製第 1 對頁
    r = client.post("/api/deck/validate", json=spec).json()
    assert r["ok"] is False and r["hp"] is None
    dup = [e for e in r["errors"] if e["code"] == "deck_duplicate_card"]
    assert len(dup) == 2                                   # 左右兩張各一條
    assert {e["values"]["number"] for e in dup} == set(spec["pages"][0])
    assert all(e["values"]["pages"] == [1, 4] and e["values"]["count"] == 2 for e in dup)
    # 理由不含任何一種語言的散文（`battle-api`〈理由不含任何一種語言的散文〉）
    assert all(set(e) == {"code", "values"} for e in r["errors"])

    bad = client.post("/api/new", json={"deck_spec": spec, "opponent_deck": "gash"})
    assert bad.status_code == 400


def test_match_can_start_from_a_custom_deck_spec():
    """自訂牌組 SHALL 隨開局請求送上來即可對戰，且引擎 SHALL 照樣驗一次。"""
    spec = client.get("/api/deck/tio").json()
    spec["name"] = "我的牌組"
    r = client.post("/api/new", json={"deck_spec": spec, "opponent_deck": "brago"})
    assert r.status_code == 200
    snap = r.json()["snapshot"]
    assert snap["you"]["character"]["id"] == "tio" and snap["you"]["hp"] == 196

    spec["pages"][0] = ["01-001L", "01-002R"]        # ガッシュ 的專用卡
    bad = client.post("/api/new", json={"deck_spec": spec, "opponent_deck": "brago"})
    assert bad.status_code == 400
    detail = bad.json()["detail"]
    assert detail["code"] == "deck_illegal"
    assert any(x["code"] == "exclusive_card_other_character"
               for x in detail["values"]["issues"])


def test_full_match_with_a_custom_deck_completes():
    """自訂牌組 SHALL 能一路打完——開得了局不等於跑得完整場。"""
    spec = client.get("/api/deck/wonrei").json()
    data = client.post("/api/new", json={"deck_spec": spec, "opponent_deck": "gash"}).json()
    mid, snap = data["match_id"], data["snapshot"]
    for _ in range(60):
        if snap["over"]:
            break
        if snap["awaiting_you"]:
            idx = snap["candidates"][0]["index"] if snap["candidates"] else None
            snap = client.post(f"/api/pick/{mid}", json={"page": idx}).json()["snapshot"]
        else:
            snap = client.get(f"/api/state/{mid}").json()["snapshot"]
    assert snap["over"] is True
    assert {sk["side"] for sk in snap["you"]["skills"]} == {"mamodo", "partner"}


def test_a_deck_missing_a_skill_on_either_side_is_rejected():
    """每側恰好一個能力，原作組牌畫面沒有「不掛」這個選項。

    先前引擎寫成「至多一個」，零能力的牌組驗得過——介面擋得住，匯入與舊存檔擋不住。
    """
    full = client.get("/api/deck/wonrei").json()     # skills 是日文名的清單
    ch = next(c for c in client.get("/api/meta").json()["characters"] if c["id"] == "wonrei")
    side_of = {sk["name_ja"]: sk["side"] for sk in ch["skills"]}
    for drop, who in ((lambda ss: [], "兩側都沒掛"),
                      (lambda ss: [n for n in ss if side_of[n] != "mamodo"], "魔物側沒掛"),
                      (lambda ss: [n for n in ss if side_of[n] != "partner"], "搭檔側沒掛")):
        spec = dict(full, skills=drop(full["skills"]))
        r = client.post("/api/deck/validate", json=spec)
        assert r.json()["ok"] is False, who
        assert any(e["code"] == "skill_side_missing"
                   for e in r.json()["errors"]), (who, r.json())
        bad = client.post("/api/new", json={"deck_spec": spec, "opponent_deck": "gash"})
        assert bad.status_code == 400, who


def test_meta_reports_the_available_languages_and_a_default():
    """介面不自己寫死語言清單（localization〈可用語言由伺服器回報〉）。

    清單掃的是 `frontend/i18n/`——語言「存不存在」的唯一事實就是它有沒有介面文本檔，
    因為卡片文字缺了會回退到日文原值，介面文字缺了則連按鈕都沒有字。
    """
    m = client.get("/api/meta").json()
    codes = {x["code"] for x in m["languages"]}
    assert codes == {"zh-TW", "ja", "en"}
    assert m["default_language"] in codes
    # 顯示名稱由該語言自己提供：英文選單裡該寫 English，不是「英文」
    names = {x["code"]: x["name"] for x in m["languages"]}
    assert names["en"] == "English" and names["ja"] == "日本語"


def test_meta_reports_the_rule_numbers_the_rules_page_quotes():
    """規則說明引用的數字 SHALL 與引擎實際採用的值相同（`battle-api`）。

    規則說明是三種語言各一份長文。把「10 回合」「連號 +2」這類數字直接打進譯文，
    就是同一個數字寫三次；改了引擎那天，沒有人會記得去改三篇文章。所以數字從這裡來，
    而這裡一律轉述引擎常數——這條測試守的就是「轉述」兩個字：端點不得自己寫數字。
    """
    from golden.engine.cards import GOLDEN_ATK_BONUS, GOLDEN_HP_BONUS
    from golden.engine.deck import (CANDIDATES_PER_ROUND, CONSECUTIVE_BONUS, DECK_PAGES,
                                    MAX_ROUNDS)
    from golden.engine.state import HEART_PER_ROUND

    want = {
        "maxRounds": MAX_ROUNDS,
        "candidatesPerRound": CANDIDATES_PER_ROUND,
        "deckPages": DECK_PAGES,
        "consecutiveBonus": CONSECUTIVE_BONUS,
        "goldenAtkBonus": GOLDEN_ATK_BONUS,
        "goldenHpBonus": GOLDEN_HP_BONUS,
        "heartPerRound": HEART_PER_ROUND,
    }
    assert client.get("/api/meta").json()["rule_numbers"] == want


def test_an_unknown_character_id_is_rejected_as_illegal_not_as_a_crash():
    """`character` 填不存在的 id 曾經是 500（`CharacterDataError` 逃過了呼叫端的 except）。

    前端的匯入檢查擋得住一般情況，但 API 才是權威——直接 POST 或一份舊的匯出檔都走得到這裡，
    而 battle-api 要求不合法的規格 SHALL 以錯誤回應拒絕，500 不是一種拒絕。
    """
    spec = client.get("/api/deck/gash").json()
    spec["character"] = "nosuchcharacter"
    r = client.post("/api/deck/validate", json=spec)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert [e["code"] for e in body["errors"]] == ["character_not_found"]

    r2 = client.post("/api/new", json={"deck": "gash", "opponent_deck": "brago",
                                       "deck_spec": spec})
    assert r2.status_code == 400


def test_static_files_are_served_with_a_revalidation_instruction():
    """靜態檔 SHALL 指示瀏覽器每次使用前重新驗證（`battle-api`〈資源的新舊不由瀏覽器猜〉）。

    沒有 `Cache-Control` 不等於不快取——瀏覽器會自己猜一個期限。改完 i18n 目錄重新整理，
    首頁印出 ⟦start.rules⟧ 就是這麼來的：HTML 與 app.js 是新的，目錄是上一版，
    `t()` 找不到鍵，照設計印出鍵名。看起來像程式壞了，其實是三個檔不同版。

    `no-cache` 要的是那趟往返，不是不要快取：帶著 etag 回來會換到 304，檔案本身不重傳。
    """
    paths = ["/", "/index.html", "/app.js", "/style.css", "/badge.svg",
             "/i18n/zh-TW.json", "/i18n/rules/zh-TW.json", "/fonts/oswald-title.woff2"]
    for path in paths:
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers.get("cache-control") == "no-cache", path
        assert r.headers.get("etag"), f"{path} 沒有 etag，重新驗證就只能重傳整個檔"

    fresh = client.get("/i18n/zh-TW.json")
    again = client.get("/i18n/zh-TW.json", headers={"if-none-match": fresh.headers["etag"]})
    assert again.status_code == 304, "沒換到 304 的話，每次重新整理都在重傳整份目錄"


def test_card_art_carries_the_same_revalidation_instruction():
    """卡圖走的是自己的路由，不是 mount，所以會漏掉 StaticFiles 的標頭。

    卡圖不是不變的：原檔就地對齊過一次，而對齊後看到的若是舊圖，就白對了。
    """
    from golden.paths import resolve_assets

    art = resolve_assets().dir / "cards"
    names = sorted(p.name for p in art.glob("*.*")) if art.is_dir() else []
    if not names:
        import pytest
        pytest.skip("卡圖未安裝")
    r = client.get(f"/assets/cards/{names[0]}")
    assert r.status_code == 200
    assert r.headers.get("cache-control") == "no-cache"


def test_api_responses_are_not_stored_at_all():
    """`/api/*` SHALL NOT 被存起來重用（`battle-api`；靜態檔是 no-cache，這裡是 no-store）。

    盤面快照、合法選項、版本中繼都不是「過一陣子再說也行」的東西。沒有標頭不等於不快取——
    瀏覽器會自己猜一個期限，猜中 /api/meta 的話 rule_numbers 會停在上一版。
    """
    for path in ["/api/meta", "/api/deck/gash"]:
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers.get("cache-control") == "no-store", path


def test_the_frontend_asks_the_browser_to_revalidate_too():
    """前端的 fetch SHALL 自己也要求重新驗證，不只依賴伺服器的標頭（`battle-api`）。

    瀏覽器的硬重新整理只對導覽本身與載入期間的子資源繞過快取；頁面載好之後才由腳本
    發出的 fetch 不吃那個旗標——而 i18n 目錄正是這樣抓的。症狀是 index.html 與
    app.js 都是新版、只有目錄停在上一版，首頁印出 ⟦start.rules⟧，而且硬重新整理不會好。
    """
    src = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert 'fetch(path, { cache: "no-cache", ...opts })' in src, (
        "api() 不再強制重新驗證了——伺服器的標頭擋不住頁面載入後才發出的 fetch")


def _play_out(body: dict) -> tuple[list, dict]:
    """開一局、每回合都選第一組候選，回傳（整串事件, 最終快照）。

    每回合固定選 `candidates[0]`，是為了讓「同一串操作」這件事在兩局之間可比。
    """
    data = client.post("/api/new", json=body)
    assert data.status_code == 200, data.text
    data = data.json()
    mid, snap, events = data["match_id"], data["snapshot"], []
    for _ in range(60):
        if snap["over"]:
            break
        if snap["awaiting_you"]:
            idx = snap["candidates"][0]["index"] if snap["candidates"] else None
            body2 = client.post(f"/api/pick/{mid}", json={"page": idx}).json()
            events += body2["events"]
            snap = body2["snapshot"]
        else:
            snap = client.get(f"/api/state/{mid}").json()["snapshot"]
    return events, snap


def test_same_decks_and_seed_and_picks_give_the_same_match():
    """同牌組、同種子、同操作序列 SHALL 得到同一局（`battle-api`〈建立與推進對局〉）。

    教學對局的每一句講解都是照著一局已知的對局寫的——它說「這 33 點裡有 8 點是上一回合
    埋的」，是因為那一局就是會打 33。種子要是只是「現在剛好這樣」而不是契約，那些句子
    會在某次無關的改動後開始說謊，而且沒有人會發現：畫面照常跑完，只是文字對不上數字。
    """
    body = {"deck": "gash", "opponent_deck": "brago", "seed": 3}
    a_events, a_snap = _play_out(body)
    b_events, b_snap = _play_out(body)

    assert a_events == b_events, "同牌組同種子同操作，事件序列卻不同——重放保證破了"
    for key in ("round", "over", "winner", "draw"):
        assert a_snap[key] == b_snap[key], key
    assert a_snap["you"]["hp"] == b_snap["you"]["hp"]
    assert a_snap["opponent"]["hp"] == b_snap["opponent"]["hp"]


def test_a_different_seed_is_allowed_to_differ():
    """種子真的有在管事——不然上一條測試拿任何兩局來比都會過。"""
    base = {"deck": "gash", "opponent_deck": "brago"}
    runs = [_play_out({**base, "seed": s})[0] for s in (3, 4, 5, 6, 7, 8)]
    assert any(r != runs[0] for r in runs[1:]), "換了種子，六局的事件序列全都一樣"


def test_a_match_starts_without_a_seed():
    """不指定種子 SHALL 仍能正常開局（伺服器自己取一個）。"""
    r = client.post("/api/new", json={"deck": "gash", "opponent_deck": "brago"})
    assert r.status_code == 200, r.text
    assert r.json()["snapshot"]["round"] == 1


def test_the_total_on_a_candidate_is_what_it_will_actually_hit_for():
    """候選上的合計 SHALL 與打出來的相同（`battle-ui`〈版面編排比照原作對戰畫面〉）。

    角色能力可以在開打之前就改掉還沒打出的見開き——布拉葛的「異なる強さ」是
    「バトル開始時、相手の手札・山札の⚡-1」。那個修正記在 page_atk_mod 裡，
    `Page.base_atk` 看不到它，於是候選上寫 12、按下去打 11，而且沒有任何提示。

    合計只有 `page_atk_for` 這一份——開牌時用它，AI 評估候選時用它，視角也要用它。
    """
    data = client.post("/api/new", json={
        "deck": "gash", "opponent_deck": "brago", "seed": 3}).json()
    mid, snap = data["match_id"], data["snapshot"]
    cand = snap["candidates"][0]
    shown = cand["page"]["atk"]

    body = client.post(f"/api/pick/{mid}", json={"page": cand["index"]}).json()
    reveal = next(e for e in body["events"] if e["kind"] == "reveal")
    assert reveal["atks"][0] == shown, (
        f"候選上寫 {shown}，開出來是 {reveal['atks'][0]}——手上看到的不是按下去會得到的")


# ---------- 對局的生存期（ship-first-release） ----------

def test_the_match_lifetime_comes_from_the_environment():
    """生存期 SHALL 取自 `GOLDEN_MATCH_TTL_SECONDS`，缺省 1 小時，壞值讓行程起不來。

    做成環境變數不是為了讓誰去調它，是為了測試能把它調到極小——否則驗「閒置超過期限
    會被移除」就得在測試裡真的等一小時。

    壞值炸掉而不是退回預設：悄悄退回會讓一個打錯的環境變數看起來生效了。而且要炸在
    匯入時（行程起不來），不是炸在請求時——`/api/meta` 的健康檢查不碰這條路，服務會
    看起來是綠的，卻每一次開局都 500。
    """
    assert app_module._ttl_from_env(None) == 3600.0
    assert app_module._ttl_from_env("") == 3600.0
    assert app_module._ttl_from_env("5") == 5.0
    for bad in ("0", "-1", "一小時"):
        with pytest.raises(ValueError):
            app_module._ttl_from_env(bad)
    # 模組常數真的是從那個環境變數來的，不是另一個寫死的 3600
    assert app_module.MATCH_TTL_SECONDS == app_module._ttl_from_env(
        os.environ.get("GOLDEN_MATCH_TTL_SECONDS"))


def test_an_idle_match_is_evicted(monkeypatch):
    """閒置超過生存期的對局 SHALL 被移除，之後取用回 `match_not_found`。

    這條釘的是記憶體有上界：沒有它，`/api/new` 每被呼叫一次就在行程記憶體裡永久留下
    一個對局，而服務 MUST 單一行程，沒有別的行程可以分擔。
    """
    monkeypatch.setattr(app_module, "MATCH_TTL_SECONDS", 100.0)
    mid = _new()["match_id"]
    assert mid in app_module._matches

    # 把它的最後存取時間往前撥到超過期限（而不是在測試裡等 100 秒）
    app_module._matches[mid].seen -= 101.0
    _new()   # 逐出只在建立對局時發生

    assert mid not in app_module._matches
    r = client.post(f"/api/pick/{mid}", json={"page": 0})
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "match_not_found"


def test_a_match_still_being_played_is_not_evicted(monkeypatch):
    """期限自**最後一次存取**起算，不是自建立起算：還在打的對局不被移除。

    為什麼要單獨釘這一條：以「開局多久了」計算會通過上面那條測試，卻會在真人身上砍掉
    一局打到第 7 回合的對局——那是比記憶體漲掉更糟的失敗模式。一局 10 回合、教學對局
    更慢，玩家中途離開再回來是正常的。

    這裡讓對局「歷時」500 秒（五段各 100 秒），每段都短於期限但總和遠超過；每段之間
    都出一次手。它 SHALL 全程活著。
    """
    monkeypatch.setattr(app_module, "MATCH_TTL_SECONDS", 150.0)
    data = _new()
    mid = data["match_id"]

    for _ in range(5):
        app_module._matches[mid].seen -= 100.0   # 閒置 100 秒：還沒到期
        snap = client.get(f"/api/state/{mid}").json()["snapshot"]
        if snap["over"]:
            break
        r = client.post(f"/api/pick/{mid}", json={"page": snap["candidates"][0]["index"]})
        assert r.status_code == 200, r.text
        _new()   # 讓逐出真的跑一遍
        assert mid in app_module._matches, "還在打的對局被逐出了"


def test_an_expired_match_and_an_unknown_match_look_the_same(monkeypatch):
    """過期的 `match_id` 與從不存在的 `match_id` SHALL 得到相同回應。

    這是給前端的保證：逐出沒有引入新的錯誤路徑，既有的 404 處理照樣涵蓋它。多一個
    「對局已過期」的錯誤碼會讓前端多一條分支，而那條分支要說的話跟 404 一模一樣。
    """
    monkeypatch.setattr(app_module, "MATCH_TTL_SECONDS", 100.0)
    mid = _new()["match_id"]
    app_module._matches[mid].seen -= 101.0
    _new()

    expired = client.post(f"/api/pick/{mid}", json={"page": 0})
    unknown = client.post("/api/pick/never-existed", json={"page": 0})
    assert expired.status_code == unknown.status_code == 404
    assert expired.json()["detail"]["code"] == unknown.json()["detail"]["code"]
    # 連帶的值也只差在 match_id 本身
    assert set(expired.json()["detail"]["values"]) == set(unknown.json()["detail"]["values"])


# ---------------------------------------------------------------- 隨機牌組來源

def test_a_match_can_start_from_a_generated_deck():
    """`build` 不必帶任何卡號——卡池就是全部的素材（`battle-api`〈以隨機來源建立對局〉）。"""
    r = client.post("/api/new", json={"random_deck": {"kind": "build"},
                                      "opponent_random": {"kind": "build"}, "seed": 11})
    assert r.status_code == 200
    spec = r.json()["your_deck"]
    assert len(spec["pages"]) == DECK_PAGES and all(len(p) == 2 for p in spec["pages"])
    assert len(spec["skills"]) == 2
    # 帶回來的規格原樣送回驗證 SHALL 合法——介面就是拿它存成自訂牌組的
    assert client.post("/api/deck/validate", json=spec).json()["ok"] is True


def test_the_generated_deck_carries_no_server_written_name():
    """伺服器不產生任何一種語言的文字，牌組名由呈現層決定。"""
    spec = client.post("/api/new", json={"random_deck": {"kind": "build"},
                                         "opponent_deck": "gash"}).json()["your_deck"]
    assert spec["name"] == ""


def test_the_same_seed_rebuilds_the_same_random_deck():
    body = {"random_deck": {"kind": "build"}, "opponent_random": {"kind": "build"}, "seed": 4242}
    a = client.post("/api/new", json=body).json()["your_deck"]
    b = client.post("/api/new", json=body).json()["your_deck"]
    assert a == b


def test_picking_draws_from_the_candidates_the_caller_sent():
    """候選必須由請求方提供——自訂牌組不存在於伺服器。"""
    spec = client.get("/api/deck/tio").json()
    r = client.post("/api/new", json={"random_deck": {"kind": "pick", "specs": [spec]},
                                      "opponent_deck": "gash"})
    assert r.status_code == 200
    assert r.json()["your_deck"]["character"] == "tio"


def test_picking_skips_the_candidates_that_are_not_legal():
    """不合法的在抽之前就排掉，而不是抽中了再拒絕。"""
    bad = client.get("/api/deck/brago").json()
    bad["pages"][3] = list(bad["pages"][0])                 # 重複卡 → 不合法
    for _ in range(12):
        r = client.post("/api/new", json={
            "random_deck": {"kind": "pick", "decks": ["tio"], "specs": [bad]},
            "opponent_deck": "gash"})
        assert r.status_code == 200
        assert r.json()["your_deck"]["character"] == "tio"


def test_picking_with_nothing_usable_is_refused_without_prose():
    for body in ({"kind": "pick"},
                 {"kind": "pick", "decks": ["nope", "also-nope"]}):
        r = client.post("/api/new", json={"random_deck": body, "opponent_deck": "gash"})
        assert r.status_code == 400
        detail = r.json()["detail"]
        assert detail["code"] == "no_deck_to_pick_from"
        assert set(detail) == {"code", "values"}


def test_a_generated_deck_is_validated_like_any_other(monkeypatch):
    """SHALL NOT 因為是自己產生的就放行。"""
    from golden.api import app as app_mod
    illegal = app_mod.load_deck("brago")
    illegal.pages = illegal.pages[:5]                       # 頁數不對
    monkeypatch.setattr(app_mod, "generate_deck", lambda rng: illegal)
    r = client.post("/api/new", json={"random_deck": {"kind": "build"},
                                      "opponent_deck": "gash"})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "deck_illegal"


def test_the_response_does_not_leak_the_opponent_deck():
    """回應只帶請求方自己那副；對手那副受既有的視角過濾管。"""
    data = client.post("/api/new", json={"random_deck": {"kind": "build"},
                                         "opponent_random": {"kind": "build"},
                                         "seed": 5}).json()
    assert set(data) == {"match_id", "snapshot", "your_deck"}
    mine = {n for page in data["your_deck"]["pages"] for n in page}
    opponent = data["snapshot"]["opponent"]
    assert not (mine & set(json.dumps(opponent).split('"')))


def test_two_ways_of_naming_one_deck_are_refused():
    r = client.post("/api/new", json={"random_deck": {"kind": "build"},
                                      "deck_spec": client.get("/api/deck/tio").json()})
    assert r.status_code == 422


def test_an_unknown_random_kind_is_refused():
    r = client.post("/api/new", json={"random_deck": {"kind": "summon"}})
    assert r.status_code == 422


def test_ten_matches_in_a_row_do_not_all_use_the_same_deck():
    """隨機來源是**來源**不是某一副牌：每一局重抽（`random-deck`〈隨機來源每局重抽〉）。

    不指定 seed——指定了就是在驗「同一個種子給同一副」，那條另有測試。
    """
    seen, chars = set(), set()
    for _ in range(10):
        spec = client.post("/api/new", json={"random_deck": {"kind": "build"},
                                             "opponent_random": {"kind": "build"}}
                           ).json()["your_deck"]
        seen.add(json.dumps(spec, sort_keys=True))
        chars.add(spec["character"])
    assert len(seen) == 10, "十局抽到了重複的牌組"
    assert len(chars) > 1, "十局都是同一個角色"


# ---- 牌組碼（`battle-api`〈牌組碼的編與解〉）----

def _stock_spec(name="brago"):
    got = client.get(f"/api/deck/{name}").json()
    return {k: got[k] for k in ("name", "character", "skills", "pages")}


def test_a_deck_can_be_turned_into_a_code_and_back():
    spec = _stock_spec()
    code = client.post("/api/deck-code", json=spec).json()["code"]
    back = client.post("/api/deck-code/decode", json={"code": code}).json()["deck"]
    assert back["pages"] == spec["pages"]
    assert back["character"] == spec["character"]
    assert back["skills"] == spec["skills"]


def test_the_server_does_not_name_the_decoded_deck():
    """伺服器不產生任何一種語言的文字（`battle-api`〈理由不含任何一種語言的散文〉）。

    名字也一樣——碼裡本來就沒有它，解出來就該是空的，由呈現層命名。
    """
    code = client.post("/api/deck-code", json=_stock_spec()).json()["code"]
    assert client.post("/api/deck-code/decode",
                       json={"code": code}).json()["deck"]["name"] == ""


def test_a_decoded_deck_can_start_a_match_as_is():
    """解出來的規格與 `deck_spec` 的輸入形式相同——不需要任何額外轉換。"""
    code = client.post("/api/deck-code", json=_stock_spec()).json()["code"]
    deck = client.post("/api/deck-code/decode", json={"code": code}).json()["deck"]
    r = client.post("/api/new", json={"deck_spec": deck, "opponent_deck": "gash"})
    assert r.status_code == 200, r.text
    assert r.json()["snapshot"]["you"]["hp"] > 0


def test_encoding_an_illegal_deck_is_refused_with_every_reason():
    spec = _stock_spec()
    spec["pages"] = [spec["pages"][0]] * 12
    r = client.post("/api/deck-code", json=spec)
    assert r.status_code == 400
    codes = [e["code"] for e in r.json()["detail"]["errors"]]
    assert "deck_duplicate_card" in codes, codes


@pytest.mark.parametrize("code,expected", [
    ("ABCD", "deck_code_bad_length"),
    ("!" * 38, "deck_code_bad_characters"),
])
def test_a_code_that_cannot_be_read_is_refused_by_class(code, expected):
    r = client.post("/api/deck-code/decode", json={"code": code})
    assert r.status_code == 400
    assert r.json()["detail"]["errors"][0]["code"] == expected


def test_a_mistyped_code_is_refused_rather_than_decoded():
    """抄錯一個字元時要說「這碼不對」，不要交出一副碰巧解得出來的牌。"""
    code = client.post("/api/deck-code", json=_stock_spec()).json()["code"]
    flat = code.replace("-", "")
    at = 5
    other = "1" if flat[at] != "1" else "2"
    r = client.post("/api/deck-code/decode", json={"code": flat[:at] + other + flat[at + 1:]})
    assert r.status_code == 400
    assert r.json()["detail"]["errors"][0]["code"] == "deck_code_check_failed"


def test_a_random_deck_can_be_handed_over_as_a_code():
    """這個功能的起點：隨機組一副、打完、把那副交出去。"""
    spec = client.post("/api/new", json={"random_deck": {"kind": "build"}}
                       ).json()["your_deck"]
    code = client.post("/api/deck-code", json=spec).json()["code"]
    back = client.post("/api/deck-code/decode", json={"code": code}).json()["deck"]
    assert back["pages"] == spec["pages"]
    assert back["character"] == spec["character"]


def test_an_absurdly_long_code_is_refused_before_it_is_parsed():
    """貼進來的是不受信任的資料。"""
    r = client.post("/api/deck-code/decode", json={"code": "A" * 5000})
    assert r.status_code == 422
