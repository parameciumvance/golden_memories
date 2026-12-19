"""FastAPI 應用：建立/操作對局、視角快照、版本中繼、托管靜態前端與卡圖。

引擎為唯一規則權威；對局狀態存於行程記憶體（MUST 單一 uvicorn 行程，見 openspec deployment）。
玩家固定為 index 0，對手為 index 1（NPC）。
"""

from __future__ import annotations

import mimetypes
import secrets

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..engine.deck import (CANDIDATES_PER_ROUND, DECK_PAGES, DeckError, deck_from_pairs,
                          draw_round_of, load_deck, required_index_for, validate_deck)
from ..engine.engine import IllegalCommand, legal_picks, new_game, submit_pick
from ..engine.state import GAME_OVER
from .. import npc
from ..paths import frontend_dir, resolve_assets
from ..version import app_version
from .views import (catalog, character_full_view, character_view, skill_view,
                    snapshot)

mimetypes.add_type("image/webp", ".webp")

FRONTEND = frontend_dir()
ASSETS = resolve_assets()
if not ASSETS.installed:
    try:  # 先建好掛載點，卡圖放入後重新整理即生效（免重啟）
        ASSETS.dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

app = FastAPI(title="golden-memories")

# 對局記憶體（單行程）
_matches: dict = {}

PLAYER = 0
AI = 1


class DeckSpec(BaseModel):
    """自組牌組：角色 id、兩側能力的日文名、12 對頁的卡號。

    伺服器不存它——沒有帳號系統，自訂牌組留在瀏覽器（見 TODO §3）。
    每次開局隨請求送上來，引擎照樣跑一次 `validate_deck`：規則權威在引擎，
    前端的檢查只是為了即時回饋，不是把關。
    """
    name: str = "自訂牌組"
    character: str
    skills: list[str] = []
    pages: list[list[str]]


class NewMatch(BaseModel):
    deck: str = "gash"
    opponent_deck: str = "tio"
    seed: int | None = None
    # 有 deck_spec 時取代 `deck`（玩家側）；對手側維持預設牌組。
    deck_spec: DeckSpec | None = None


class Pick(BaseModel):
    page: int | None = None


def _get(match_id: str):
    g = _matches.get(match_id)
    if g is None:
        raise HTTPException(status_code=404, detail="找不到對局")
    return g


def _ai_and_resolve(g) -> None:
    """玩家已送出 pick 後：由 AI 選頁並觸發該回合結算（AI 不讀玩家的 pick）。"""
    if g.phase != GAME_OVER and g.picks[AI] is None:
        submit_pick(g, AI, npc.decide(g, AI))


@app.get("/api/meta")
def meta():
    return {
        "version": app_version(),
        "decks": _deck_list(),
        # 全角色與它們兩側的能力：牌組編輯器要據此讓人選角色、選能力
        "characters": _character_list(),
        "deck_pages": DECK_PAGES,
        # 組牌用的位置資訊：每個對頁位置在第幾回合抽到、以及各指定頁面標記該放哪一格。
        # 由引擎算給前端，介面不自己推——推錯了只會讓人組出一副開局才被擋下的牌。
        "draw_rounds": [draw_round_of(i) for i in range(DECK_PAGES)],
        "page_lock_slots": _page_lock_slots(),
        "assets_installed": resolve_assets().installed,
        "cards": catalog(),
        # 自訂規則數值一併送出：会心率／倍率／回避率是本專案編的，不是原作數值，
        # 介面要能把這件事講給人看，而不是只有翻 repo 的人才知道（見 design 決策 13）。
        "house_rules": _house_rules(),
    }


def _house_rules() -> dict:
    from ..engine.rules import house_rules
    r = house_rules()
    return {
        "crit_base_rate_percent": r.crit_base_rate_percent,
        "crit_damage_percent": r.crit_damage_percent,
        "evasion_base_rate_percent": r.evasion_base_rate_percent,
        "invented": True,
        "note": "会心率、倍率、回避率是本專案自訂的數值，不是原作數值（原作已停服，查不到）",
    }


def _page_lock_slots() -> dict:
    """卡池裡出現過的指定頁面標記 → 它該放的對頁位置（0-based）。"""
    from ..engine.cards import card_db
    locks = {c.page_lock for c in card_db().values() if c.page_lock}
    out = {}
    for lock in sorted(locks):
        idx = required_index_for(lock)
        if idx is not None and 0 <= idx < DECK_PAGES:
            out[lock] = idx
    return out


def _character_list() -> list[dict]:
    from ..engine.characters import character_db
    return [character_full_view(ch) for ch in character_db().values()]


def _deck_list() -> list[dict]:
    from ..engine.deck import list_decks
    out = []
    for name in list_decks():
        try:
            d = load_deck(name)
        except (DeckError, OSError):
            continue
        out.append({
            "id": name,
            "name": d.name,
            "character": character_view(d.character),
            "skills": [skill_view(s) for s in d.skills],
            "pages": len(d.pages),
            "hp": d.base_hp,
        })
    return out


def _build_spec(spec: DeckSpec):
    """把自組牌組的規格變成 Deck；卡號或角色不存在時以 DeckError 回報。"""
    if len(spec.pages) != DECK_PAGES:
        raise DeckError(f"牌組須固定 {DECK_PAGES} 對頁，收到 {len(spec.pages)} 頁")
    for pair in spec.pages:
        if len(pair) != 2:
            raise DeckError(f"每一對頁須恰為兩張卡（左 L 右 R），收到 {pair}")
    return deck_from_pairs(spec.name, [list(p) for p in spec.pages],
                           spec.character, None, tuple(spec.skills))


@app.get("/api/deck/{name}")
def api_deck(name: str):
    """預設牌組的完整組成，格式與 DeckSpec 相同——編輯器以它為底複製一份來改。"""
    try:
        d = load_deck(name)
    except (DeckError, OSError, KeyError) as e:
        raise HTTPException(status_code=404, detail=f"找不到牌組 {name}：{e}")
    return {
        "id": name,
        "name": d.name,
        "character": d.character.id,
        "skills": [s.name_ja for s in d.skills],
        "pages": [[p.left.number, p.right.number] for p in d.pages],
    }


@app.post("/api/deck/validate")
def api_validate_deck(spec: DeckSpec):
    """組牌驗證：回傳錯誤清單（空＝合法）。編輯器邊組邊問，不必先開局才知道。"""
    try:
        deck = _build_spec(spec)
    except (DeckError, KeyError) as e:
        return {"ok": False, "errors": [str(e)], "hp": None}
    errs = validate_deck(deck)
    return {"ok": not errs, "errors": errs, "hp": deck.base_hp if not errs else None}


@app.post("/api/new")
def api_new(body: NewMatch):
    try:
        d0 = _build_spec(body.deck_spec) if body.deck_spec else load_deck(body.deck)
        d1 = load_deck(body.opponent_deck)
    except (DeckError, OSError, KeyError) as e:
        raise HTTPException(status_code=400, detail=f"牌組載入失敗：{e}")
    for d in (d0, d1):
        errs = validate_deck(d)
        if errs:
            raise HTTPException(status_code=400, detail=f"牌組不合法：{errs}")
    seed = body.seed if body.seed is not None else secrets.randbelow(2**31)
    g = new_game(d0, d1, seed=seed, names=("你", "AI"))
    match_id = secrets.token_urlsafe(9)
    _matches[match_id] = g
    return {"match_id": match_id, "snapshot": snapshot(g, PLAYER)}


@app.get("/api/state/{match_id}")
def api_state(match_id: str):
    g = _get(match_id)
    return {"match_id": match_id, "snapshot": snapshot(g, PLAYER)}


@app.post("/api/pick/{match_id}")
def api_pick(match_id: str, body: Pick):
    g = _get(match_id)
    if g.phase == GAME_OVER:
        raise HTTPException(status_code=409, detail="對局已結束")
    before = len(g.log)
    try:
        submit_pick(g, PLAYER, body.page)   # 先驗證並記錄玩家選頁
        _ai_and_resolve(g)                   # AI 選頁 → 該回合結算
    except IllegalCommand as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "match_id": match_id,
        "snapshot": snapshot(g, PLAYER),
        "events": g.log[before:],
    }


# ---- 靜態資源（API 路由已於上方註冊，優先；mount 置於最後） ----

@app.get("/assets/cards/{name}")
def card_asset(name: str):
    path = resolve_assets().dir / "cards" / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="卡圖未安裝")
    return FileResponse(path)


app.mount("/", StaticFiles(directory=str(FRONTEND), html=True), name="frontend")
