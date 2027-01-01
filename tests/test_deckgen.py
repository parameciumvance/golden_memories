"""隨機組牌（`random-deck` 的〈隨機組出來的牌組的組成〉與〈隨機組牌可重播〉）。"""

from __future__ import annotations

import random
from collections import Counter

import pytest

from golden.engine.characters import SIDES, character_db
from golden.engine.deck import (DECK_PAGES, native_pairs, page_is_buildable, pair_owner,
                                required_index_for, validate_deck)
from golden.engine.deckgen import (MIN_EXCLUSIVE, MIN_GENERIC, _page_gain, _page_gate,
                                   _unaffordable, generate_deck)
from golden.engine.deck import draw_round_of, list_decks, load_deck

CHARACTERS = sorted(character_db())


# ---- 2.1 卡池的原生搭檔 ----

def test_the_pool_is_made_of_native_pairs():
    """`native_pairs` 回傳的是卡池的結構事實，不做任何篩選。"""
    pairs = native_pairs()
    assert len(pairs) == 78
    owners = Counter(pair_owner(p) for p in pairs)
    assert owners[None] == 33
    for ch in character_db().values():
        assert owners[ch.name_ja] == 9, ch.id


def test_five_native_pairs_can_never_be_a_page():
    """卡號相鄰不保證組得成頁：有 5 組左右不同色，永遠過不了 `page_color_mismatch`。

    生成器要先排掉它們，否則每組一次就被驗證退一次。
    """
    unusable = [p for p in native_pairs() if not page_is_buildable(p)]
    assert {p.left.number for p in unusable} == {
        "01-101L", "01-133L", "01-138L", "01-149L", "01-155L"}
    assert all(not p.color_ok for p in unusable)
    # 五組全是通用的，所以能用的通用組是 33 − 5
    assert all(pair_owner(p) is None for p in unusable)
    assert len([p for p in native_pairs()
                if page_is_buildable(p) and pair_owner(p) is None]) == 28


# ---- 2.2 / 2.3 組成政策 ----

@pytest.mark.parametrize("cid", CHARACTERS)
def test_every_generated_deck_is_legal(cid: str):
    """規則權威是 `validate_deck`——生成器守的政策再嚴，也得過得了它那一關。"""
    for seed in range(60):
        deck = generate_deck(seed, character=cid)
        assert validate_deck(deck) == [], (cid, seed)


@pytest.mark.parametrize("cid", CHARACTERS)
def test_every_page_is_a_native_pair_and_no_card_repeats(cid: str):
    for seed in range(40):
        deck = generate_deck(seed, character=cid)
        assert len(deck.pages) == DECK_PAGES
        assert all(p.consecutive for p in deck.pages), (cid, seed)
        cards = [c.number for p in deck.pages for c in p.cards]
        assert len(set(cards)) == 2 * DECK_PAGES, (cid, seed)


@pytest.mark.parametrize("cid", CHARACTERS)
def test_the_signature_pages_are_always_in(cid: str):
    """帶指定頁面標記的專用組必進，且各自在它指定的那一對頁。

    它們是該角色攻擊力的前二／前三，釘的又是後期的槽——讓它們浮動會組出
    「掛著那個頭像、卻沒有那張大招」的牌組。
    """
    ch = character_db()[cid]
    locks = {p.page_lock for p in native_pairs()
             if page_is_buildable(p) and pair_owner(p) == ch.name_ja
             and p.page_lock and required_index_for(p.page_lock) is not None}
    assert locks, cid                                   # 五位角色都至少有一個
    for seed in range(40):
        deck = generate_deck(seed, character=cid)
        for lock in locks:
            at = required_index_for(lock)
            page = deck.pages[at]
            assert page.page_lock == lock, (cid, seed, lock)
            assert pair_owner(page) == ch.name_ja, (cid, seed, lock)


@pytest.mark.parametrize("cid", CHARACTERS)
def test_exclusive_and_generic_both_keep_a_place(cid: str):
    """專用至少 6、通用至少 3。上限那條才是重點：卡池怎麼長，通用卡都還有位置。"""
    ch = character_db()[cid]
    seen = Counter()
    for seed in range(120):
        deck = generate_deck(seed, character=cid)
        mine = sum(1 for p in deck.pages if pair_owner(p) == ch.name_ja)
        assert mine >= MIN_EXCLUSIVE, (cid, seed, mine)
        assert DECK_PAGES - mine >= MIN_GENERIC, (cid, seed, mine)
        assert all(pair_owner(p) in (None, ch.name_ja) for p in deck.pages)
        seen[mine] += 1
    # 真的有浮動，不是每次都同一個數字
    assert len(seen) > 1, (cid, dict(seen))


@pytest.mark.parametrize("cid", CHARACTERS)
def test_both_sides_get_an_implemented_skill(cid: str):
    for seed in range(20):
        deck = generate_deck(seed, character=cid)
        assert {s.side for s in deck.skills} == set(SIDES)
        assert all(s.implemented for s in deck.skills)
        assert all(deck.character.find_skill(s.name_ja) is s for s in deck.skills)


def test_the_character_is_random_when_not_given():
    got = {generate_deck(seed).character.id for seed in range(200)}
    assert got == set(CHARACTERS)


# ---- 2.5 可重播 ----

def _shape(deck):
    return (deck.character.id,
            tuple(s.name_ja for s in deck.skills),
            tuple((p.left.number, p.right.number) for p in deck.pages))


def test_the_same_seed_builds_the_same_deck():
    for seed in (0, 1, 7, 99, 1234):
        assert _shape(generate_deck(seed)) == _shape(generate_deck(seed))


def test_different_seeds_mostly_build_different_decks():
    shapes = {_shape(generate_deck(seed)) for seed in range(50)}
    assert len(shapes) == 50


def test_generating_does_not_disturb_the_global_random_state():
    """可重播建立在「亂數只從傳進來的那一個來」——全域狀態會被同行程的任何人改掉。"""
    random.seed(12345)
    before = random.getstate()
    generate_deck(7)
    generate_deck(random.Random(8))
    assert random.getstate() == before


def test_a_random_instance_is_accepted_as_well_as_a_seed():
    assert _shape(generate_deck(random.Random(5))) == _shape(generate_deck(5))


# ---- 2.6 邊界：專用組不足 6 ----

def _thinned(cid: str, keep):
    """只留下 `keep` 這幾組專用搭檔的卡池；該角色其餘專用卡全部抽掉。"""
    from golden.engine.cards import card_db
    name = character_db()[cid].name_ja
    allowed = {c.number for p in keep for c in p.cards}
    return {n: c for n, c in card_db().items()
            if c.character != name or not c.exclusive or n in allowed}


def _mine_of(cid: str):
    name = character_db()[cid].name_ja
    return [p for p in native_pairs() if page_is_buildable(p) and pair_owner(p) == name]


def test_a_character_with_too_few_exclusive_pairs_still_gets_a_deck():
    """可用的專用組不足 6 時有多少用多少，SHALL NOT 因為湊不到下限而組不出來。"""
    keep = [p for p in _mine_of("tio") if p.page_lock is None][:2]
    thin = _thinned("tio", keep)
    for seed in range(20):
        deck = generate_deck(seed, character="tio", db=thin)
        assert validate_deck(deck) == [], seed
        assert sum(1 for p in deck.pages
                   if pair_owner(p) == character_db()["tio"].name_ja) == 2, seed


def test_two_exclusive_pairs_sharing_a_marker_still_count_as_one():
    """同一個標記只放得下一頁，所以「剩兩組但共用標記」實際上只剩一組可用。

    這正是五位角色都停在 8 而不是 9 的原因（9 組裡有兩組搶同一個標記），
    也是生成器不把「用滿」當規則的理由——那個 8 是巧合。
    """
    same = [p for p in _mine_of("tio") if p.page_lock == "R6"]
    assert len(same) == 2                               # ティオ 的兩組都釘在 R6
    thin = _thinned("tio", same)
    for seed in range(20):
        deck = generate_deck(seed, character="tio", db=thin)
        assert validate_deck(deck) == [], seed
        assert sum(1 for p in deck.pages
                   if pair_owner(p) == character_db()["tio"].name_ja) == 1, seed


# ---- 驗收：大量生成的統計性質 ----

def test_two_thousand_generated_decks_are_all_legal_and_varied():
    """規模驗收。單看幾副看不出「分布塌掉了」——例如專用組數其實固定在某一個值。"""
    spread, chars, shapes = Counter(), Counter(), set()
    for seed in range(2000):
        deck = generate_deck(seed)
        assert validate_deck(deck) == [], seed
        name = deck.character.name_ja
        spread[sum(1 for p in deck.pages if pair_owner(p) == name)] += 1
        chars[deck.character.id] += 1
        shapes.add(_shape(deck))

    # 今天的卡池上限被「九組擇一」壓在 8；9 要等卡池長大才到得了
    assert set(spread) == {6, 7, 8}, dict(spread)
    assert all(n > 300 for n in spread.values()), dict(spread)
    assert set(chars) == set(CHARACTERS), dict(chars)
    assert all(n > 250 for n in chars.values()), dict(chars)
    assert len(shapes) == 2000, f"2000 副裡只有 {len(shapes)} 種，撞號了"


def test_the_policy_never_squeezes_generic_pairs_out():
    """上限那條的用意：卡池怎麼長，通用卡都還有位置。"""
    for seed in range(500):
        deck = generate_deck(seed)
        generic = sum(1 for p in deck.pages if pair_owner(p) is None)
        assert generic >= MIN_GENERIC, (seed, generic)


# ---- 心之力：每一頁抽到的那個回合都付得起自己的門檻 ----

def test_the_five_stock_decks_can_afford_every_page_they_draw():
    """這條規則的來源。不是我發明的組牌原則，是原作五副牌組都成立的事實。

    `validate_deck` 不管這件事，組牌介面也只警告不阻止——但原作的牌組一格例外都沒有。
    這條先釘住來源；下一條才要求隨機組出來的牌跟上。
    """
    for name in list_decks():
        deck = load_deck(name)
        assert _unaffordable(deck.pages) == [], (name, _unaffordable(deck.pages))


def test_generated_decks_can_afford_every_page_they_draw():
    """組出來的牌不會出現組牌介面要警告的頁。

    這是本專案自己犯過的錯：最早的版本自由槽純亂洗、選通用組時也不看心之力，
    量過 500 副裡有 446 副帶警告（平均 1.81 個）。
    """
    for seed in range(1000):
        deck = generate_deck(seed)
        assert _unaffordable(deck.pages) == [], (seed, deck.character.id,
                                                 _unaffordable(deck.pages))


@pytest.mark.parametrize("character", CHARACTERS)
def test_every_character_can_afford_its_own_signature_card(character):
    """逐角色釘死。五位角色都有「釘住的回合付不起自己門檻」的招牌卡：

        ウォンレイ 01-037L R6 門檻 7    キャンチョメ 01-055L R6 門檻 7
        ブラゴ    01-019L R6 門檻 7    ティオ     01-073L R6 門檻 7
        ガッシュ   01-001L R7 門檻 10（缺 3，最吃緊的一位）

    而 ウォンレイ 與 キャンチョメ 的九組專用加起來帶 0 點加成——差額只能靠通用組補。
    整體通過不代表每位都通過：ガッシュ 單獨量過是最容易失手的。
    """
    for seed in range(400):
        deck = generate_deck(seed, character=character)
        assert _unaffordable(deck.pages) == [], (seed, _unaffordable(deck.pages))


def test_a_page_that_cannot_be_paid_for_is_reported():
    """`_unaffordable` 真的會抓——否則上面三條可能只是永遠回傳空的。"""
    deck = generate_deck(0)
    pages = list(deck.pages)
    at = max(range(DECK_PAGES), key=lambda i: _page_gate(pages[i]))
    assert _page_gate(pages[at]) > 1, "卡池裡應該有門檻高於第一回合的頁"
    # 第 1 回合手上只有 1 點，又沒有「更早的回合」可以給加成——門檻最高的那頁放這裡
    # 一定付不起。
    pages[0], pages[at] = pages[at], pages[0]
    assert 0 in _unaffordable(pages)


def test_heart_gain_is_placed_before_the_page_that_needs_it():
    """加成排在更早的回合才算數，所以組出來的牌會把帶加成的頁往前放。

    不要求「一定有加成頁」：門檻湊得巧時不需要也過得去。只要求有的時候排在前面。
    """
    seen = False
    for seed in range(300):
        deck = generate_deck(seed)
        rounds = [draw_round_of(i) for i in range(DECK_PAGES)]
        need = [i for i, p in enumerate(deck.pages) if _page_gate(p) > rounds[i]]
        if not need:
            continue
        seen = True
        earliest = min(need)
        boost = sum(_page_gain(p) for i, p in enumerate(deck.pages)
                    if rounds[i] < rounds[earliest])
        assert boost >= _page_gate(deck.pages[earliest]) - rounds[earliest], seed
    assert seen, "300 副裡一副都沒有需要加成的頁，這條測試沒測到東西"
