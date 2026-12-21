"""視角過濾：把對局狀態轉成某位玩家可見的快照。

對手的隱藏資訊（未抽頁 pool 內容、pending 效果、SET 內容）一律不外洩。
"""

from __future__ import annotations

import json
from functools import lru_cache

from ..engine.deck import Page
from ..engine.effects import heart_gain, heart_gate
from ..engine.engine import legal_picks
from ..engine.state import GAME_OVER, Game
from ..paths import data_dir


@lru_cache(maxsize=1)
def _i18n() -> dict:
    try:
        return json.loads((data_dir() / "cards.zh-TW.json").read_text(encoding="utf-8"))
    except OSError:
        return {}


def attr_table() -> dict:
    """屬性譯名表：日文原值 → 繁中譯名（cards.zh-TW.json 的保留鍵 `_attributes`）。"""
    return _i18n().get("_attributes", {})


def character_table() -> dict:
    """角色譯名表：日文角色名 → 繁中譯名（cards.zh-TW.json 的保留鍵 `_characters`）。"""
    return _i18n().get("_characters", {})


def character_view(ch) -> dict:
    """角色卡面資料（供牌組選單與對戰畫面顯示；base_hp 不含金色化加成）。"""
    return {
        "id": ch.id,
        "name_ja": ch.name_ja,
        "name": character_table().get(ch.name_ja) or ch.name_ja,
        "partner_ja": ch.partner_ja,
        "partner": character_table().get(ch.partner_ja) or ch.partner_ja,
        "base_hp": ch.base_hp,
        # 頭像出處（卡號 + 卡圖上的比例區塊）；介面自行裁切，見 Character.avatar
        "avatar": ch.avatar,
        "partner_avatar": ch.partner_avatar,
    }


def skill_table() -> dict:
    """能力譯名表：日文能力名 → {name, text}（cards.zh-TW.json 的保留鍵 `_skills`）。"""
    return _i18n().get("_skills", {})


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
    tr = skill_table().get(skill.name_ja, {})
    return {
        "name_ja": skill.name_ja,
        "name": tr.get("name") or skill.name_ja,
        "side": skill.side,
        "owner_ja": skill.owner_ja,
        "owner": character_table().get(skill.owner_ja) or skill.owner_ja,
        "text_ja": skill.text_ja,
        "text": tr.get("text") or skill.text_ja,
    }


def attr_zh(attribute: str | None) -> str | None:
    """屬性中譯：日文原值（如「格闘」）→ 繁中（「格鬥」）。查無對應時原樣回傳。"""
    if not attribute:
        return attribute
    return attr_table().get(attribute) or attribute


def card_view(card) -> dict:
    tr = _i18n().get(card.number, {})
    return {
        "number": card.number,
        "name_ja": card.name_ja,
        "name": tr.get("name") or card.name_ja,
        "color": card.color,
        "atk": card.effective_atk,
        "rarity": card.rarity,
        "attribute": attr_zh(card.attribute),
        "exclusive": card.exclusive,
        "effect_ja": card.effect_ja,
        "effect": tr.get("effect") or card.effect_ja,
        "effect_icon": card.effect_icon,   # "set" 等；前端據此把 SET 的效果與條件分行
        "image": f"/assets/cards/{card.number}.jpg",
        # 以下四個欄位是組牌要用的（牌組編輯器）：左右位置、專用卡的歸屬角色、
        # 指定頁面、效果是否已實作。都是公開遊戲資料，不含任何一方的隱藏資訊。
        "side": card.side,
        "character_ja": card.character,
        "character": character_table().get(card.character) or card.character,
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
        # 不含 pool 內容、pending、set_slot 內容
    }


def candidates_view(game: Game, viewer: int) -> list[dict]:
    if game.phase == GAME_OVER or game.picks[viewer] is not None:
        return []
    out = []
    for idx in legal_picks(game, viewer):
        out.append({"index": idx, "page": page_view(game.players[viewer].deck.pages[idx])})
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
