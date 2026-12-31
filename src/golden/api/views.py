"""視角過濾：把對局狀態轉成某位玩家可見的快照。

對手的隱藏資訊（未抽頁 pool 內容、pending 效果、SET 內容）一律不外洩。
"""

from __future__ import annotations

import json
from functools import lru_cache

from ..engine.deck import Page
from ..engine.effects import heart_gain, heart_gate
from ..engine.engine import legal_picks, page_atk_for
from ..engine.state import GAME_OVER, Game
from ..paths import data_dir


# 日文**不算**譯文語言：它不是譯文而是權威資料本身（`name_ja`／`effect_ja`／`text_ja`），
# 為它再寫一份譯文就是資料重複，見 add-trilingual-ui 的 card-content〈文本獨立於遊戲資料〉
# 與 design 決策 1。所以即使有人放了 `cards.ja.json`，這裡也不認它。
NOT_A_TRANSLATION = ("ja",)


def _text_langs() -> tuple[str, ...]:
    """有譯文檔的語言，掃 `data/cards.*.json` 得出。

    為什麼掃目錄而不是在這裡列一份清單：跟 `_languages()` 掃 `frontend/i18n/` 同一個理由
    ——清單寫兩處必然漂移。而且 localization〈新增一種語言不需改動程式〉要的就是這件事：
    放進兩個文本檔就會被認得，不必回頭改程式碼裡的一行 tuple。
    """
    found = sorted(p.name[len("cards."):-len(".json")]
                   for p in data_dir().glob("cards.*.json"))
    return tuple(la for la in found if la not in NOT_A_TRANSLATION)


TEXT_LANGS = _text_langs()


@lru_cache(maxsize=None)
def _text(lang: str) -> dict:
    """某語言的文本檔。不存在就回空的——缺譯文不是錯誤，是還沒翻完。

    回空的代價是那個語言的卡名與效果文會落回日文原值，那正是設計好的回退鏈
    （design 決策 2）：退到最可信的那一份，而不是退到空白。
    """
    try:
        return json.loads((data_dir() / f"cards.{lang}.json").read_text(encoding="utf-8"))
    except OSError:
        return {}


def _langs(pick) -> dict:
    """把「某語言 → 該語言的字」收成一個對照。

    查無的語言**不放進來**，不是放 None：前端的回退鏈靠「這個鍵不存在」來決定要不要
    退回日文原值，塞一個 None 進去只會讓它得多判斷一次。
    """
    out = {}
    for lang in TEXT_LANGS:
        v = pick(lang)
        if v:
            out[lang] = v
    return out


def attr_table(lang: str) -> dict:
    """屬性譯名表：日文原值 → 該語言譯名（文本檔的保留鍵 `_attributes`）。"""
    return _text(lang).get("_attributes", {})


def character_table(lang: str) -> dict:
    """角色譯名表：日文角色名 → 該語言譯名（文本檔的保留鍵 `_characters`）。"""
    return _text(lang).get("_characters", {})


def character_text(name_ja: str | None) -> dict:
    """某個日文角色名在各語言的寫法。"""
    if not name_ja:
        return {}
    return _langs(lambda lang: character_table(lang).get(name_ja))


def character_view(ch) -> dict:
    """角色卡面資料（供牌組選單與對戰畫面顯示；base_hp 不含金色化加成）。"""
    return {
        "id": ch.id,
        "name_ja": ch.name_ja,
        "name": character_text(ch.name_ja),
        "partner_ja": ch.partner_ja,
        "partner": character_text(ch.partner_ja),
        "base_hp": ch.base_hp,
        # 頭像出處（卡號 + 卡圖上的比例區塊）；介面自行裁切，見 Character.avatar
        "avatar": ch.avatar,
        "partner_avatar": ch.partner_avatar,
    }


def skill_table(lang: str) -> dict:
    """能力譯名表：日文能力名 → {name, text}（文本檔的保留鍵 `_skills`）。"""
    return _text(lang).get("_skills", {})


def character_full_view(ch) -> dict:
    """角色 + 它兩側的所有能力（供牌組編輯器挑角色與能力）。

    未實作的能力照樣送出去，但標著 `implemented: false`——介面要能說明
    「這個能力還不能掛」，而不是讓它憑空消失、讓人以為原作沒有。
    """
    return {
        **character_view(ch),
        "skills": [{**skill_view(s), "implemented": s.implemented,
                    "unimplemented": s.unimplemented} for s in ch.skills],
    }


def skill_view(skill) -> dict:
    """角色能力（供牌組選單與對戰畫面顯示）。`text_ja` 為權威原文。"""
    return {
        "name_ja": skill.name_ja,
        "name": _langs(lambda lang: skill_table(lang).get(skill.name_ja, {}).get("name")),
        "side": skill.side,
        "owner_ja": skill.owner_ja,
        "owner": character_text(skill.owner_ja),
        "text_ja": skill.text_ja,
        "text": _langs(lambda lang: skill_table(lang).get(skill.name_ja, {}).get("text")),
    }


def attr_text(attribute: str | None) -> dict:
    """屬性在各語言的寫法：日文原值（如「格闘」）→ 繁中（「格鬥」）、英文。

    即使譯名與日文字形相同也要列在譯名表裡（card-content〈屬性譯名完備〉）——
    「相同」與「漏譯」在資料上長得一模一樣，不列就分不出來。
    """
    if not attribute:
        return {}
    return _langs(lambda lang: attr_table(lang).get(attribute))


def card_view(card) -> dict:
    return {
        "number": card.number,
        "name_ja": card.name_ja,
        "name": _langs(lambda lang: _text(lang).get(card.number, {}).get("name")),
        "color": card.color,
        "atk": card.effective_atk,
        "rarity": card.rarity,
        # 屬性的日文原值也送：回退鏈要有東西可退，日文介面要顯示的就是它
        "attribute_ja": card.attribute,
        "attribute": attr_text(card.attribute),
        "exclusive": card.exclusive,
        "effect_ja": card.effect_ja,
        "effect": _langs(lambda lang: _text(lang).get(card.number, {}).get("effect")),
        "effect_icon": card.effect_icon,   # "set" 等；前端據此把 SET 的效果與條件分行
        "image": f"/assets/cards/{card.number}.jpg",
        # 以下四個欄位是組牌要用的（牌組編輯器）：左右位置、專用卡的歸屬角色、
        # 指定頁面、效果是否已實作。都是公開遊戲資料，不含任何一方的隱藏資訊。
        "side": card.side,
        "character_ja": card.character,
        "character": character_text(card.character),
        "page_lock": card.page_lock,
        "implemented": card.implemented,
        # 這張卡的效果最少要幾點心之力才發動（0＝無條件）。編輯器據此提醒
        # 「這頁抽到時還付不起」——心之力每回合 +1，位置決定抽到的回合。
        "heart_gate": heart_gate(card.effects),
        # 這張卡固定加給自己的心之力（保守下限，變動量的不算）。
        # 編輯器拿它判斷「排在前面的頁補不補得上後面那頁的門檻」。
        "heart_gain": heart_gain(card.effects),
    }


def catalog() -> dict:
    """全卡目錄：卡號 → 卡面資料（公開遊戲資料，供前端渲染任何卡號；不含牌組歸屬）。"""
    from ..engine.cards import card_db
    return {no: card_view(card) for no, card in card_db().items()}


def page_view(page: Page | None) -> dict | None:
    if page is None:
        return None
    return {
        "left": card_view(page.left),
        "right": card_view(page.right),
        "color": page.color,
        "atk": page.base_atk,
        "consecutive": page.consecutive,
    }


def _self_view(game: Game, idx: int) -> dict:
    p = game.players[idx]
    return {
        "index": idx,
        "name": p.name,
        "character": character_view(p.deck.character),
        "skills": [skill_view(s) for s in p.deck.skills],
        "hp": p.hp,
        "heart": p.effective_heart,
        "shield": p.shield,
        "body_level": p.body_level,
        "has_set": p.set_slot is not None,
        # 自己的 SET 內容看得見：SET 是「登錄起來等條件成立」，玩家本來就該記得自己設了什麼。
        # 對手的不給（見 _opponent_view）——那是隱藏資訊，知不知道會改變選牌。
        "set": _set_view(p.set_slot),
        "pool_count": len(p.pool),
        "current_page": page_view(p.current_page),
        "current_atk": p.current_atk,
        # 開牌當下的攻擊力。快照也要帶，否則中途載入或重連的客戶端要等到下一回合
        # 開牌才知道基準在哪，這一回合的增減就讀不出來。
        "round_initial_atk": p.round_initial_atk,
    }


def _set_view(slot) -> dict | None:
    """SET 格的內容。只給來源卡號與登錄回合，效果文字由前端查卡表——
    卡面怎麼寫是卡片資料的事，不必在這裡再抄一份。"""
    if slot is None:
        return None
    return {"source": slot.source, "registered_round": slot.registered_round}


def _opponent_view(game: Game, idx: int) -> dict:
    p = game.players[idx]
    return {
        "index": idx,
        "name": p.name,
        "character": character_view(p.deck.character),
        "skills": [skill_view(s) for s in p.deck.skills],
        "hp": p.hp,
        "heart": p.effective_heart,
        "shield": p.shield,
        "body_level": p.body_level,
        "has_set": p.set_slot is not None,
        "pool_count": len(p.pool),
        "current_page": page_view(p.current_page),  # 已開牌，可見
        "current_atk": p.current_atk,
        # 對手的基準值不是隱藏資訊：他開的那一頁已經可見，基準就是那一頁在效果
        # 作用前的合計攻擊力，玩家自己把兩張卡的數字加起來也算得出來。
        "round_initial_atk": p.round_initial_atk,
        # 不含 pool 內容、pending、set_slot 內容
    }


def candidates_view(game: Game, viewer: int) -> list[dict]:
    if game.phase == GAME_OVER or game.picks[viewer] is not None:
        return []
    out = []
    for idx in legal_picks(game, viewer):
        page = page_view(game.players[viewer].deck.pages[idx])
        # 候選上的合計 SHALL 與按下去真的打出來的相同。`page.base_atk` 少算了角色能力
        # 對「還沒打出的見開き」的長期修正（「バトル開始時、相手の手札・山札の⚡-1」
        # 這類），於是賈修對布拉葛時手上每一組都比實際多 1、雷屬性那幾組又少 1。
        # 合計只有 page_atk_for 這一份：開牌時用它，AI 評估候選時用它，這裡也用它。
        page["atk"] = page_atk_for(game, viewer, idx)
        out.append({"index": idx, "page": page})
    return out


def snapshot(game: Game, viewer: int = 0) -> dict:
    opp = game.opponent(viewer)
    return {
        "round": game.round,
        "max_rounds": game.max_rounds,
        "phase": game.phase,
        "first": game.first,
        "viewer": viewer,
        "awaiting_you": game.phase != GAME_OVER and game.picks[viewer] is None,
        "you": _self_view(game, viewer),
        "opponent": _opponent_view(game, opp),
        "candidates": candidates_view(game, viewer),
        "over": game.phase == GAME_OVER,
        "winner": game.winner,
        "draw": game.draw,
        "you_won": (game.phase == GAME_OVER and game.winner == viewer),
    }


# 事件 SHALL NOT 帶出去的欄位名。

# 今天的事件（`Game.emit`）只帶公開盤面——HP、心之力、盾、攻擊力、有沒有 SET 的布林——
# 所以這份名單一個都攔不到。它存在是為了**將來**：`_opponent_view` 已經小心地排除了
# pool 內容、pending 與 set_slot 內容，但那只擋住快照那條路。事件是另一條路，而且
# 兩個人對打時，對手看得到的每一則事件都是他本來不該知道的東西的潛在出口。
#
# 配套的測試（test_online）斷言引擎目前一個都不發這些欄位：這份名單哪天開始真的攔到
# 東西，那條測試會先紅，而不是等到有人在對戰中看到對手的手牌。
PRIVATE_EVENT_KEYS = frozenset({
    "pool", "pending", "hand", "deck", "candidates",
    "set_page", "set_card", "set_slot",
})


def event_view(event: dict, viewer: int) -> dict:
    """一則事件在某個座位眼中的樣子。

    這是事件離開伺服器的**唯一**出口：推送與 `events?since=N` 的回放共用它。今天兩者
    的內容相同，所以看起來像多餘的一層——而正是那個「看起來多餘」會讓人日後只改其中
    一條路。回放是斷線回來的人走的路，也就是最不容易在測試裡被看見的那一條。

    `viewer` 目前沒有被用到：事件裡的索引是絕對座位（`[座位0, 座位1]`），由前端依快照
    的 `viewer` 決定哪一邊是自己。保留這個參數是因為「這則事件該給誰看」本來就該是這個
    函式回答的問題，而不是呼叫端各自判斷。
    """
    return {k: v for k, v in event.items() if k not in PRIVATE_EVENT_KEYS}
