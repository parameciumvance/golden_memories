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

from ..engine.deck import DeckError, load_deck, validate_deck
from ..engine.engine import IllegalCommand, legal_picks, new_game, submit_pick
from ..engine.state import GAME_OVER
from .. import npc
from ..paths import frontend_dir, resolve_assets
from ..version import app_version
from .views import catalog, character_view, skill_view, snapshot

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


class NewMatch(BaseModel):
    deck: str = "gash"
    opponent_deck: str = "tio"
    seed: int | None = None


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


@app.post("/api/new")
def api_new(body: NewMatch):
    try:
        d0 = load_deck(body.deck)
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
