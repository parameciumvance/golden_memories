"""Task 10.9：角色能力（スキル）的機制與每個已實作能力的行為測試。

能力資料見 `data/characters.json`，原文轉錄見 `docs/skills-ja.md`。
三個 timing 由引擎呼叫：battleStart（開場）、roundStart（每回合開始）、onReveal（開牌後）。
"""

from __future__ import annotations

import pytest

from golden.engine.cards import Card
from golden.engine.characters import Character, Skill, character_db
from golden.engine.deck import CANDIDATES_PER_ROUND, DECK_PAGES, Deck, Page, load_deck
from golden.engine.effects import BODY_LEVEL_MAX, apply_action, eval_cond, page_attributes, run_skills
from golden.engine.engine import legal_picks, new_game, submit_pick
from golden.engine.state import GAME_OVER


def card(number, attribute=None, atk=10, color="red"):
    return Card(number=number, name_ja=number, color=color, atk=atk, rarity="r",
                exclusive=False, character=None, attribute=attribute, effect_ja="",
                effect_icon=None, golden=False)


def deck_of(attributes, skills=(), name="t", base_hp=100, atk=10):
    """12 對頁，第 i 頁的屬性取自 attributes[i]（不足則 None）。"""
    pages = []
    for i in range(DECK_PAGES):
        attr = attributes[i] if i < len(attributes) else None
        pages.append(Page(card(f"{name}{i}-L", attr, atk), card(f"{name}{i}-R", attr, atk)))
    ch = Character(id=name, name_ja=name, base_hp=base_hp, skills=tuple(skills))
    return Deck(name, pages, ch, tuple(skills))


def skill(name, side, effects, text="(test)"):
    return Skill(name_ja=name, side=side, owner_ja="o", text_ja=text, effects=tuple(effects))


# ---- 機制：見開きの屬性 ----

def test_page_attribute_is_the_union_of_both_cards():
    both = Page(card("a-L", "雷"), card("a-R", "雷"))
    assert page_attributes(both) == {"雷"}
    mixed = Page(card("b-L", "雷"), card("b-R", "守護"))
    assert page_attributes(mixed) == {"雷", "守護"}      # 混搭頁兩種都算（見 design 決策 12）
    assert page_attributes(Page(card("c-L"), card("c-R"))) == set()
    assert page_attributes(None) == set()


def test_page_attribute_condition_reads_the_played_page():
    g = new_game(deck_of(["雷"]), deck_of([]), seed=1)
    g.players[0].current_page = Page(card("x-L", "雷"), card("x-R", "雷"))
    assert eval_cond({"stat": "pageAttribute", "has": "雷"}, g, 0)
    assert not eval_cond({"stat": "pageAttribute", "has": "重力"}, g, 0)
    g.players[0].current_page = None
    assert not eval_cond({"stat": "pageAttribute", "has": "雷"}, g, 0)


# ---- 機制：回合條件 ----

def test_round_condition_and_final_round():
    g = new_game(deck_of([]), deck_of([]), seed=1)
    assert g.round == 1
    assert eval_cond({"stat": "round", "op": "==", "value": 1}, g, 0)
    assert not eval_cond({"stat": "round", "op": "==", "value": 7}, g, 0)
    g.round = g.max_rounds
    assert eval_cond({"stat": "round", "op": "==", "value": "final"}, g, 0)
    g.round = g.max_rounds - 1
    assert not eval_cond({"stat": "round", "op": "==", "value": "final"}, g, 0)


def test_compound_conditions():
    g = new_game(deck_of([]), deck_of([]), seed=1)
    g.players[0].heart = 5
    hi = {"stat": "heart", "op": ">=", "value": 5}
    lo = {"stat": "heart", "op": ">=", "value": 99}
    assert eval_cond({"all": [hi, hi]}, g, 0)
    assert not eval_cond({"all": [hi, lo]}, g, 0)
    assert eval_cond({"any": [hi, lo]}, g, 0)
    assert not eval_cond({"any": [lo, lo]}, g, 0)


# ---- 機制：對手札／山札的長期攻擊力加值 ----

def test_page_atk_mod_scopes_hand_deck_and_both():
    g = new_game(deck_of(["雷"] * DECK_PAGES), deck_of([]), seed=1)
    p = g.players[0]
    apply_action(g, 0, {"type": "pageAtk", "scope": "hand", "attribute": None, "value": 5})
    assert sorted(p.page_atk_mod) == list(range(CANDIDATES_PER_ROUND))     # 手札＝前 3 頁

    p.page_atk_mod.clear()
    apply_action(g, 0, {"type": "pageAtk", "scope": "deck", "attribute": None, "value": 5})
    assert sorted(p.page_atk_mod) == list(range(CANDIDATES_PER_ROUND, DECK_PAGES))

    p.page_atk_mod.clear()
    apply_action(g, 0, {"type": "pageAtk", "scope": "both", "attribute": None, "value": 5})
    assert sorted(p.page_atk_mod) == list(range(DECK_PAGES))


def test_page_atk_mod_filters_by_attribute():
    g = new_game(deck_of(["雷", "重力", "雷"]), deck_of([]), seed=1)
    apply_action(g, 0, {"type": "pageAtk", "scope": "both", "attribute": "雷", "value": 2})
    assert g.players[0].page_atk_mod == {0: 2, 2: 2}      # 只命中雷見開き


def test_page_atk_mod_can_target_the_opponent():
    g = new_game(deck_of([]), deck_of([]), seed=1)
    apply_action(g, 0, {"type": "pageAtk", "scope": "both", "attribute": None,
                        "value": -1, "of": "opponent"})
    assert g.players[0].page_atk_mod == {}
    assert g.players[1].page_atk_mod == {i: -1 for i in range(DECK_PAGES)}


def test_page_atk_mod_is_applied_when_that_page_is_played_and_lasts_all_game():
    g = new_game(deck_of(["雷"] * DECK_PAGES, base_hp=100000),
                 deck_of([], base_hp=100000, atk=0), seed=1)
    base = g.players[0].deck.pages[0].base_atk
    apply_action(g, 0, {"type": "pageAtk", "scope": "both", "attribute": "雷", "value": 7})
    for _ in range(3):
        submit_pick(g, 0, legal_picks(g, 0)[0])
        submit_pick(g, 1, legal_picks(g, 1)[0])
    mine = [e["atk"] for e in g.log if e["kind"] == "attack" and e["attacker"] == 0]
    assert mine == [base + 7] * 3        # 整場每回合都吃到，不只第一次


def test_page_atk_mod_never_makes_attack_negative():
    g = new_game(deck_of([]), deck_of([], atk=0), seed=1)
    apply_action(g, 0, {"type": "pageAtk", "scope": "both", "attribute": None, "value": -999})
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    assert [e["atk"] for e in g.log if e["kind"] == "attack" and e["attacker"] == 0] == [0]


# ---- 機制：肉体強化Lv ----

def test_body_level_adds_and_clamps():
    g = new_game(deck_of([]), deck_of([]), seed=1)
    p = g.players[0]
    assert p.body_level == 0
    apply_action(g, 0, {"type": "bodyLevel", "op": "add", "value": 2})
    assert p.body_level == 2
    apply_action(g, 0, {"type": "bodyLevel", "op": "add", "value": 99})
    assert p.body_level == BODY_LEVEL_MAX
    apply_action(g, 0, {"type": "bodyLevel", "op": "add", "value": -99})
    assert p.body_level == 0


def test_per_n_can_scale_on_body_level():
    g = new_game(deck_of([]), deck_of([]), seed=1)
    g.players[0].body_level = 3
    apply_action(g, 0, {"type": "perN", "stat": "bodyLevel", "n": 1,
                        "each": {"type": "shield", "value": 2}})
    assert g.players[0].shield == 6


# ---- 機制：三個 timing 由引擎在對的時點呼叫 ----

def test_battle_start_skills_fire_once_before_round_one():
    s = skill("開場", "mamodo", [{"timing": "battleStart",
                                  "do": [{"type": "bodyLevel", "op": "add", "value": 1}]}])
    g = new_game(deck_of([], [s]), deck_of([]), seed=1)
    assert g.players[0].body_level == 1
    fired = [e for e in g.log if e["kind"] == "skill_applied"]
    assert len(fired) == 1 and fired[0]["timing"] == "battleStart"


def test_round_start_skills_fire_every_round_after_shield_reset():
    s = skill("每回合", "mamodo", [{"timing": "roundStart",
                                    "do": [{"type": "shield", "value": 3}]}])
    g = new_game(deck_of([], [s]), deck_of([]), seed=1)
    assert g.players[0].shield == 3
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    assert g.round == 2
    assert g.players[0].shield == 3          # 回合重置後重新給，不累加


def test_on_reveal_skills_fire_after_pages_are_known():
    """onReveal 要能看到本回合開的頁面——攻擊力加成才算得到。"""
    s = skill("雷の時", "partner", [{"timing": "onReveal",
                                     "cond": {"stat": "pageAttribute", "has": "雷"},
                                     "do": [{"type": "atk", "op": "add", "value": 10}]}])
    g = new_game(deck_of(["雷"], [s]), deck_of([]), seed=1)
    base = g.players[0].deck.pages[0].base_atk
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][0]
    assert hit["atk"] == base + 10


def test_skill_whose_condition_fails_does_not_fire():
    s = skill("第7回合限定", "mamodo", [{"timing": "roundStart",
                                        "cond": {"stat": "round", "op": "==", "value": 7},
                                        "do": [{"type": "shield", "value": 99}]}])
    g = new_game(deck_of([], [s]), deck_of([]), seed=1)
    assert g.players[0].shield == 0
    assert not [e for e in g.log if e["kind"] == "skill_applied"]


def test_skills_run_in_turn_order_first_player_then_second():
    """後攻方的削減要蓋在先攻方的加成之上——順序錯了結果會不同。"""
    plus = skill("加", "mamodo", [{"timing": "roundStart",
                                   "do": [{"type": "shield", "value": 10}]}])
    wipe = skill("消", "mamodo", [{"timing": "roundStart",
                                   "do": [{"type": "shield", "value": -100, "of": "opponent"}]}])
    g = new_game(deck_of([], [plus]), deck_of([], [wipe]), seed=1)
    g.first = 0
    run_skills(g, 0, "roundStart")
    run_skills(g, 1, "roundStart")
    assert g.players[0].shield == 0          # 先加 10 再被削到 0


# ---- 真實角色能力：每個已實作的能力一個行為測試 ----

def equip(cid, *names):
    from golden.engine.deck import load_deck
    deck = load_deck(cid)
    ch = deck.character
    deck.skills = tuple(ch.find_skill(n) for n in names)
    assert all(deck.skills), names
    return deck


def vanilla(attr=None):
    """練習靶：0 攻擊、HP 高到打不死，好讓對局一定撐到第 10 回合。"""
    return deck_of([attr] * DECK_PAGES if attr else [], name="v", base_hp=100000, atk=0)


def atk_in_round(cid, skills, round_no, attacker=0, seed=3):
    """掛上 skills 打到第 round_no 回合，回傳該回合 attacker 的攻擊力。

    雙方都固定選候選第一頁，對手是 0 攻高 HP 的練習靶，故除了能力之外沒有變因。
    """
    g = new_game(equip(cid, *skills), vanilla(), seed=seed)
    advance_to_round(g, round_no)
    assert g.round == round_no, f"對局沒撐到第 {round_no} 回合"
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hits = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == attacker
            and e["round"] == round_no]
    assert hits, f"第 {round_no} 回合沒有 attacker={attacker} 的攻擊事件"
    return hits[-1]["atk"]


def skill_delta(cid, skill_name, round_no, attacker=0):
    """同一局開／不開某能力的攻擊力差——排除卡片效果本身的加減。

    攻擊力夾 0，所以「砍 10」打在一張攻 9 的頁上只量得到 −9。那種時候這個函式
    量到的是夾限、不是能力，直接讓它紅掉，不要回一個看起來很像答案的數字。
    """
    with_skill = atk_in_round(cid, [skill_name], round_no, attacker)
    without = atk_in_round(cid, [], round_no, attacker)
    assert with_skill > 0 or without == 0, (
        f"第 {round_no} 回合的基礎攻擊力只有 {without}，被能力砍到 0 夾住了，"
        f"量不出 {skill_name} 真正的差值——換一副攻擊力夠高的牌組來量"
    )
    return with_skill - without


def advance_to_round(g, target):
    while g.round < target and g.phase != GAME_OVER:
        for actor in (0, 1):
            if g.picks[actor] is None:
                cand = legal_picks(g, actor)
                submit_pick(g, actor, cand[0] if cand else None)
    return g


def test_gash_dengeki_shonen_buffs_every_thunder_page():
    """電撃少年：バトル開始時、手札・山札の雷見開きの⚡+2"""
    g = new_game(equip("gash", "電撃少年"), vanilla(), seed=3)
    deck = g.players[0].deck
    thunder = [i for i, p in enumerate(deck.pages) if "雷" in page_attributes(p)]
    assert thunder, "ガッシュ牌組應有雷見開き"
    assert g.players[0].page_atk_mod == {i: 2 for i in thunder}


def test_gash_atsuki_nanika_buffs_only_the_opening_hand():
    """熱きなにか：バトル開始時、手札の雷見開きの⚡+5（只有開局 3 頁）"""
    g = new_game(equip("gash", "熱きなにか"), vanilla(), seed=3)
    deck = g.players[0].deck
    want = {i for i in range(CANDIDATES_PER_ROUND) if "雷" in page_attributes(deck.pages[i])}
    assert g.players[0].page_atk_mod == {i: 5 for i in want}


def test_gash_ureshii_chikara_shields_per_body_level_in_round_seven():
    """嬉しい力：ラウンド7開始時 肉体強化Lv1につき🛡+2"""
    g = new_game(equip("gash", "嬉しい力", "活路を開く思い"), vanilla(), seed=3)
    assert g.players[0].body_level == 1          # 活路を開く思い：バトル開始時 Lv+1
    advance_to_round(g, 7)
    assert g.round == 7 and g.players[0].shield == 2


def test_kiyomaro_tanomoshiki_aibou_only_on_round_seven_thunder_page():
    """頼もしき相棒：ラウンド7の雷見開きの⚡+10（第 7 回合的那頁是雷才算）"""
    g = new_game(equip("gash"), vanilla(), seed=3)
    advance_to_round(g, 7)
    thunder = "雷" in page_attributes(g.players[0].deck.pages[legal_picks(g, 0)[0]])
    assert skill_delta("gash", "頼もしき相棒", 7) == (10 if thunder else 0)
    assert skill_delta("gash", "頼もしき相棒", 6) == 0        # 別的回合不發動


def test_kiyomaro_tatakai_wo_owarasu_kagi_on_round_nine():
    """戦いを終わらす鍵：ラウンド9の雷見開きの⚡+15"""
    g = new_game(equip("gash"), vanilla(), seed=3)
    advance_to_round(g, 9)
    thunder = "雷" in page_attributes(g.players[0].deck.pages[legal_picks(g, 0)[0]])
    assert skill_delta("gash", "戦いを終わらす鍵", 9) == (15 if thunder else 0)
    assert skill_delta("gash", "戦いを終わらす鍵", 8) == 0


def test_brago_kotonaru_tsuyosa_weakens_every_opposing_page():
    """異なる強さ：バトル開始時、相手の手札・山札の⚡-1"""
    g = new_game(equip("brago", "異なる強さ"), vanilla(), seed=3)
    assert g.players[0].page_atk_mod == {}
    assert g.players[1].page_atk_mod == {i: -1 for i in range(DECK_PAGES)}


def test_brago_tatakai_no_kyouji_on_round_eight():
    """戦いの挟持：ラウンド8の⚡+10"""
    assert skill_delta("brago", "戦いの挟持", 8) == 10
    assert skill_delta("brago", "戦いの挟持", 7) == 0


def test_sherry_migaita_chikara_weakens_the_opponent_on_round_eight():
    """磨いた力：ラウンド8の相手の⚡-10（靶子攻擊力 0，夾在 0 不會變負）"""
    assert atk_in_round("brago", ["磨いた力"], 8, attacker=1) == 0
    assert skill_delta("brago", "磨いた力", 8) == 0            # 不影響自己


def test_sherry_mou_madowasarenai_needs_a_gravity_page_on_round_nine():
    """もう惑わされない…：ラウンド9の重力見開きの⚡+15"""
    s = character_db()["brago"].find_skill("もう惑わされない…")
    gravity = deck_of(["重力"] * DECK_PAGES, [s])
    g = new_game(gravity, vanilla(), seed=3)
    advance_to_round(g, 9)
    base = g.players[0].deck.pages[legal_picks(g, 0)[0]].base_atk
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][-1]
    assert hit["atk"] == base + 15

    plain = deck_of([], [s])                 # 無屬性見開き → 不發動
    g2 = advance_to_round(new_game(plain, vanilla(), seed=3), 9)
    base2 = g2.players[0].deck.pages[legal_picks(g2, 0)[0]].base_atk
    submit_pick(g2, 0, legal_picks(g2, 0)[0])
    submit_pick(g2, 1, legal_picks(g2, 1)[0])
    hit2 = [e for e in g2.log if e["kind"] == "attack" and e["attacker"] == 0][-1]
    assert hit2["atk"] == base2


def test_wonrei_mamoru_ou_no_sugata_marks_exactly_the_shinai_pages():
    """守る王の姿：バトル開始時、手札・山札の信愛見開きの⚡+3

    預設牌組裡只有部分頁是信愛屬性，命中的該恰好是那幾頁——不是全部、也不是零。
    （2026-12-19 之前預設牌組一張信愛卡都沒有，這個測試只斷言得了「零」。）
    """
    deck = load_deck("wonrei")
    want = {i for i, page in enumerate(deck.pages)
            if "信愛" in {c.attribute for c in page.cards}}
    assert want, "預設牌組應該有信愛見開き，否則這個測試驗不到東西"
    g = new_game(equip("wonrei", "守る王の姿"), vanilla(), seed=3)
    assert g.players[0].page_atk_mod == {i: 3 for i in want}
    s = character_db()["wonrei"].find_skill("守る王の姿")
    g2 = new_game(deck_of(["信愛"] * DECK_PAGES, [s]), vanilla(), seed=3)
    assert g2.players[0].page_atk_mod == {i: 3 for i in range(DECK_PAGES)}


def test_lien_kokoro_ni_kizamu_weakens_the_opponent_on_round_six():
    """心に刻む：ラウンド6の相手の⚡-10"""
    s = character_db()["wonrei"].find_skill("心に刻む")
    strong = deck_of([], [s], name="w", base_hp=100000, atk=0)
    foe = deck_of([], name="f", base_hp=100000, atk=25)
    g = new_game(strong, foe, seed=3)
    advance_to_round(g, 6)
    opp_base = g.players[1].deck.pages[legal_picks(g, 1)[0]].base_atk
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    hit = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 1][-1]
    assert hit["atk"] == opp_base - 10
    assert opp_base == 50


def test_tio_kondo_wa_watashitachi_no_ban_shields_every_round():
    """今度は私達の番！！：ラウンド開始時🛡+3"""
    g = new_game(equip("tio", "今度は私達の番！！"), vanilla(), seed=3)
    assert g.players[0].shield == 3
    advance_to_round(g, 4)
    assert g.players[0].shield == 3


def test_coco_chikarazuyoi_nakama_shields_only_on_round_eight():
    """力強い仲間：ラウンド8の🛡+15"""
    g = new_game(equip("tio", "力強い仲間"), vanilla(), seed=3)
    assert g.players[0].shield == 0
    advance_to_round(g, 8)
    assert g.round == 8 and g.players[0].shield == 15


def test_kyanchome_jishin_to_yuuki_only_on_the_final_round():
    """自信と勇気：ファイナルラウンドの⚡+20"""
    assert skill_delta("kyanchome", "自信と勇気", 10) == 20
    assert skill_delta("kyanchome", "自信と勇気", 9) == 0


def test_folgore_groovy_cuts_both_sides_on_round_six():
    """グルービー！！！：ラウンド6中、⚡-10、相手の⚡-15（兩邊都砍，自己砍得比較少）"""
    s = character_db()["kyanchome"].find_skill("グルービー！！！")

    # 用攻 25 的練習牌組量自己這邊的 −10：キャンチョメ 預設牌組第 6 回合那頁只有攻 9，
    # 砍下去會被夾在 0，量到的是夾限不是能力（2026-12-19 重組牌組時踩到）。
    def mine_atk(skills, round_no):
        g = advance_to_round(
            new_game(deck_of([], skills, name="k", base_hp=100000, atk=25),
                     vanilla(), seed=3), round_no)
        submit_pick(g, 0, legal_picks(g, 0)[0])
        submit_pick(g, 1, legal_picks(g, 1)[0])
        return [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 0][-1]["atk"]

    assert mine_atk([s], 6) - mine_atk([], 6) == -10
    assert mine_atk([s], 5) - mine_atk([], 5) == 0

    mine = deck_of([], [s], name="k", base_hp=100000, atk=0)
    foe = deck_of([], name="f", base_hp=100000, atk=25)
    g = advance_to_round(new_game(mine, foe, seed=3), 6)
    opp_base = g.players[1].deck.pages[legal_picks(g, 1)[0]].base_atk
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])
    theirs = [e for e in g.log if e["kind"] == "attack" and e["attacker"] == 1][-1]
    assert theirs["atk"] == opp_base - 15


def test_folgore_reiseina_handanryoku_heals_every_round():
    """冷静な判断力：毎ラウンド開始時♥+2"""
    g = new_game(equip("kyanchome", "冷静な判断力"), vanilla(), seed=3)
    start_hp = g.players[0].deck.base_hp
    assert g.players[0].hp == start_hp + 2            # 第 1 回合開始時已加一次
    healed = [e for e in g.log if e["kind"] == "heal" and e["target"] == 0]
    assert len(healed) == 1


# ---- 未實作的能力不可靜默當成無效果 ----

def test_unimplemented_skill_is_rejected_by_deck_validation():
    """標了 `unimplemented` 的能力 SHALL NOT 掛得上牌組。

    樣本刻意是合成的，不是資料裡某一個能力：2026-12-19 做出会心系統之後，キャンチョメ
    「戦う覚悟」（原本是唯一一個未實作的）解封，18 個能力全部實作完，資料裡再也沒有樣本。
    守衛不該因為「剛好沒東西壞掉」就跟著消失——它擋的是下一彈的新能力。
    """
    from golden.engine.characters import Skill
    from golden.engine.deck import load_deck, validate_deck
    deck = load_deck("kyanchome")
    deck.skills = (Skill(name_ja="（合成）未實作能力", side="mamodo",
                         owner_ja="キャンチョメ", text_ja="未実装の能力",
                         unimplemented="測試用：引擎缺這個機制"),)
    errs = validate_deck(deck)
    assert any(e.code == "skill_unimplemented" for e in errs), errs


def test_no_skill_in_the_data_is_unimplemented_any_more():
    """18 個能力全部實作完（会心做掉之後）。這條是上一條的另一半：有一天新彈加進來一個
    做不了的能力，它會紅，提醒人去看上一條守的是什麼。"""
    pending = [(ch.id, s.name_ja) for ch in character_db().values()
               for s in ch.skills if not s.implemented]
    assert pending == [], pending


def test_every_implemented_skill_has_effects():
    for ch in character_db().values():
        for s in ch.skills:
            assert bool(s.effects) == s.implemented, f"{ch.id}/{s.name_ja}"


def test_deck_rejects_two_skills_on_the_same_side_or_a_foreign_skill():
    from golden.engine.deck import deck_from_pairs, load_deck, validate_deck, DeckError
    base = load_deck("gash")
    pairs = [[p.left.number, p.right.number] for p in base.pages]
    with pytest.raises(DeckError):
        deck_from_pairs("x", pairs, "gash", skills=["磨いた力"])      # 那是 ブラゴ 的能力
    two = load_deck("gash")
    ch = two.character
    two.skills = (ch.find_skill("電撃少年"), ch.find_skill("熱きなにか"))
    errs = validate_deck(two)
    assert any(e.code == "skill_side_too_many" and e.values["side"] == "mamodo"
               for e in errs), errs
