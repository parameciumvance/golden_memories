"""FastAPI 應用：建立/操作對局、視角快照、版本中繼、托管靜態前端與卡圖。

引擎為唯一規則權威；對局狀態存於行程記憶體（MUST 單一 uvicorn 行程，見 openspec deployment）。
玩家固定為 index 0，對手為 index 1（NPC）。
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import random
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from ..engine.cards import GOLDEN_ATK_BONUS, GOLDEN_HP_BONUS
from ..engine.deck import (CANDIDATES_PER_ROUND, CONSECUTIVE_BONUS, DECK_PAGES, MAX_ROUNDS,
                          DeckError, deck_from_pairs, draw_round_of, load_deck,
                          required_index_for, validate_deck)
from ..engine.characters import CharacterDataError
from ..engine.deckgen import generate_deck
from ..engine.deckcode import (DeckCodeError, decode_deck, encode_deck,
                               issues_of)
from ..engine.engine import IllegalCommand, legal_picks, new_game, submit_pick
from ..engine.issues import RuleError, issue
from ..engine.state import GAME_OVER, HEART_PER_ROUND, Game
from .. import npc
from ..paths import frontend_dir, resolve_assets
from ..version import app_version
from .views import (catalog, character_full_view, character_view, skill_view,
                    snapshot)
from . import rooms, tables

mimetypes.add_type("image/webp", ".webp")

FRONTEND = frontend_dir()
ASSETS = resolve_assets()
if not ASSETS.installed:
    try:  # 先建好掛載點，卡圖放入後重新整理即生效（免重啟）
        ASSETS.dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

#: 這一次啟動的識別碼。每起一次行程就換一個，同一個行程內不變。
#:
#: 對局只存在行程記憶體裡（`_matches`、`rooms._rooms`），行程一換就全數不見。客戶端靠
#: 比對這個值才分得出「查不到這一局」是因為伺服器換過一輪，還是這個 id 本來就不存在。
#: 版本號不能代替：同一版的容器重啟（OOM、VPS 重開機、手動 restart）版本字串一模一樣。
#:
#: 取隨機值而不是啟動時刻：`/api/meta` 是公開端點，啟動時刻會洩漏這個服務多久重啟一次。
#: 需求只要它**不同**，不要它有意義。
BOOT_ID = secrets.token_hex(8)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """關機前對所有連線中的客戶端說一聲。

    為什麼掛在 lifespan 而不是自己裝 signal handler：uvicorn 收到 SIGTERM 後走的是
    graceful shutdown，lifespan 的 shutdown 段就在那條路上；自己 `signal.signal()` 會跟
    它打架，而且測試裡沒辦法乾淨地觸發。`TestClient` 進出 context 時也會跑 lifespan，
    所以這段行為測得到。

    不保住任何對局——那是另一回事，已評估並刻意不做（見 TODO.md §4）。這裡只負責讓玩家
    看到的訊息是對的：沒有這一段，行程直接死，線上對戰那一側會走〈斷線重連〉那條路，
    讀起來像對手跑了或自己的網路壞了。
    """
    yield
    rooms.close_all("server_restart")


app = FastAPI(title="golden-memories", lifespan=_lifespan)


@app.middleware("http")
async def _no_store_for_api(request, call_next):
    """`/api/*` 的回應 SHALL NOT 被存起來重用。

    盤面快照、合法選項、版本中繼——沒有一個是「過一陣子再說也行」的。少了這個標頭，
    瀏覽器會自己猜一個期限；猜中 /api/meta 的話，rule_numbers 會停在上一版，
    介面上的數字就跟著停在上一版。靜態檔用 no-cache（存、但每次先問），
    這裡用 no-store（根本不要存）：那趟往返本來就省不掉，存了只會製造不一致。
    """
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["cache-control"] = "no-store"
    return response


def _ttl_from_env(raw: str | None) -> float:
    """對局的生存期（秒），自最後一次存取起算。缺省 1 小時。

    1 小時遠長於任何合理的「中途離開一下」——一局 10 回合，教學對局更慢，玩家去倒杯水
    再回來是正常的——又短到讓記憶體佔用只與一小時內的訪客數有關，而不是與開站以來的
    累計訪客數有關。

    壞值在這裡就炸掉，讓行程起不來。相對的那個選擇是悄悄退回預設值，那會讓一個打錯的
    環境變數看起來生效了；而在請求時才炸，`/api/meta` 的健康檢查照樣是綠的，服務看起來
    活著卻每一次開局都 500。
    """
    if not raw:
        return 3600.0
    ttl = float(raw)
    if ttl <= 0:
        raise ValueError(f"GOLDEN_MATCH_TTL_SECONDS 必須為正數，得到 {raw!r}")
    return ttl


MATCH_TTL_SECONDS = _ttl_from_env(os.environ.get("GOLDEN_MATCH_TTL_SECONDS"))


@dataclass
class _Match:
    """一局，加上它最後一次被碰的時刻。

    時刻取 `time.monotonic()` 而非 wall clock：NTP 校正或容器時間跳動會讓以牆上時鐘
    算出的閒置時間變成負數或暴增，monotonic 不會倒退。
    """
    game: Game
    seen: float


# 對局記憶體（單行程）
_matches: dict[str, _Match] = {}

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


class RandomDeck(BaseModel):
    """不指定某一副牌，只說「隨機」（見 `random-deck`）。

    兩種來源：
    - `build`——伺服器當場依組成政策組一副，請求不必帶任何卡號。
    - `pick`——從請求方給的候選裡抽一副。候選**必須由請求方提供**：自訂牌組不存在於
      伺服器（見〈自訂牌組的驗證與使用〉），伺服器無從得知這個人櫃子裡有什麼。
      預設牌組以名字給（`decks`），自訂牌組以完整規格給（`specs`）。

    不合法的候選在抽之前就排掉，而不是抽中了再拒絕——抽到一副開不了局的牌組，
    等於這個選項壞了。
    """
    kind: str = "build"
    decks: list[str] = []
    specs: list[DeckSpec] = []

    @model_validator(mode="after")
    def _known_kind(self):
        if self.kind not in ("build", "pick"):
            raise ValueError("kind 只能是 build 或 pick")
        return self


class NewMatch(BaseModel):
    deck: str = "gash"
    opponent_deck: str = "tio"
    seed: int | None = None
    # 以下兩者各自取代 `deck`（玩家側）。三種說法互斥，見 _one_way_only。
    deck_spec: DeckSpec | None = None
    random_deck: RandomDeck | None = None
    # 對手側：有它時取代 `opponent_deck`。
    opponent_random: RandomDeck | None = None

    @model_validator(mode="after")
    def _one_way_only(self):
        if self.deck_spec is not None and self.random_deck is not None:
            raise ValueError("deck_spec 與 random_deck 不能同時給")
        return self


class Pick(BaseModel):
    page: int | None = None


def _why(e: Exception) -> dict[str, object]:
    """把例外轉成語言無關的理由。

    規則層的例外自帶 `Issue`（見 engine/issues.py），原樣取用。其餘（`KeyError`、`OSError`
    這類）是資料或環境出事而非玩家做錯事，收斂成一個種類並帶上例外型別——不把 `str(e)` 放進去，
    那會讓某一種語言的句子（或 Python 的英文訊息）又漏回回應裡。
    """
    if isinstance(e, RuleError):
        return e.issue.as_dict()
    return issue("internal_error", kind=type(e).__name__).as_dict()


def _get(match_id: str):
    m = _matches.get(match_id)
    if m is None:
        raise HTTPException(status_code=404, detail=issue("match_not_found", match_id=match_id).as_dict())
    m.seen = time.monotonic()   # 碰過就重新起算：還在打的對局不會被逐出
    return m.game


def _evict_expired() -> None:
    """移除閒置超過生存期的對局。

    只在建立新對局時呼叫，不開背景任務：記憶體**只在建立對局時成長**，所以在建立時收
    就夠了，佔用的上界是「一個生存期內建立的對局數」，與服務閒置多久無關。背景任務買到
    的唯一好處是「沒有流量時也會釋放」，代價是一條要管啟動、關閉與例外的生命週期，
    以及測試裡得等真實時間過去。

    也不在每次存取時掃：`/api/pick` 在對局進行中會被頻繁呼叫，每次掃全表是白費的 O(n)。
    存取只更新自己那一筆的時間戳（見 `_get`）。
    """
    now = time.monotonic()
    for match_id in [k for k, m in _matches.items() if now - m.seen > MATCH_TTL_SECONDS]:
        del _matches[match_id]


def _ai_and_resolve(g) -> None:
    """玩家已送出 pick 後：由 AI 選頁並觸發該回合結算（AI 不讀玩家的 pick）。"""
    if g.phase != GAME_OVER and g.picks[AI] is None:
        submit_pick(g, AI, npc.decide(g, AI))


# 取不到瀏覽器語言、或瀏覽器語言不在清單裡時落這一個。
DEFAULT_LANGUAGE = "zh-TW"


def _languages() -> list[dict]:
    """可用語言，掃 `frontend/i18n/` 得出。

    為什麼掃目錄而不是在這裡列一份清單：清單寫兩處必然會漂移。語言「存不存在」的唯一事實
    就是它有沒有介面文本檔——卡片文字缺了會回退到日文原值（design 決策 2），介面文字缺了
    則連按鈕都沒有字，所以文本檔才是那個定義。

    語言的顯示名稱由該語言自己提供（`lang.name`）：英文選單裡該寫 English 而不是「英文」。
    """
    out: list[dict] = []
    for path in sorted((frontend_dir() / "i18n").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        name = (data.get("lang") or {}).get("name")
        out.append({"code": path.stem, "name": name or path.stem})
    return out


@app.get("/api/meta")
def meta():
    return {
        "version": app_version(),
        # 這一次啟動的識別碼，見 BOOT_ID。版本號回答「跑的是哪一版」，它回答
        # 「還是不是同一個行程」——對局存在行程記憶體裡，後者才是對局還在不在的依據。
        "boot_id": BOOT_ID,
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
        # 規則說明會引用到的數字。一律轉述引擎既有的常數，這裡不自己定義任何一個——
        # 否則說明文、介面與引擎會各自漂移，而最先被發現的是說明文寫錯（最晚被發現的也是）。
        "rule_numbers": _rule_numbers(),
        # 可用語言：介面不自己寫死一份清單（localization〈可用語言由伺服器回報〉）。
        "languages": _languages(),
        "default_language": DEFAULT_LANGUAGE,
    }


def _rule_numbers() -> dict:
    """規則說明引用的數字。鍵名是前端佔位符的名字（小駝峰），值來自引擎常數。"""
    return {
        "maxRounds": MAX_ROUNDS,
        "candidatesPerRound": CANDIDATES_PER_ROUND,
        "deckPages": DECK_PAGES,
        "consecutiveBonus": CONSECUTIVE_BONUS,
        "goldenAtkBonus": GOLDEN_ATK_BONUS,
        "goldenHpBonus": GOLDEN_HP_BONUS,
        "heartPerRound": HEART_PER_ROUND,
    }


def _house_rules() -> dict:
    from ..engine.rules import house_rules
    r = house_rules()
    return {
        "crit_base_rate_percent": r.crit_base_rate_percent,
        "crit_damage_percent": r.crit_damage_percent,
        "evasion_base_rate_percent": r.evasion_base_rate_percent,
        # 只送事實，不送句子。這幾個數字是本專案編的（design 決策 13），而「那是編的」
        # 這件事該讓玩家看到——但那句話是介面文字，成句在前端（文本鍵 start.houseRules）。
        # 原本這裡釘著一句中文，於是日文與英文介面要嘛看到中文、要嘛什麼都看不到。
        "invented": True,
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
        raise DeckError("deck_wrong_page_count", expected=DECK_PAGES, actual=len(spec.pages))
    for pair in spec.pages:
        if len(pair) != 2:
            raise DeckError("spec_page_not_a_pair", received=pair)
    try:
        return deck_from_pairs(spec.name, [list(p) for p in spec.pages],
                               spec.character, None, tuple(spec.skills))
    except CharacterDataError:
        # 角色 id 不存在。這個 docstring 本來就宣稱會以 DeckError 回報，但實際上
        # `CharacterDataError` 逃過了呼叫端的 `except (DeckError, KeyError)`，
        # 結果是 500 而不是「這副牌組不合法」。前端的匯入檢查擋得住一般情況，
        # 但 API 才是權威——直接 POST 或一份舊的匯出檔都能走到這裡。
        raise DeckError("character_not_found", character=spec.character) from None


@app.get("/api/deck/{name}")
def api_deck(name: str):
    """預設牌組的完整組成，格式與 DeckSpec 相同——編輯器以它為底複製一份來改。"""
    try:
        d = load_deck(name)
    except (DeckError, OSError, KeyError) as e:
        raise HTTPException(status_code=404,
                            detail=issue("deck_not_found", deck=name, why=_why(e)).as_dict())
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
        return {"ok": False, "errors": [_why(e)], "hp": None}
    errs = validate_deck(deck)
    return {"ok": not errs, "errors": [x.as_dict() for x in errs],
            "hp": deck.base_hp if not errs else None}


class DeckCodeIn(BaseModel):
    """解碼的輸入。貼進來的是不受信任的資料，長度先擋在這裡，省得拿超長字串去跑正規化。"""
    code: str = Field(max_length=256)


@app.post("/api/deck-code")
def api_deck_code(spec: DeckSpec):
    """把一副牌組編成短碼。不合法就不發碼——發出去的碼必須解得回一副能打的牌。"""
    try:
        deck = _build_spec(spec)
    except (DeckError, CharacterDataError, KeyError) as e:
        raise HTTPException(status_code=400, detail={"errors": [_why(e)]})
    try:
        return {"code": encode_deck(deck)}
    except DeckCodeError as e:
        raise HTTPException(status_code=400,
                            detail={"errors": [i.as_dict() for i in issues_of(e)]})


@app.post("/api/deck-code/decode")
def api_deck_code_decode(body: DeckCodeIn):
    """把短碼解回一副牌組規格，形式與 `DeckSpec` 相同——解出來就能直接拿去開局或存下。

    `name` 是空字串：伺服器不產生任何一種語言的文字，要叫什麼由呈現層決定
    （與 `_spec_view` 同一個理由）。
    """
    try:
        deck = decode_deck(body.code)
    except (DeckCodeError, DeckError, CharacterDataError, KeyError) as e:
        errors = (issues_of(e) if isinstance(e, DeckCodeError) else None)
        raise HTTPException(
            status_code=400,
            detail={"errors": [i.as_dict() for i in errors] if errors else [_why(e)]})
    return {"deck": _spec_view(deck)}


@app.post("/api/new")
def api_new(body: NewMatch):
    _evict_expired()
    seed = body.seed if body.seed is not None else secrets.randbelow(2**31)
    # 組牌的亂數與對局的亂數分開兩條流：同一個 seed 重建兩次要得到同一副牌組
    # （`random-deck`〈隨機組牌可重播〉），但組牌不該消耗掉對局那條流的狀態。
    deck_rng = random.Random(f"deck:{seed}")
    try:
        if body.random_deck is not None:
            d0 = _random_deck(body.random_deck, deck_rng)
        elif body.deck_spec:
            d0 = _build_spec(body.deck_spec)
        else:
            d0 = load_deck(body.deck)
        d1 = (_random_deck(body.opponent_random, deck_rng)
              if body.opponent_random is not None else load_deck(body.opponent_deck))
    except (DeckError, OSError, KeyError) as e:
        raise HTTPException(status_code=400,
                            detail=issue("deck_load_failed", why=_why(e)).as_dict())
    for d in (d0, d1):
        errs = validate_deck(d)
        if errs:
            raise HTTPException(
                status_code=400,
                detail=issue("deck_illegal", issues=[x.as_dict() for x in errs]).as_dict())
    # 不傳顯示名：引擎的 name 是內部標籤（預設 "you"／"ai"），「你」「AI」怎麼說
    # 由呈現層決定（design 決策 4）。原本在這裡釘了中文，於是日文與英文介面的
    # 資訊列照樣寫著「你」。
    g = new_game(d0, d1, seed=seed)
    match_id = secrets.token_urlsafe(9)
    _matches[match_id] = _Match(game=g, seen=time.monotonic())
    # 己方的完整規格一起回去：來源是隨機時，介面得拿得到它才存得下來
    # （`random-deck`〈打完之後留得下來〉）。對手那副不給——那受視角過濾管。
    return {"match_id": match_id, "snapshot": snapshot(g, PLAYER),
            "your_deck": _spec_view(d0)}


@app.get("/api/state/{match_id}")
def api_state(match_id: str):
    g = _get(match_id)
    return {"match_id": match_id, "snapshot": snapshot(g, PLAYER)}


@app.post("/api/pick/{match_id}")
def api_pick(match_id: str, body: Pick):
    g = _get(match_id)
    if g.phase == GAME_OVER:
        raise HTTPException(status_code=409, detail=issue("match_over").as_dict())
    before = len(g.log)
    try:
        submit_pick(g, PLAYER, body.page)   # 先驗證並記錄玩家選頁
        _ai_and_resolve(g)                   # AI 選頁 → 該回合結算
    except IllegalCommand as e:
        raise HTTPException(status_code=400, detail=e.issue.as_dict())
    return {
        "match_id": match_id,
        "snapshot": snapshot(g, PLAYER),
        "events": g.log[before:],
    }


# ---------- 連線對戰：房號約戰（add-online-play） ----------
#
# 這一段的對局**不**存進 `_matches`。單人對局的 `match_id` 同時是房號也是身分，知道 id
# 的人就能以座位 0 出手；房間裡有兩個人，身分與房號 MUST 分開（design 決策 1）。
# 座位一律由 token 推導，請求裡自報的座位欄位一律忽略。


class RoomCreate(BaseModel):
    """建房。

    刻意沒有 `seed`：能指定種子就能預知對手會抽到什麼。多送這個欄位不會報錯，
    pydantic 直接丟掉它——spec〈建立房間〉的「種子不由客戶端決定」釘的就是這件事。
    """
    deck: str = "gash"
    deck_spec: DeckSpec | None = None
    random_deck: RandomDeck | None = None
    nickname: str | None = None


class RoomJoin(BaseModel):
    deck: str = "gash"
    deck_spec: DeckSpec | None = None
    random_deck: RandomDeck | None = None
    nickname: str | None = None


def _spec_view(deck) -> dict:
    """一副牌組的完整規格，格式與 `DeckSpec` 相同——介面要能把它存成自訂牌組。

    `name` 原樣帶出去（生成的牌組是空字串）：伺服器不產生任何一種語言的文字，
    要叫什麼由呈現層決定。
    """
    return {
        "name": deck.name,
        "character": deck.character.id,
        "skills": [s.name_ja for s in deck.skills],
        "pages": [[p.left.number, p.right.number] for p in deck.pages],
    }


def _random_deck(rnd: RandomDeck, rng: random.Random):
    """把一個隨機來源變成一副牌組。不合法的候選在抽之前就排掉。

    `build` 不吃候選——它不需要知道這個人有什麼，卡池就是全部的素材。
    """
    if rnd.kind == "build":
        return generate_deck(rng)

    pool = []
    for name in rnd.decks:
        try:
            pool.append(load_deck(name))
        except (DeckError, OSError, KeyError):
            continue                       # 候選裡有壞的不該讓整件事失敗，跳過就好
    for spec in rnd.specs:
        try:
            pool.append(_build_spec(spec))
        except (DeckError, KeyError, CharacterDataError):
            continue
    legal = [d for d in pool if not validate_deck(d)]
    if not legal:
        raise HTTPException(
            status_code=400,
            detail=issue("no_deck_to_pick_from",
                         offered=len(rnd.decks) + len(rnd.specs)).as_dict())
    # 先排序再抽：同一份候選、同一個種子要抽到同一副，而送進來的順序不保證穩定
    legal.sort(key=lambda d: (d.character.id, _spec_view(d)["pages"]))
    return rng.choice(legal)


def _deck_or_400(name: str, spec: DeckSpec | None, rnd: RandomDeck | None = None,
                 rng: random.Random | None = None):
    """把一副牌組做出來並驗證，不合法就以既有的牌組原因碼回 400。

    與 `api_new` 的同類邏輯刻意沒有合併：那裡是先載入雙方、再驗證雙方，錯誤的先後
    順序是既有契約測試看得見的東西。為了少寫八行而去動它不划算。
    """
    try:
        if rnd is not None:
            # 連線對戰這條路不吃客戶端的種子（spec〈建立房間〉：種子不由客戶端決定），
            # 所以沒給 rng 時自己取一個不可預測的。
            d = _random_deck(rnd, rng or random.Random(secrets.randbits(64)))
        elif spec:
            d = _build_spec(spec)
        else:
            d = load_deck(name)
    except (DeckError, OSError, KeyError) as e:
        raise HTTPException(status_code=400,
                            detail=issue("deck_load_failed", why=_why(e)).as_dict())
    errs = validate_deck(d)
    if errs:
        raise HTTPException(status_code=400,
                            detail=issue("deck_illegal",
                                         issues=[x.as_dict() for x in errs]).as_dict())
    return d


def _room_or_404(code: str) -> rooms.Room:
    """取房間，順便重新起算生存期。

    「已過期」與「從不存在」回同一個碼：對客戶端而言那是同一件事，不需要新的處理路徑
    （spec〈房間的生存期〉）。
    """
    room = rooms.get(code)
    if room is None:
        raise HTTPException(status_code=404,
                            detail=issue("room_not_found", room=code).as_dict())
    return room


@app.post("/api/room")
def api_room_create(body: RoomCreate):
    rooms.sweep()   # 建房時順手收掉過期與被丟下的房間，不開背景任務
    deck = _deck_or_400(body.deck, body.deck_spec, body.random_deck)
    room = rooms.create(deck, nickname=body.nickname)
    return {
        "code": room.code,
        "token": room.seats[0].token,
        # 相對路徑而非完整網址：伺服器不知道自己對外長什麼樣子（通道後面可能是任何
        # 主機名），而前端知道自己的 origin。由它補完整比讓伺服器猜可靠。
        "join_url": f"/?room={room.code}",
        "status": room.status,
        # 來源是隨機時，這是這個人唯一拿得到自己那副牌的機會
        # （`random-deck`〈打完之後留得下來〉）。自己的牌組不受視角過濾。
        "your_deck": _spec_view(deck),
    }


@app.post("/api/room/{code}/join")
async def api_room_join(code: str, body: RoomJoin):
    room = _room_or_404(code)
    if room.table is not None:
        # 牌桌的房間只能經牌桌入座，否則把房號貼出去就能繞過排隊。
        raise HTTPException(status_code=409,
                            detail=issue("room_table_only", room=code).as_dict())
    deck = _deck_or_400(body.deck, body.deck_spec, body.random_deck)
    try:
        seat = rooms.join(room, deck, nickname=body.nickname)
    except rooms.RoomFull:
        raise HTTPException(status_code=409,
                            detail=issue("room_full", room=code).as_dict())
    # 等著的建房者正盯著「等待對手」的畫面，他不會自己重新整理（spec〈等待對手時看得出
    # 在等〉）。開局這件事只能從這裡推出去。
    rooms.push(room, lambda i: {"type": "start", "status": room.status,
                                "snapshot": snapshot(room.game, i)})
    return {
        "code": room.code,
        "token": room.seats[seat].token,
        "status": room.status,
        "snapshot": snapshot(room.game, seat),
        "your_deck": _spec_view(deck),
    }


def _seat_or_401(room: rooms.Room, token: str) -> int:
    """token 推導座位。這是房間這一層**唯一**的身分入口。

    呼叫端 SHALL NOT 從請求裡讀座位編號——`Pick` 之類的模型根本沒有那個欄位，
    多送也會被 pydantic 丟掉。這條規矩存在的理由很具體：單人對局那邊的 `PLAYER = 0`
    是寫死的，房間這邊若留下任何一個「從請求拿座位」的後門，那條捷徑就會從後門活下來。
    """
    seat = room.seat_of(token or "")
    if seat is None:
        raise HTTPException(status_code=401, detail=issue("bad_token").as_dict())
    return seat


def _playing_or_409(room: rooms.Room):
    if room.game is None:
        raise HTTPException(status_code=409, detail=issue("room_not_started").as_dict())
    if room.game.phase == GAME_OVER:
        raise HTTPException(status_code=409, detail=issue("match_over").as_dict())
    return room.game


@app.post("/api/room/{code}/pick")
async def api_room_pick(code: str, body: Pick, x_room_token: str = Header(default="")):
    """房間裡的出牌。

    token 走標頭而不是查詢字串：URL 會進通道的存取記錄、進瀏覽器歷史、進任何中間層的
    log，而 token 是真正的身分憑證（design 決策 7）。

    先送出的一方拿到的是「已記錄、等待對手」——`submit_pick` 本來就是兩邊都到齊才
    `_resolve_round`，所以「有沒有結算」直接看事件有沒有長出來就知道，不必另外記狀態。
    """
    room = _room_or_404(code)
    seat = _seat_or_401(room, x_room_token)
    g = _playing_or_409(room)
    try:
        events = rooms.submit(room, seat, body.page)
    except IllegalCommand as e:
        raise HTTPException(status_code=400, detail=e.issue.as_dict())
    if events:
        # 結算了才推。對手在等的就是這個；自己也會收到一份（依序號去重，見 rooms.push）。
        rooms.push(room, lambda i: {"type": "update", "status": room.status,
                                    "snapshot": snapshot(g, i),
                                    "events": rooms.view_events(
                                        room, i, since=events[0]["seq"] - 1)})
    else:
        # 還沒結算，但對手該知道「這個人已經出手了」——不然他不知道在等的是自己。
        rooms.push(room, lambda i: None if i == seat else {
            "type": "opponent_picked", "status": room.status,
            "snapshot": snapshot(g, i)})
    return {
        "code": room.code,
        "status": room.status,
        # 沒有事件就表示對手還沒送出——這一回合還沒結算。
        "awaiting_opponent": not events,
        "snapshot": snapshot(g, seat),
        "events": events,
    }


def _push_update(room: rooms.Room, events: list[dict]) -> None:
    """把一批新事件推給房裡每一條連線，各自經其座位過濾。

    結算、棄權、對手不在了而結束——全部走這一條。型別只有一種（`update`）是刻意的：
    客戶端只要會處理「事件 + 快照」就夠了，每多一種型別就多一個會被漏接的分支。
    """
    if not events:
        return
    since = events[0]["seq"] - 1
    rooms.push(room, lambda i: {
        "type": "update",
        "status": room.status,
        "snapshot": snapshot(room.game, i),
        "events": rooms.view_events(room, i, since=since),
    })


class AbsentChoice(BaseModel):
    """對手沒有回應時的兩個選擇。"""
    action: str   # "end"（結束，我獲勝）或 "keep_waiting"（繼續等）


@app.post("/api/room/{code}/forfeit")
async def api_room_forfeit(code: str, x_room_token: str = Header(default="")):
    """棄權。隨時可以，不限於自己尚未出牌時（spec〈棄權〉）。"""
    room = _room_or_404(code)
    seat = _seat_or_401(room, x_room_token)
    _playing_or_409(room)
    _push_update(room, rooms.end_match(room, winner=1 - seat, reason="forfeit"))
    return {"code": room.code, "status": room.status, "outcome": room.outcome}


@app.post("/api/room/{code}/absent")
async def api_room_absent(code: str, body: AbsentChoice,
                          x_room_token: str = Header(default="")):
    """對手沒有回應時的處置：結束，或繼續等。

    判定本身不判負——判負只在還在的那一方主動選擇結束時發生（spec〈對手沒有回應〉）。
    對手好端端的時候呼叫這裡會被擋下來，免得有人拿它當第二個棄權鍵用在對方身上。
    """
    room = _room_or_404(code)
    seat = _seat_or_401(room, x_room_token)
    _playing_or_409(room)
    other = 1 - seat
    rooms.refresh_unresponsive(room)
    if not room.unresponsive[other]:
        raise HTTPException(status_code=409, detail=issue("opponent_present").as_dict())
    if body.action == "keep_waiting":
        rooms.keep_waiting(room, other)
        rooms.push(room, lambda i: {"type": "room", "status": room.status,
                                    "unresponsive": list(room.unresponsive)})
        return {"code": room.code, "status": room.status,
                "unresponsive": list(room.unresponsive)}
    if body.action != "end":
        raise HTTPException(status_code=400,
                            detail=issue("bad_choice", action=body.action).as_dict())
    _push_update(room, rooms.end_match(room, winner=seat, reason="absent"))
    return {"code": room.code, "status": room.status, "outcome": room.outcome}


@app.post("/api/room/{code}/close")
async def api_room_close(code: str, x_room_token: str = Header(default="")):
    """關閉還沒開局的房間（spec〈關閉房間〉）。開局後請用棄權。"""
    room = _room_or_404(code)
    _seat_or_401(room, x_room_token)
    if room.table is not None:
        raise HTTPException(status_code=409,
                            detail=issue("room_close_table", room=code).as_dict())
    if room.game is not None:
        raise HTTPException(status_code=409,
                            detail=issue("room_close_started", room=code).as_dict())
    rooms.push(room, lambda i: {"type": "closed", "reason": "closed_by_host"})
    rooms.delete(code)
    return {"code": code, "closed": True}


@app.get("/api/room/{code}")
def api_room_info(code: str):
    """房間資訊。不需 token——對手要先看得到這間房存在才加得進來。

    回應裡 SHALL NOT 有 token、牌組內容或候選內容（spec〈房間資訊〉）。這裡逐欄列出而
    不是把 Room 丟進去序列化，正是為了讓「多一個欄位」變成要動手寫的事。
    """
    room = _room_or_404(code)
    rooms.refresh_unresponsive(room)
    return {
        "code": room.code,
        "status": room.status,
        "table": room.table,
        "nicknames": [s.nickname if s is not None else None for s in room.seats],
        "unresponsive": list(room.unresponsive),
        "outcome": room.outcome,
    }


# ---------- 連線對戰：牌桌 ----------


class TableSit(BaseModel):
    """入座。`expect` 是玩家按下去的那一刻他以為的牌桌狀態（empty 或 waiting）。"""
    deck: str = "gash"
    deck_spec: DeckSpec | None = None
    random_deck: RandomDeck | None = None
    nickname: str | None = None
    expect: str = tables.EMPTY


class TableChoice(BaseModel):
    action: str   # "rematch" 或 "leave"


# 牌桌的拒絕 → HTTP 狀態碼。沒有列到的一律 409：牌桌的拒絕幾乎都是「現在不是那個狀態」。
_TABLE_STATUS = {"table_not_found": 404, "bad_token": 401, "bad_choice": 400}


def _table_error(e: tables.TableError):
    return HTTPException(status_code=_TABLE_STATUS.get(e.code, 409),
                         detail=issue(e.code, **e.values).as_dict())


@app.get("/api/tables")
def api_tables():
    """5 張牌桌現在的樣子。不需 token，而且不含 token 或房號。"""
    return {"tables": [tables.view(t) for t in tables.all_tables()]}


@app.post("/api/tables/{number}/sit")
async def api_table_sit(number: int, body: TableSit):
    deck = _deck_or_400(body.deck, body.deck_spec, body.random_deck)
    try:
        room, seat = tables.sit(number, deck, body.nickname, body.expect)
    except tables.TableError as e:
        raise _table_error(e)
    except rooms.RoomFull:
        raise HTTPException(status_code=409,
                            detail=issue("table_busy", table=number).as_dict())
    if seat == 1 and room.game is not None:
        # 坐對面就是開局，而先坐下的那個人正盯著等待畫面——他不會自己重新整理
        # （spec〈等待對手時看得出在等〉）。和 /api/room/{code}/join 推的是同一件事、
        # 同一個理由，只是入口不同；這裡漏掉的話，開桌者會一直等在那裡，而對手已經在打了。
        rooms.push(room, lambda i: {"type": "start", "status": room.status,
                                    "snapshot": snapshot(room.game, i)})
    return {
        "table": number,
        "code": room.code,
        "token": room.seats[seat].token,
        "seat": seat,
        "status": room.status,
        "snapshot": snapshot(room.game, seat) if room.game is not None else None,
        "your_deck": _spec_view(deck),
    }


@app.post("/api/tables/{number}/leave")
async def api_table_leave(number: int, x_room_token: str = Header(default="")):
    try:
        tables.leave_waiting(number, x_room_token)
    except tables.TableError as e:
        raise _table_error(e)
    return {"table": number, "status": tables.EMPTY}


@app.post("/api/tables/{number}/choose")
async def api_table_choose(number: int, body: TableChoice,
                           x_room_token: str = Header(default="")):
    """結束後選再戰或離開。

    再戰會在同一桌開一間**新的**房，新房號與各自的新 token 經**原房間**的連線推出去
    （design 決策 5）——所以這個端點的回應只說牌桌怎麼了，不帶新 token：真正拿到新身分
    的是連線，不是這個 HTTP 回應。兩個人各自在不同時刻按下再戰，先按的那個人的回應裡
    還沒有新房間可言。
    """
    try:
        table = tables.choose(number, x_room_token, body.action)
    except tables.TableError as e:
        raise _table_error(e)
    return {"table": number, "status": tables.status(table),
            "choices": list(table.choices)}


@app.get("/api/online")
def api_online():
    """目前線上人數（spec〈線上人數〉）。

    玩家連線依（房號、座位）去重：同一個人開兩個分頁還是一個人。回應只有人數——
    房號、暱稱、哪一間房有人，一個都不給。
    """
    rooms.sweep()
    count = 0
    for room in rooms.all_rooms():
        for i, s in enumerate(room.seats):
            if s is not None and s.conns:
                count += 1
    return {"count": count}


@app.get("/api/room/{code}/events")
def api_room_events(code: str, since: int = 0, x_room_token: str = Header(default="")):
    """`since` 之後的事件，經這個座位的視角過濾。

    斷線回來的人走這條路補齊缺口。它與推送共用 `rooms.view_events`——兩條路同一個出口
    是 design 決策 3 的重點，而回放正是最不容易在測試裡被看見的那一條。
    """
    room = _room_or_404(code)
    seat = _seat_or_401(room, x_room_token)
    return {
        "code": room.code,
        "status": room.status,
        "events": rooms.view_events(room, seat, since=since),
        "next_seq": rooms.latest_seq(room) + 1,
    }


# token 不合法時用的關閉碼。4000-4999 是應用自訂區間；4401 取 HTTP 401 的形狀，
# 讓前端不必解析關閉原因的字串就知道「這不是網路問題，重連也沒用」。
WS_BAD_TOKEN = 4401
# 客戶端連上後遲遲不報身分就斷掉。沒有這個上限，任何人都能靠開著不說話的連線佔資源。
WS_HELLO_TIMEOUT = 10.0
# 心跳間隔。等待對手的房間可能很久都沒有事件，而通道與中介會關掉看起來沒事的連線——
# 關掉之後我們這一端要到下一次推送失敗才會發現，而那時候玩家已經乾等很久了。
WS_HEARTBEAT_SECONDS = 25.0


@app.websocket("/api/room/{code}/ws")
async def api_room_ws(ws: WebSocket, code: str):
    """房間的推送連線。

    token 走**連上之後的第一個訊息**，不走查詢字串：瀏覽器的 WebSocket 不能設標頭，
    而 URL 會進通道的存取記錄、進瀏覽器歷史（design 決策 7）。這是 WebSocket 相對於
    SSE 的實際差別之一——`EventSource` 連這條路都沒有。

    這一層只負責搬運：該推什麼由 `rooms.push` 的呼叫端決定，這裡只是把佇列裡的東西
    送出去，並在連線斷掉時把自己從登記簿移除。
    """
    await ws.accept()
    try:
        hello = await asyncio.wait_for(ws.receive_json(), timeout=WS_HELLO_TIMEOUT)
    except (asyncio.TimeoutError, WebSocketDisconnect, ValueError, TypeError):
        await ws.close(code=WS_BAD_TOKEN)
        return

    room = rooms.get(code)
    seat = room.seat_of(str(hello.get("token") or "")) if room is not None else None
    if room is None or seat is None:
        await ws.close(code=WS_BAD_TOKEN)
        return

    conn = rooms.Conn()
    rooms.attach(room, seat, conn)
    try:
        await ws.send_json({
            "type": "welcome",
            "seat": seat,
            "status": room.status,
            "snapshot": snapshot(room.game, seat) if room.game is not None else None,
            # 落後的人拿這個去呼叫 events?since=N 補齊。這裡刻意不自己回放：
            # 增量查詢是獨立的一條路（spec〈斷線重連〉），兩邊各做各的才驗得出一致。
            "next_seq": rooms.latest_seq(room) + 1,
        })
        await _ws_pump(ws, conn, room)
    except WebSocketDisconnect:
        pass
    finally:
        rooms.detach(room, seat, conn)


async def _ws_pump(ws: WebSocket, conn: rooms.Conn,
                   room: rooms.Room | None = None) -> None:
    """把佇列裡的訊息送出去，同時盯著對方有沒有斷線。

    要同時等兩件事：佇列有東西（要送出去）、客戶端送了東西來（或關閉了）。只等其中一邊
    的話，另一邊發生時這個協程還卡在原地——卡在 `receive` 就推不出去，卡在 `queue.get`
    就不知道人已經走了，而「人已經走了」正是〈對手沒有回應〉的判定依據。
    """
    incoming = asyncio.create_task(ws.receive_text())
    outgoing = asyncio.create_task(conn.queue.get())
    try:
        while True:
            done, _ = await asyncio.wait({incoming, outgoing},
                                         timeout=WS_HEARTBEAT_SECONDS,
                                         return_when=asyncio.FIRST_COMPLETED)
            if not done:
                # 兩邊都沒動靜。這一拍順便重算「對手還在不在」——判定是時間到了自己
                # 成立的，沒有任何請求會來觸發它，所以只能由還連著的那個人的心跳發現。
                if room is not None and rooms.refresh_unresponsive(room):
                    rooms.push(room, lambda i: {"type": "room", "status": room.status,
                                                "unresponsive": list(room.unresponsive)})
                # 送一下讓中介知道這條連線還活著。送不出去就會拋，於是我們立刻知道對方
                # 已經不在了，而不是繼續對著一條死連線推訊息。
                await ws.send_json({"type": "ping"})
                continue
            if outgoing in done:
                await ws.send_json(outgoing.result())
                outgoing = asyncio.create_task(conn.queue.get())
            if incoming in done:
                incoming.result()   # 斷線時在這裡拋 WebSocketDisconnect
                incoming = asyncio.create_task(ws.receive_text())
    finally:
        for t in (incoming, outgoing):
            t.cancel()


# ---- 靜態資源（API 路由已於上方註冊，優先；mount 置於最後） ----

# 靜態檔一律附帶的快取指示。`no-cache` 不是「不要快取」——瀏覽器照存，只是每次用之前
# 都要回來問一聲，拿 etag 換一個 304，省掉的是檔案本身而不是那趟往返。
#
# 不附這個標頭的後果不是「不快取」，是瀏覽器自己猜一個期限。改完 i18n 目錄重新整理，
# 首頁印出 ⟦start.rules⟧：HTML 是新的、app.js 是新的、zh-TW.json 是上一版，
# 於是 t() 找不到那個鍵，照設計印出鍵名。看起來像程式壞了，其實是三個檔不同版。
#
# 這裡的每一個檔都會改——文案、樣式、卡圖就地對齊過一次——而且都是開發者改完就想看到。
# 省那趟往返換來的是「我改了但畫面沒變」，這個專案裡沒有一個檔值得這筆交換。
CACHE_CONTROL = "no-cache"


class RevalidatingStatic(StaticFiles):
    """StaticFiles，但每個回應都帶上 `CACHE_CONTROL`。"""

    def file_response(self, *args, **kwargs):   # type: ignore[override]
        response = super().file_response(*args, **kwargs)
        response.headers.setdefault("cache-control", CACHE_CONTROL)
        return response


@app.get("/assets/cards/{name}")
def card_asset(name: str):
    path = resolve_assets().dir / "cards" / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail=issue("card_art_missing", name=name).as_dict())
    return FileResponse(path, headers={"cache-control": CACHE_CONTROL})


app.mount("/", RevalidatingStatic(directory=str(FRONTEND), html=True), name="frontend")
