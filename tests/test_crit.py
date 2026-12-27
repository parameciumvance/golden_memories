"""Task 10.15：会心（クリティカル）與回避。

**這一整組機制的數字是本專案自訂的**，不是原作數值——停服後查不到觸發率與倍率，全部
教學圖都查過（見 `data/house-rules.json` 的 `_why`、design 決策 13）。使用者 2026-12-19
拍板折衷：機制照做，數字集中在一個檔並明講是編的。

所以這裡的測試分兩類，刻意分開：
- **機制**：以明寫的 `HouseRules` 餵進 `new_game`，把觸發率釘成 0 或 100，不靠機率。
  這些測試不會因為有人調整 `data/house-rules.json` 而變紅——那正是調整它該有的代價：零。
- **資料**：`data/house-rules.json` 本身讀得進來、不合法就當場報。
"""

from __future__ import annotations

import pytest

from golden.engine.cards import Card
from golden.engine.characters import Character, character_db
from golden.engine.deck import DECK_PAGES, Deck, Page
from golden.engine.engine import legal_picks, new_game, submit_pick
from golden.engine.rules import (NO_CHANCE, HouseRules, HouseRulesError, house_rules,
                                 load_house_rules)

TEST_CHAR = Character(id="t", name_ja="テスト", base_hp=100)

#: 一定会心、倍率 ×1.5、不會被回避。
ALWAYS_CRIT = HouseRules(crit_base_rate_percent=100, crit_damage_percent=150,
                         evasion_base_rate_percent=0)
#: 一定会心但**傷害不變**（×1.0）。用來把「会心發生了」與「会心打得比較痛」拆開看：
#: 這組規則下，会心唯一看得見的後果就是它被記了一筆（供「戦う覚悟」用）。
CRIT_NO_DAMAGE = HouseRules(crit_base_rate_percent=100, crit_damage_percent=100,
                            evasion_base_rate_percent=0)
#: 一定被回避。
ALWAYS_EVADE = HouseRules(crit_base_rate_percent=0, crit_damage_percent=150,
                          evasion_base_rate_percent=100)


def card(number, atk=10, effects=(), color="red"):
    return Card(number=number, name_ja=number, color=color, atk=atk, rarity="r",
                exclusive=False, character=None, attribute=None, effect_ja="",
                effect_icon=None, effects=tuple(effects), golden=False)


def deck(name, left, right, char=TEST_CHAR, skills=()):
    return Deck(name, [Page(left, right)] * DECK_PAGES, char, tuple(skills))


def deck_first_page_only(name, effects, atk=10):
    """只有第 1 頁帶效果，其餘 11 頁是白板。用來看效果有沒有外溢到下一回合
    ——12 頁都一樣的牌組每回合都重打同一張，外溢與否看不出來。"""
    special = Page(card(f"{name}-L", atk, effects), card(f"{name}-R", atk))
    plain = Page(card(f"{name}-pL", atk), card(f"{name}-pR", atk))
    return Deck(name, [special] + [plain] * (DECK_PAGES - 1), TEST_CHAR)


def vanilla(name, atk=10):
    return deck(name, card(f"{name}-L", atk), card(f"{name}-R", atk))


def one_round(g):
    submit_pick(g, 0, legal_picks(g, 0)[0])
    submit_pick(g, 1, legal_picks(g, 1)[0])


def attacks(g, attacker=None):
    return [e for e in g.log if e["kind"] == "attack"
            and (attacker is None or e["attacker"] == attacker)]


# ---- 機制：会心 ----

def test_a_crit_multiplies_the_attack_before_the_shield():
    """会心 SHALL 放大攻擊力，盾再從放大後的值扣——不是放大「擋完剩下的傷害」。

    詮釋（design 決策 13）。兩種讀法在有盾時給出不同的數字，這條把選的那個釘住：
    攻 20、盾 5、倍率 ×1.5 → 乘在盾前得 30-5=25；乘在盾後得 (20-5)×1.5=22。
    選前者的理由是「会心是這一擊更重」，盾照樣只擋它該擋的量；乘在盾後等於盾也跟著放大，
    會變成盾愈高、会心愈不划算。
    """
    guard = [{"timing": "onUse", "do": [{"type": "shield", "value": 5, "of": "self"}]}]
    d_def = deck("def", card("d-L", 0, guard), card("d-R", 0))
    g = new_game(vanilla("atk", atk=10), d_def, seed=3, rules=ALWAYS_CRIT)
    one_round(g)
    hit = attacks(g, attacker=0)[0]
    assert hit["crit"] is True
    assert hit["atk"] == 30                      # 20 × 150%
    assert hit["shield"] == 5
    assert hit["damage"] == 25                   # 盾乘在前就只有 22


def test_a_crit_is_capped_by_the_damage_cap_like_any_other_attack():
    """会心 SHALL NOT 穿過「本回合受到的攻擊傷害上限」。上限夾的是最終傷害，不是攻擊力。"""
    cap = [{"timing": "onUse", "do": [{"type": "damageCap", "value": 12, "of": "self"}]}]
    d_def = deck("def", card("d-L", 0, cap), card("d-R", 0))
    g = new_game(vanilla("atk", atk=10), d_def, seed=3, rules=ALWAYS_CRIT)
    one_round(g)
    hit = attacks(g, attacker=0)[0]
    assert hit["atk"] == 30 and hit["damage"] == 12


def test_no_crit_at_all_when_the_rate_is_zero():
    g = new_game(vanilla("a"), vanilla("b"), seed=3, rules=NO_CHANCE)
    for _ in range(3):
        one_round(g)
    assert all(e["crit"] is False for e in attacks(g))
    assert all(e["atk"] == 20 for e in attacks(g))


@pytest.mark.parametrize("mod,want", [(0, 10), (30, 40), (50, 60), (200, 100), (-50, 0)])
def test_crit_rate_adds_percentage_points_and_clamps(mod, want):
    """「会心率+30%」SHALL 是加 30 個**百分點**（10% → 40%），不是乘 1.3。

    三張卡都是這個寫法（01-084R +30、01-108R +50、01-117L +20）。夾限在 0〜100。
    """
    assert house_rules().crit_base_rate_percent == 10   # 這條測的是加法，先確認底數
    assert house_rules().crit_rate(mod, zeroed=False) == want


@pytest.mark.parametrize("first", [0, 1])
def test_zeroing_the_opponents_crit_rate_beats_their_buff_whoever_acts_first(first):
    """「相手の会心率を0にする」SHALL 整回合壓過對手的任何会心率加成，且與順序無關。

    詮釋（design 決策 13）：讀作「當下把數值設成 0」的話，對手的「会心率+90%」排在它之後
    就蓋回去、排在之前就被清掉——同一組牌照先後攻給出兩種結果。本專案已經為這類順序問題
    出過一次 bug（見 engine._apply_pending_round），這條把兩種順序都釘成同一個結果。
    """
    buff = [{"timing": "onUse", "do": [{"type": "critRate", "value": 100, "of": "self"}]}]
    zero = [{"timing": "onUse", "do": [{"type": "zeroCritRate", "of": "opponent"}]}]
    # 基礎率 0：玩家 0 能不能会心，全看那張 +100 有沒有被壓掉——這才是兩者的正面對抗。
    base_zero = HouseRules(crit_base_rate_percent=0, crit_damage_percent=150,
                           evasion_base_rate_percent=0)
    d_buff = deck("buff", card("b-L", 10, buff), card("b-R", 10))

    control = new_game(d_buff, deck("plain", card("p-L", 10), card("p-R", 10)),
                       seed=3, rules=base_zero)
    control.first = first
    one_round(control)
    assert attacks(control, attacker=0)[0]["crit"] is True     # 沒人壓的話，+100 一定会心

    g = new_game(d_buff, deck("zero", card("z-L", 10, zero), card("z-R", 10)),
                 seed=3, rules=base_zero)
    g.first = first
    one_round(g)
    hit = attacks(g, attacker=0)[0]
    assert hit["crit"] is False and hit["atk"] == 20


@pytest.mark.parametrize("action,field,holder", [
    # 歸零会心率的是**守方**（它壓的是打過來那一方的会心）；歸零回避率的是**攻方**。
    ("zeroCritRate", "crit", 1),
    ("zeroEvasion", "evaded", 0),
])
def test_the_zeroing_only_lasts_the_round_it_was_played(action, field, holder):
    """「0にする」SHALL 只壓本回合——它是回合暫時狀態，不是整場的。

    帶那張卡的牌組只有第 1 頁有效果，第 2 回合起是白板，所以第 2 回合起就該恢復原狀。
    兩邊看的都是玩家 0 打出去的那一擊。
    """
    effects = [{"timing": "onUse", "do": [{"type": action, "of": "opponent"}]}]
    rules = ALWAYS_CRIT if field == "crit" else ALWAYS_EVADE
    special = deck_first_page_only("zero", effects)
    decks = [special, vanilla("b")] if holder == 0 else [vanilla("a"), special]
    g = new_game(decks[0], decks[1], seed=3, rules=rules)
    for _ in range(3):
        one_round(g)
    got = [e[field] for e in attacks(g, attacker=0)]
    assert got == [False, True, True], got


# ---- 機制：回避 ----

def test_an_evaded_attack_deals_nothing_and_counts_as_nothing():
    """回避 SHALL 讓整次攻擊落空：傷害 0，且**不計入攻擊傷害統計**。

    統計要一起歸零，否則「このラウンドに受けた攻撃ダメージが0のとき」這類 SET 條件
    會在躲掉攻擊之後反而不成立。
    """
    g = new_game(vanilla("a"), vanilla("b"), seed=3, rules=ALWAYS_EVADE)
    one_round(g)
    hit = attacks(g, attacker=0)[0]
    assert hit["evaded"] is True and hit["damage"] == 0 and hit["crit"] is False
    assert hit["atk"] == 20                       # 攻擊力照常顯示，只是沒打中
    assert g.players[1].hp == g.players[1].deck.base_hp
    assert g.players[1].dmg_taken_attack == 0 and g.players[0].dmg_dealt_attack == 0


def test_zeroing_the_opponents_evasion_lets_the_attack_land():
    """01-128R：「相手の回避率を0にする」SHALL 讓自己的攻擊不再被那一方躲掉。"""
    zero = [{"timing": "onUse", "do": [{"type": "zeroEvasion", "of": "opponent"}]}]
    d = deck("zero", card("z-L", 10, zero), card("z-R", 10))
    g = new_game(d, vanilla("b"), seed=3, rules=ALWAYS_EVADE)
    one_round(g)
    mine, theirs = attacks(g, attacker=0)[0], attacks(g, attacker=1)[0]
    assert mine["evaded"] is False and mine["damage"] == 20   # 我壓掉對手的回避，打得中
    assert theirs["evaded"] is True                           # 我自己的回避沒被動到


def test_an_evaded_attack_does_not_crit():
    """躲掉的攻擊 SHALL NOT 同時又算会心——先判回避，躲掉就不再問会心。"""
    g = new_game(vanilla("a"), vanilla("b"), seed=3,
                 rules=HouseRules(crit_base_rate_percent=100, crit_damage_percent=150,
                                  evasion_base_rate_percent=100))
    one_round(g)
    assert all(e["evaded"] and not e["crit"] for e in attacks(g))
    assert all(not p.crit_landed for p in g.players)


# ---- キャンチョメ「戦う覚悟」 ----

def kyanchome_deck(name, with_skill, atk=10, card_effects=()):
    ch = character_db()["kyanchome"]
    skills = (ch.find_skill("戦う覚悟"),) if with_skill else ()
    return deck(name, card(f"{name}-L", atk, card_effects), card(f"{name}-R", atk),
                char=ch, skills=skills)


def test_fighting_resolve_gives_plus_four_the_round_after_a_crit_not_the_round_of_it():
    """「会心が発生した次のラウンド中⚡+4」SHALL 在**下一回合**生效，不是会心那一回合。

    規則用 CRIT_NO_DAMAGE（会心倍率 ×1.0）：这样会心唯一看得見的後果就是這個 +4，
    不會被傷害放大混在一起。時點取 onReveal 而非 roundStart——後者跑的時候 current_atk
    還沒設定，加了會被 _apply_pick 覆寫（見 data/characters.json 的 notes）。
    """
    g = new_game(kyanchome_deck("k", with_skill=True), vanilla("b"),
                 seed=3, rules=CRIT_NO_DAMAGE)
    for _ in range(3):
        one_round(g)
    mine = [e["atk"] for e in attacks(g, attacker=0)]
    assert mine == [20, 24, 24]        # 第 1 回合還沒有「上一回合的会心」可用
    assert all(e["crit"] for e in attacks(g, attacker=0))


def test_fighting_resolve_stays_quiet_when_no_crit_happened():
    g = new_game(kyanchome_deck("k", with_skill=True), vanilla("b"), seed=3, rules=NO_CHANCE)
    for _ in range(3):
        one_round(g)
    assert [e["atk"] for e in attacks(g, attacker=0)] == [20, 20, 20]


def test_fighting_resolve_reads_its_own_crit_not_the_opponents():
    """「会心が発生した」SHALL 讀作『自己的攻擊会心了』。

    後半的 ⚡+4 是給自己的，所以前半也按自己算。這裡只讓玩家 0 会心（基礎率 0，
    靠卡片 critRate+100 墊上去），能力掛在玩家 1 身上——玩家 1 不該因為被会心打中而變強。
    """
    crit_self = [{"timing": "onUse", "do": [{"type": "critRate", "value": 100, "of": "self"}]}]
    base = HouseRules(crit_base_rate_percent=0, crit_damage_percent=100,
                      evasion_base_rate_percent=0)
    g = new_game(deck("a", card("a-L", 10, crit_self), card("a-R", 10)),
                 kyanchome_deck("k", with_skill=True), seed=3, rules=base)
    for _ in range(3):
        one_round(g)
    assert all(e["crit"] for e in attacks(g, attacker=0))        # 只有玩家 0 会心
    assert all(not e["crit"] for e in attacks(g, attacker=1))
    assert [e["atk"] for e in attacks(g, attacker=1)] == [20, 20, 20]


# ---- 決定性 ----

def test_turning_crit_on_does_not_disturb_the_rest_of_the_randomness():
    """会心／回避走另一條 RNG 流，所以開了它 SHALL NOT 改動先後攻與幸運判定。

    倍率設 ×1.0，会心便只是「發生過」而不改任何數字——同一個 seed 下，整份事件記錄
    除了 crit 旗標之外 SHALL 一字不差。共用 game.rng 的話，光是多擲一次骰就會把先後攻與
    幸運整串位移，既有的固定 seed 測試會無故改變（見 state.Game.combat_rng）。
    """
    luck = [{"timing": "onUse", "do": [{"type": "luck",
                                        "lucky": [{"type": "heart", "op": "add", "value": 1}],
                                        "unlucky": []}]}]

    def run(rules):
        g = new_game(deck("a", card("a-L", 1, luck), card("a-R", 1)), vanilla("b", atk=1),
                     seed=11, rules=rules)
        for _ in range(5):
            one_round(g)
        return g

    off, on = run(NO_CHANCE), run(CRIT_NO_DAMAGE)
    assert [e["kind"] for e in on.log] == [e["kind"] for e in off.log]
    assert [e for e in on.log if e["kind"] == "luck"] == [e for e in off.log if e["kind"] == "luck"]
    assert [e["first"] for e in on.log if e["kind"] == "round_start"] == \
           [e["first"] for e in off.log if e["kind"] == "round_start"]
    assert [e["hp"] for e in attacks(on)] == [e["hp"] for e in attacks(off)]
    assert all(e["crit"] for e in attacks(on))          # 確實有在擲，只是不影響別的


def test_same_seed_gives_the_same_crits():
    def run():
        g = new_game(vanilla("a", atk=1), vanilla("b", atk=1), seed=0,
                     rules=HouseRules(crit_base_rate_percent=50, crit_damage_percent=150,
                                      evasion_base_rate_percent=20))
        for _ in range(5):
            one_round(g)
        return [(e["attacker"], e["crit"], e["evaded"]) for e in attacks(g)]
    a, b = run(), run()
    assert a == b
    assert any(crit for _, crit, _ in a) and any(ev for _, _, ev in a)   # seed 0 兩種都出現過


# ---- 資料：data/house-rules.json ----

def test_the_shipped_house_rules_load_and_are_sane():
    r = load_house_rules()
    assert 0 <= r.crit_base_rate_percent <= 100
    assert r.crit_damage_percent >= 100
    assert 0 <= r.evasion_base_rate_percent <= 100


def test_the_house_rules_file_says_out_loud_that_the_numbers_are_invented():
    """這個檔的重點不只是數字，是那段警語。

    五張卡與一個能力的強度建立在編出來的數字上；沒有這段，將來讀卡片 notes 的人會以為
    那是還原的原作數值。所以警語本身也是規格的一部分（見 design 決策 13）。
    """
    import json
    from golden.paths import data_dir
    raw = json.loads((data_dir() / "house-rules.json").read_text(encoding="utf-8"))
    assert "本專案自訂" in raw["_note"]
    assert "不是原作數值" in raw["_note"]
    assert raw["_why"], "要寫明為什麼查不到原作數值"


def test_new_game_without_rules_reads_the_file():
    """不給 `rules` 時 SHALL 讀 data/house-rules.json，而不是悄悄用一組寫死的預設。"""
    import golden.engine.engine as engine_mod
    sentinel = HouseRules(crit_base_rate_percent=1, crit_damage_percent=101,
                          evasion_base_rate_percent=2)
    original, engine_mod.house_rules = engine_mod.house_rules, lambda: sentinel
    try:
        g = new_game(vanilla("a"), vanilla("b"), seed=1)
    finally:
        engine_mod.house_rules = original
    assert g.rules is sentinel


@pytest.mark.parametrize("bad,why", [
    ({"crit_damage_percent": 150, "evasion_base_rate_percent": 5}, "缺欄位"),
    ({"crit_base_rate_percent": 10, "crit_damage_percent": 150,
      "evasion_base_rate_percent": 101}, "回避率超過 100"),
    ({"crit_base_rate_percent": 10, "crit_damage_percent": 80,
      "evasion_base_rate_percent": 5}, "会心比普通攻擊弱"),
    ({"crit_base_rate_percent": True, "crit_damage_percent": 150,
      "evasion_base_rate_percent": 5}, "true 會被當成 1"),
    ({"crit_base_rate_percent": 10.5, "crit_damage_percent": 150,
      "evasion_base_rate_percent": 5}, "浮點數破壞可重放性"),
])
def test_bad_house_rules_are_rejected_on_load(tmp_path, bad, why):
    import json
    f = tmp_path / "house-rules.json"
    f.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(HouseRulesError):
        load_house_rules(f)


# ---- 資料：五張卡 ----

@pytest.mark.parametrize("number,action,value", [
    ("01-084R", "critRate", 30),
    ("01-108R", "critRate", 50),
    ("01-117L", "critRate", 20),
    ("01-178R", "zeroCritRate", None),
    ("01-128R", "zeroEvasion", None),
])
def test_the_five_crit_and_evasion_cards_are_implemented(number, action, value):
    from golden.engine.cards import card_db
    c = card_db()[number]
    assert c.implemented, c.unimplemented
    actions = [a for eff in c.effects for a in eff.get("do", [])]
    found = [a for a in actions if a["type"] == action]
    assert found, (number, action, actions)
    if value is not None:
        assert found[0]["value"] == value
