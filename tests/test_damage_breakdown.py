"""傷害的推導：`battle-engine`〈攻擊傷害的推導過程隨事件留存〉。

推導是**說明**，不是第二套算法。所以這裡最重要的一條不是任何單項的形狀，而是
〈推導與結果一致〉：逐項套用後必須等於事件自己回報的傷害。單項的形狀可以討論，
對不上就是推導在說謊，而說謊的推導比沒有推導更糟。
"""

from __future__ import annotations

import random

from golden.engine.cards import GOLDEN_ATK_BONUS, Card, load_cards
from golden.engine.characters import Character
from golden.engine.deck import CONSECUTIVE_BONUS, DECK_PAGES, Deck, Page
from golden.engine.engine import legal_picks, new_game, submit_pick
from golden.engine.rules import HouseRules

TEST_CHAR = Character(id="t", name_ja="テスト", base_hp=100)

NO_CHANCE = HouseRules(crit_base_rate_percent=0, crit_damage_percent=150,
                       evasion_base_rate_percent=0)
ALWAYS_CRIT = HouseRules(crit_base_rate_percent=100, crit_damage_percent=150,
                         evasion_base_rate_percent=0)
ALWAYS_EVADE = HouseRules(crit_base_rate_percent=0, crit_damage_percent=150,
                          evasion_base_rate_percent=100)


def card(number, atk=10, effects=(), color="red", golden=False):
    return Card(number=number, name_ja=number, color=color, atk=atk, rarity="r",
                exclusive=False, character=None, attribute=None, effect_ja="",
                effect_icon=None, effects=tuple(effects), golden=golden)


def deck(name, left, right, char=TEST_CHAR, skills=()):
    return Deck(name, [Page(left, right)] * DECK_PAGES, char, tuple(skills))


def vanilla(name, atk=10):
    return deck(name, card(f"{name}-L", atk), card(f"{name}-R", atk))


def one_round(g):
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])


def attacks(g, attacker=None):
    return [e for e in g.log if e["kind"] == "attack"
            and (attacker is None or e["attacker"] == attacker)]


def kinds(ev):
    return [p["kind"] for p in ev["breakdown"]]


# ---------- 1. 攻擊力的組成說得出來 ----------

def test_a_cards_printed_attack_and_its_golden_bonus_are_separable():
    """卡面攻擊力與金色化加成 SHALL 分開說得出來，相加仍等於 effective_atk。

    分開的是說法不是算法——`effective_atk` 的值與語意都沒變，牌組驗證與 AI 評估
    還在用它。
    """
    plain, gold = card("x-L", 7), card("y-L", 7, golden=True)
    assert plain.golden_atk_bonus == 0
    assert gold.golden_atk_bonus == GOLDEN_ATK_BONUS
    for c in (plain, gold):
        assert c.atk + c.golden_atk_bonus == c.effective_atk


def test_every_legal_page_in_the_pool_adds_up_to_its_own_attack():
    """頁面攻擊力的組成相加 SHALL 等於 base_atk——對整個卡池的每一個同色頁面。

    這條是推導能不能信的地基：組成與加總一旦各算各的，推導就會說出一個與傷害
    對不上的故事，而那比沒有推導更糟。
    """
    pool = load_cards()
    lefts = [c for c in pool.values() if c.side == "L"]
    rights = [c for c in pool.values() if c.side == "R"]
    seen_consecutive = 0
    for left in lefts:
        for right in rights:
            if right.color != left.color:
                continue
            page = Page(left, right)
            parts = page.atk_parts
            assert sum(p["value"] for p in parts) == page.base_atk, \
                f"{left.number}+{right.number} 的組成相加不等於 base_atk"
            if page.consecutive:
                seen_consecutive += 1
                assert any(p["kind"] == "consecutive" and p["value"] == CONSECUTIVE_BONUS
                           for p in parts), f"{left.number}+{right.number} 是連號卻沒有連號加成項"
    assert seen_consecutive, "卡池裡一個連號頁面都沒有，這條測試就沒在測東西"


def test_a_page_that_is_not_consecutive_has_no_bonus_line():
    """沒發生的事 SHALL NOT 佔位：不是連號就沒有連號那一項，不是留一個 +0。"""
    page = Page(card("01-001L", 5), card("01-100R", 5))
    assert not page.consecutive
    assert "consecutive" not in [p["kind"] for p in page.atk_parts]


def test_a_character_ability_that_buffs_a_page_says_which_ability_it_was():
    """角色能力對該頁的長期修正 SHALL 在推導中說得出來源。"""
    buff = [{"timing": "battleStart",
             "do": [{"type": "pageAtk", "value": 3, "scope": "both", "of": "self"}]}]
    from golden.engine.characters import Skill
    skill = Skill(name_ja="テスト能力", side="mamodo", owner_ja="テスト",
                  text_ja="バトル開始時、自分の見開きの攻+3", effects=tuple(buff))
    d = deck("buffed", card("b-L", 10), card("b-R", 10), skills=(skill,))
    g = new_game(d, vanilla("plain"), seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    mods = [p for p in ev["breakdown"] if p["kind"] == "page_mod"]
    assert mods, "角色能力的長期修正沒有進推導"
    assert mods[0]["value"] == 3
    assert mods[0].get("skill") == "テスト能力", f"說不出來源：{mods[0]}"


# ---------- 2. 效果對攻擊力的改動 ----------

def test_an_effect_that_changes_the_attack_says_which_card_did_it():
    """效果改動攻擊力 SHALL 在推導中成為一項，說得出是哪張卡、改動前後的值。"""
    buff = [{"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": 5,
                                        "of": "self"}]}]
    d = deck("buff", card("01-001L", 10, buff), card("01-002R", 10))
    g = new_game(d, vanilla("plain"), seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    effs = [p for p in ev["breakdown"] if p["kind"] == "effect"]
    assert len(effs) == 1, f"效果修正項數不對：{ev['breakdown']}"
    assert effs[0]["op"] == "add" and effs[0]["value"] == 5
    assert effs[0]["after"] - effs[0]["before"] == 5
    assert effs[0]["card"] == "01-001L", f"說不出來源：{effs[0]}"


def test_the_engine_announces_an_attack_change_as_it_happens():
    """效果改動攻擊力 SHALL 發出事件——否則玩家只看到攻擊力條無聲地變動。"""
    buff = [{"timing": "onUse", "do": [{"type": "atk", "op": "mul", "value": 2,
                                        "of": "self"}]}]
    d = deck("buff", card("01-001L", 10, buff), card("01-002R", 10))
    g = new_game(d, vanilla("plain"), seed=1, rules=NO_CHANCE)
    one_round(g)
    changes = [e for e in g.log if e["kind"] == "atk_change"]
    assert len(changes) == 1, f"沒有發出 atk_change：{[e['kind'] for e in g.log]}"
    c = changes[0]
    # 10+10 再加 CONSECUTIVE_BONUS：01-001L 與 01-002R 是原生搭檔（連號）
    assert c["before"] == 20 + CONSECUTIVE_BONUS
    assert c["op"] == "mul" and c["after"] == c["before"] * 2
    assert c["card"] == "01-001L"


def test_an_effect_that_changes_nothing_is_not_part_of_the_derivation():
    """跑了但沒改到數字的效果 SHALL NOT 進推導——它不是這個數字的來歷。"""
    noop = [{"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": 0,
                                        "of": "self"}]}]
    d = deck("noop", card("01-001L", 10, noop), card("01-002R", 10))
    g = new_game(d, vanilla("plain"), seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    assert not [p for p in ev["breakdown"] if p["kind"] == "effect"]
    assert not [e for e in g.log if e["kind"] == "atk_change"]


def test_a_blocked_change_never_reaches_the_derivation():
    """被擋下的改動 SHALL NOT 進推導：它沒有發生過。"""
    shut = [{"timing": "onUse", "do": [{"type": "block", "what": "atkChange",
                                        "of": "self"}]}]
    cut = [{"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": -5,
                                       "of": "opponent"}]}]
    # 先攻方關掉自己的攻擊力變更，後攻方才來扣——順序由 seed 決定，兩邊都放同一組效果
    d0 = deck("shut", card("01-001L", 10, shut), card("01-002R", 10))
    d1 = deck("cut", card("01-003L", 10, cut), card("01-004R", 10))
    g = new_game(d0, d1, seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    assert not [p for p in ev["breakdown"] if p["kind"] == "effect"], \
        f"被擋下的改動進了推導：{ev['breakdown']}"
    assert [e for e in g.log if e["kind"] == "atk_change_blocked"]


def test_the_trace_does_not_leak_into_the_next_round():
    """推導是本回合的事 SHALL NOT 把上一回合的修正帶進來。"""
    buff = [{"timing": "onUse", "do": [{"type": "atk", "op": "add", "value": 5,
                                        "of": "self"}]}]
    d = deck("buff", card("01-001L", 10, buff), card("01-002R", 10))
    g = new_game(d, vanilla("plain"), seed=1, rules=NO_CHANCE)
    one_round(g)
    one_round(g)
    for ev in attacks(g, 0):
        effs = [p for p in ev["breakdown"] if p["kind"] == "effect"]
        assert len(effs) == 1, f"第二回合的推導含上一回合的項目：{ev['breakdown']}"


# ---------- 3. 推導本身 ----------

def test_a_plain_attack_derives_from_the_two_cards():
    """一次普通攻擊的推導 SHALL 從兩張卡各自的貢獻開始。"""
    g = new_game(vanilla("a", 10), vanilla("b", 10), seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    assert kinds(ev) == ["card_atk", "card_atk"]
    assert ev["breakdown"][-1]["after"] == ev["damage"] == 20


def test_golden_cards_show_their_bonus_as_its_own_line():
    gold = deck("g", card("g-L", 10, golden=True), card("g-R", 10, golden=True))
    g = new_game(gold, vanilla("plain"), seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    assert kinds(ev) == ["card_atk", "golden", "card_atk", "golden"]
    assert ev["damage"] == 22


def test_a_crit_states_its_multiplier_and_that_the_number_is_ours():
    """会心 SHALL 列出倍率與套用後的攻擊力，並 SHALL 標明該倍率為本專案自訂。"""
    g = new_game(vanilla("a", 10), vanilla("b", 10), seed=1, rules=ALWAYS_CRIT)
    one_round(g)
    ev = attacks(g, 0)[0]
    crit = [p for p in ev["breakdown"] if p["kind"] == "crit"]
    assert len(crit) == 1
    assert crit[0]["value"] == 150, "倍率不是取自自訂規則檔"
    assert crit[0]["after"] == 30
    assert crit[0]["house_rule"] is True, "没有標明這是本專案自訂的數值"


def test_an_evaded_attack_says_why_it_was_zero():
    """被回避 SHALL 說明結果為 0 的原因，SHALL NOT 只給一串算到一半的數字。"""
    g = new_game(vanilla("a", 10), vanilla("b", 10), seed=1, rules=ALWAYS_EVADE)
    one_round(g)
    ev = attacks(g, 0)[0]
    assert ev["evaded"] is True
    last = ev["breakdown"][-1]
    assert last["kind"] == "evaded" and last["after"] == 0
    assert last["house_rule"] is True
    assert "shield" not in kinds(ev), "被回避的攻擊根本沒結算，不該出現盾那一項"


def test_the_shield_is_its_own_line():
    guard = [{"timing": "onUse", "do": [{"type": "shield", "value": 5, "of": "self"}]}]
    d1 = deck("guard", card("01-003L", 10, guard), card("01-004R", 10))
    g = new_game(vanilla("a", 10), d1, seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    shield = [p for p in ev["breakdown"] if p["kind"] == "shield"]
    assert len(shield) == 1 and shield[0]["value"] == 5
    assert shield[0]["after"] == ev["damage"] == 15


def test_a_shield_bigger_than_the_attack_shows_the_clamp():
    """盾比攻擊力還高時，推導 SHALL 說明結果被夾到 0，而不是停在一個負數。"""
    guard = [{"timing": "onUse", "do": [{"type": "shield", "value": 50, "of": "self"}]}]
    d1 = deck("guard", card("01-003L", 10, guard), card("01-004R", 10))
    g = new_game(vanilla("a", 10), d1, seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    assert kinds(ev)[-1] == "clamp0"
    assert ev["breakdown"][-1]["after"] == ev["damage"] == 0


def test_a_damage_cap_shows_what_it_pressed_the_damage_down_to():
    cap = [{"timing": "onUse", "do": [{"type": "damageCap", "value": 3, "of": "self"}]}]
    d1 = deck("cap", card("01-003L", 10, cap), card("01-004R", 10))
    g = new_game(vanilla("a", 10), d1, seed=1, rules=NO_CHANCE)
    one_round(g)
    ev = attacks(g, 0)[0]
    capped = [p for p in ev["breakdown"] if p["kind"] == "cap"]
    assert len(capped) == 1 and capped[0]["value"] == 3
    assert capped[0]["after"] == ev["damage"] == 3


def test_nothing_that_did_not_happen_takes_up_a_line():
    """沒有会心、沒有連號、沒有效果修正、沒有盾 → 這些項目 SHALL NOT 留下條目。"""
    g = new_game(vanilla("a", 10), vanilla("b", 10), seed=1, rules=NO_CHANCE)
    one_round(g)
    seen = set(kinds(attacks(g, 0)[0]))
    assert seen == {"card_atk"}, f"多出了沒發生的項目：{seen}"


# ---------- 3.4／3.5 推導與結果 ----------

def _play_out(g, rng):
    while g.phase != "over":
        for i in (0, 1):
            if g.picks[i] is None:
                lp = legal_picks(g, i)
                submit_pick(g, i, rng.choice(lp) if lp else None)


def _real_decks():
    from golden.engine.deck import load_deck
    from golden.paths import data_dir
    names = sorted(p.stem for p in (data_dir() / "decks").glob("*.json"))
    return [load_deck(n) for n in names]


def test_every_attack_in_a_real_match_derives_to_its_own_damage():
    """〈推導與結果一致〉：逐項套用後 SHALL 等於事件回報的傷害——每一次攻擊都查。

    這是整個功能的命脈。單項的形狀可以討論，對不上就是推導在說謊。用真實牌組與
    真實卡效果打完整場，因為會動到攻擊力的是真卡，不是這個檔案裡的白板。
    """
    decks = _real_decks()
    assert len(decks) >= 2, "預設牌組不足，這條測試就沒在測東西"
    checked = effects_seen = 0
    for seed in range(8):
        for i, d0 in enumerate(decks):
            d1 = decks[(i + 1) % len(decks)]
            g = new_game(d0, d1, seed=seed)
            _play_out(g, random.Random(seed * 31 + i))
            for ev in attacks(g):
                bd = ev["breakdown"]
                assert bd is not None, "attack 事件沒有推導"
                last = bd[-1]["after"] if bd else 0
                assert last == ev["damage"], \
                    f"推導對不上傷害：{last} != {ev['damage']}；{bd}"
                checked += 1
                effects_seen += sum(1 for p in bd if p["kind"] == "effect")
    assert checked > 500, f"只檢查了 {checked} 次攻擊，樣本太少"
    assert effects_seen > 0, "一次效果修正都沒遇到，這條測試沒碰到真正難的部分"


def test_recording_the_derivation_changes_no_outcome():
    """推導 SHALL NOT 改變任何結果：同一個種子打兩次，過程與勝負完全相同。

    推導是旁白。旁白一旦影響劇情（例如多消耗了一次亂數），同一個種子就不再重現
    同一場對局，而可重放是這個引擎的地基。
    """
    decks = _real_decks()
    def fingerprint(seed):
        g = new_game(decks[0], decks[1], seed=seed)
        _play_out(g, random.Random(seed))
        return [(e["round"], e["kind"], tuple(e["hps"]), tuple(e["hearts"]),
                 tuple(e["shields"]), tuple(e["atks"])) for e in g.log], g.winner, g.draw
    for seed in range(5):
        assert fingerprint(seed) == fingerprint(seed), f"seed {seed} 不可重現"
