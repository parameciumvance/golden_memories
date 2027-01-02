"""教學對局：腳本與引擎不得脫節（`tutorial-match`）。

這一整份檔案只為一件事服務：教學講的每一句，都還對得上這一局真正發生的事。

教學的講解是照著一局已知的對局寫的——它說「你的攻擊只剩 1 點」，是因為布拉葛的
グラビレイ 真的會把 11 壓成 1。卡片資料、牌組組成、角色能力或效果實作任一改動，
那句話都可能變成胡說，而畫面不會有任何異狀：演出照跑，只是文字對不上數字。

所以腳本的每個 beat 都綁一個事件，而不是綁「第 N 則」。綁住了就測得出來——
對不上的那一刻，紅的是這裡，不是玩家的閱讀理解。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re

import pytest
from fastapi.testclient import TestClient

from golden.api.app import app
from golden.paths import frontend_dir

client = TestClient(app)
FRONTEND = frontend_dir()
ROOT = FRONTEND.parent
SCRIPT = json.loads((FRONTEND / "tutorial" / "script.json").read_text(encoding="utf-8"))
BEATS = SCRIPT["beats"]

#: 錨點用得到的欄位。其餘鍵（id/round/on/at/values/derive）不是錨點的一部分。
ANCHOR_KEYS = ("kind", "source", "actor", "target", "attacker")


def _dig(obj, path: str):
    """走一條點分隔的取值路徑；數字段落當索引。找不到就擲 KeyError。"""
    cur = obj
    for part in path.split("."):
        cur = cur[int(part)] if part.isdigit() else cur[part]
    return cur


def _matches(event: dict, beat: dict) -> bool:
    return all(event.get(k) == beat[k] for k in ANCHOR_KEYS if k in beat)


@pytest.fixture(scope="module")
def replay():
    """照腳本打完引導的那幾回合，留下每回合選牌前的快照與整串事件。"""
    r = client.post("/api/new", json={
        "deck": SCRIPT["deck"],
        "opponent_deck": SCRIPT["opponentDeck"],
        "seed": SCRIPT["seed"],
    })
    assert r.status_code == 200, r.text
    data = r.json()
    mid, snap = data["match_id"], data["snapshot"]
    snapshots, events = {}, []
    # 多跑一回合：handoff 那一則掛在引導結束後的第一次選牌上，它也要有快照可取值
    for _ in range(SCRIPT["guidedRounds"] + 1):
        snapshots[snap["round"]] = snap
        want = SCRIPT["guidedPicks"].get(str(snap["round"]))
        if want is None:                       # 引導已結束，不再替玩家決定
            break
        body = client.post(f"/api/pick/{mid}", json={"page": want}).json()
        events += body["events"]
        snap = body["snapshot"]
    return {"snapshots": snapshots, "events": events}


def test_the_scripted_decks_and_seed_are_real():
    """腳本指名的牌組要真的存在——否則教學會在開局那一刻 404。"""
    for name in (SCRIPT["deck"], SCRIPT["opponentDeck"]):
        assert client.get(f"/api/deck/{name}").status_code == 200, name
    assert isinstance(SCRIPT["seed"], int)
    assert set(SCRIPT["guidedPicks"]) == {str(n) for n in range(1, SCRIPT["guidedRounds"] + 1)}


def test_every_beat_id_is_unique():
    ids = [b["id"] for b in BEATS]
    assert len(set(ids)) == len(ids), "beat id 撞名了——文本會對到錯的那一則"


@pytest.mark.parametrize("beat", [b for b in BEATS if b["on"] == "event"],
                         ids=lambda b: b["id"])
def test_each_event_beat_matches_exactly_one_event(beat, replay):
    """每個 beat SHALL 恰好對上一個事件（`tutorial-match`〈講解的數值取自該局事件〉）。

    一個都對不上：講解永遠不會出現，玩家少聽一段而沒有人會發現。
    對上一個以上：同一段話會講兩次，而且第二次的數字是別的事件的。
    """
    hits = [e for e in replay["events"] if e["round"] == beat["round"] and _matches(e, beat)]
    anchor = {k: beat[k] for k in ANCHOR_KEYS if k in beat}
    assert len(hits) == 1, (
        f"beat {beat['id']} 在第 {beat['round']} 回合對上 {len(hits)} 個事件（錨點 {anchor}）")


@pytest.mark.parametrize("beat", [b for b in BEATS if b.get("values")],
                         ids=lambda b: b["id"])
def test_every_value_a_beat_asks_for_is_really_there(beat, replay):
    """beat 要取的每個欄位 SHALL 在它的錨點上取得到——取不到就是畫面上一個空洞。"""
    if beat["on"] == "event":
        src = next(e for e in replay["events"]
                   if e["round"] == beat["round"] and _matches(e, beat))
    else:
        src = replay["snapshots"][beat["round"]]
    for name, path in beat["values"].items():
        try:
            value = _dig(src, path)
        except (KeyError, IndexError, TypeError) as exc:
            pytest.fail(f"beat {beat['id']} 的 {{{name}}} 取不到（路徑 {path}）：{exc!r}")
        assert isinstance(value, int), f"beat {beat['id']} 的 {{{name}}} 不是數字：{value!r}"


def test_the_pick_beats_land_on_rounds_that_exist():
    """on=pick 的 beat 只能掛在引導中的回合，或引導結束後的第一次選牌（handoff）。"""
    allowed = set(range(1, SCRIPT["guidedRounds"] + 2))
    for beat in BEATS:
        if beat["on"] == "pick":
            assert beat["round"] in allowed, beat["id"]


def test_the_first_rounds_opening_total_breaks_down_as_the_script_says(replay):
    """R1 拆解的每一項（design 決策 4）。

    4＋6 是兩張卡（已含金色化），連号 +2，小計 12；布拉葛的魔物能力「異なる強さ」
    在開打前就把你每一頁減了 1，所以候選與 reveal 都是 11。玩家沒被告知這一刀，
    就只會看到 4＋6＋2 算不出 11。
    """
    snap = replay["snapshots"][1]
    want = SCRIPT["guidedPicks"]["1"]
    cand = next(c for c in snap["candidates"] if c["index"] == want)
    page = cand["page"]
    consec_bonus = client.get("/api/meta").json()["rule_numbers"]["consecutiveBonus"]

    subtotal = page["left"]["atk"] + page["right"]["atk"] + consec_bonus
    assert page["consecutive"] is True, "指定的第一組不再是連号了，拆解那句就不成立"
    assert subtotal == 12, f"能力介入前的小計變了：{subtotal}"
    assert page["atk"] == 11, f"候選回報的合計變了：{page['atk']}"
    assert subtotal - page["atk"] == 1, "對手能力扣的那一刀不是 1 了"

    reveal = next(e for e in replay["events"] if e["round"] == 1 and e["kind"] == "reveal")
    assert reveal["atks"][0] == page["atk"], "候選上寫的和開出來的不一樣"

    skills = client.get(f"/api/deck/{SCRIPT['opponentDeck']}").json()["skills"]
    assert "異なる強さ" in skills, "那一刀不再是「異なる強さ」扣的——拆解那句要重寫"


def test_the_guided_rounds_stay_free_of_crits_and_dodges(replay):
    """引導期間 SHALL NOT 擲出会心或回避（design 決策 2，種子就是為此挑的）。

    会心倍率與回避率是本專案自訂的數值。教學第二回合突然跳出一個沒講過的倍率，
    玩家只會以為自己漏看了什麼。規則頁有整章在講它，只是不讓它插隊。
    """
    noisy = [e for e in replay["events"]
             if e["kind"] == "attack" and (e.get("crit") or e.get("evaded"))]
    assert not noisy, f"引導期間擲出了会心或回避：{noisy}——換一個種子（見 design 決策 2）"


def test_the_handoff_leaves_the_player_where_the_script_says(replay):
    """引導結束時的盤面 SHALL 與 design 決策 2 的表格相符。

    教練的收尾會說「你落後，但手上有牌」。落後多少、手上有什麼，都是這裡的數字。
    """
    snap = replay["snapshots"][SCRIPT["guidedRounds"] + 1]
    assert (snap["you"]["hp"], snap["opponent"]["hp"]) == (166, 189)
    assert snap["you"]["heart"] == 5
    assert max(c["page"]["atk"] for c in snap["candidates"]) == 31, "候選裡那一組重的不見了"


# ---------- 教練文本 ----------

TEXT_DIR = FRONTEND / "i18n" / "tutorial"
LANGS = sorted(p.stem for p in TEXT_DIR.glob("*.json"))
TEXTS = {lang: json.loads((TEXT_DIR / f"{lang}.json").read_text(encoding="utf-8"))
         for lang in LANGS}

#: derive 供應的佔位符。對應 design 決策 4 的那串拆解。
DERIVE_PROVIDES = {"atkBreakdown": {"a", "b", "golden", "consec", "subtotal", "cut", "total"}}

#: 腳本層級、每一則都取得到的佔位符。
ALWAYS = {"guidedRounds"}

PLACEHOLDER = re.compile(r"\{(\w+)\}")
#: 介面文字不得寫死引擎數字；沿用 test_i18n 的門檻——5 以下的是「第三回合」這類序數。
BIG_NUMBER = re.compile(r"\d+")


def _rule_number_names() -> set[str]:
    return set(client.get("/api/meta").json()["rule_numbers"])


def test_the_three_languages_are_all_there():
    assert set(LANGS) == {"zh-TW", "ja", "en"}, LANGS


@pytest.mark.parametrize("lang", LANGS)
def test_every_beat_has_text_in_every_language(lang):
    """每一則講解 SHALL 於三種語言皆有對應文本（`tutorial-match`〈教練文本三語齊備〉）。"""
    beats = TEXTS[lang]["beats"]
    assert set(beats) == {b["id"] for b in BEATS}, (
        f"{lang} 的文本與腳本的 beat 對不起來："
        f"多 {set(beats) - {b['id'] for b in BEATS}}、少 {{b['id'] for b in BEATS}} - set(beats)")
    for key, text in beats.items():
        assert text.strip(), f"{lang} 的 {key} 是空的"


@pytest.mark.parametrize("lang", LANGS)
def test_the_languages_carry_the_same_chrome_keys(lang):
    """「下一步」「結束教學」這些也要三語一致，否則某個語言會看到一顆沒字的按鈕。"""
    assert set(TEXTS[lang]) == set(TEXTS["zh-TW"]), lang


@pytest.mark.parametrize("lang", LANGS)
def test_no_engine_number_is_typed_into_the_coach_text(lang):
    """數值 SHALL 取自該局事件，SHALL NOT 寫進文本（`tutorial-match`）。

    寫死的數字會在卡片資料改動的那天變成假話，而且三種語言各假一次。
    """
    bad = []
    for key, text in TEXTS[lang]["beats"].items():
        for hit in BIG_NUMBER.findall(PLACEHOLDER.sub("", text)):
            if int(hit) >= 5:
                bad.append((key, hit))
    assert not bad, f"{lang} 的講解裡寫死了數字：{bad}——改用佔位符，值從事件取"


@pytest.mark.parametrize("lang", LANGS)
def test_every_placeholder_a_beat_uses_can_actually_be_filled(lang):
    """文本用到的佔位符 SHALL 取得到值——取不到就是畫面上一個 {dmg} 原樣露出來。"""
    rule_numbers = _rule_number_names()
    missing = []
    for beat in BEATS:
        text = TEXTS[lang]["beats"][beat["id"]]
        have = (set(beat.get("values", {})) | ALWAYS | rule_numbers
                | DERIVE_PROVIDES.get(beat.get("derive"), set()))
        for name in PLACEHOLDER.findall(text):
            if name not in have:
                missing.append((beat["id"], name))
    assert not missing, f"{lang} 的講解用了填不出來的佔位符：{missing}"


def test_no_beat_asks_for_a_value_nobody_reads():
    """反過來也要查：取了值卻沒有任何語言用到，那個取值路徑就沒有人在守。"""
    unused = []
    for beat in BEATS:
        used = set()
        for lang in LANGS:
            used |= set(PLACEHOLDER.findall(TEXTS[lang]["beats"][beat["id"]]))
        for name in beat.get("values", {}):
            if name not in used:
                unused.append((beat["id"], name))
    assert not unused, f"取了值卻沒有任何語言用到：{unused}"


# ---------------------------------------------------------------- 畫面

_spec = importlib.util.spec_from_file_location("golden_shot", ROOT / "tools/shot.py")
shot = importlib.util.module_from_spec(_spec)
try:
    _spec.loader.exec_module(shot)
except Exception as exc:                                  # pragma: no cover - 環境問題
    shot, _why = None, f"（{exc}）"
else:
    _why = ""

browser = pytest.mark.skipif(
    shot is None or not shot.CHROME.exists(),
    reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}")

COACH_SHOWN = '!document.getElementById("coach").classList.contains("hidden")'

#: 推進一步：講解開著就按「下一步」，否則按下可選的那一組候選。
ADVANCE = """(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const coach = document.getElementById("coach");
  if (!coach.classList.contains("hidden")) document.getElementById("coach-next").click();
  else {
    const c = document.querySelector("#hand .cand.tut-pick")
          || document.querySelector("#hand .cand:not(.tut-locked)");
    if (c) c.click();
  }
  await wait(%d);
  return 1;
})()"""


async def _start_tutorial(c):
    await c.js("startTutorial(); 0")
    end = asyncio.get_event_loop().time() + 25
    while asyncio.get_event_loop().time() < end:
        if await c.js(COACH_SHOWN):
            return
        await asyncio.sleep(0.08)
    raise AssertionError("等不到教練的第一則講解")


async def _advance(c, steps=1, ms=420):
    for _ in range(steps):
        await c.js(ADVANCE % ms)


def _run(coro):
    try:
        return asyncio.run(coro())
    except shot.BrowserUnavailable as exc:                # pragma: no cover - 環境問題
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


#: 對戰畫面上那幾個固定高度的區域。講解浮層一個都不准動到。
REGIONS = """JSON.stringify(["opp-bar", "you-bar", "roundinfo", "hand", "log"].map((id) => {
  const r = document.getElementById(id).getBoundingClientRect();
  return [id, Math.round(r.top), Math.round(r.left), Math.round(r.width), Math.round(r.height)];
}))"""


@pytest.mark.slow
@browser
@pytest.mark.parametrize("lang", ["zh-TW", "ja", "en"])
def test_the_coach_does_not_push_the_battle_screen_around(lang):
    """講解浮層 SHALL NOT 改變任何固定高度區域（`tutorial-match`），每一種語言皆然。

    教練的話三種語言長度差很多。它要是佔了版面的格子，最長的那一種語言就會把
    資訊列或候選區擠掉——而那是 `battle-ui`〈畫面佈局穩定〉守了一整輪的東西。
    """
    async def run():
        async with shot.open_app(lang=lang, seed=7) as c:
            await _start_tutorial(c)
            with_coach = json.loads(await c.js(REGIONS))
            # 直接把浮層藏起來再量一次：同一個盤面、同一個回合，差別只有它在不在
            await c.js('document.getElementById("coach").classList.add("hidden"); 0')
            await asyncio.sleep(0.15)
            without = json.loads(await c.js(REGIONS))
            await c.js('document.getElementById("coach").classList.remove("hidden"); 0')
            return with_coach, without
    with_coach, without = _run(run)
    assert with_coach == without, f"{lang}：講解浮層動到了版面\n有：{with_coach}\n無：{without}"


@pytest.mark.slow
@browser
def test_only_the_designated_page_can_be_picked_while_guided():
    """引導期間僅被指定的那一組可選，其餘 SHALL 說明理由（`tutorial-match`）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _start_tutorial(c)
            await _advance(c, 4)          # 走完第一回合選牌前的那幾則，解到候選可按
            look = """JSON.stringify({
              picks: document.querySelectorAll("#hand .cand.tut-pick").length,
              locked: [...document.querySelectorAll("#hand .cand.tut-locked")]
                        .map((e) => (e.title || "").length),
              total: document.querySelectorAll("#hand .cand").length})"""
            return json.loads(await c.js(look))
    seen = _run(run)
    assert seen["picks"] == 1, f"被指定的那一組不是恰好一組：{seen}"
    assert seen["total"] - seen["picks"] == len(seen["locked"]), f"有候選既沒被指定也沒被鎖：{seen}"
    assert all(n > 0 for n in seen["locked"]), "被鎖的候選沒有說明理由——無故失效比沒有選項更難理解"


@pytest.mark.slow
@browser
def test_a_normal_match_never_locks_a_candidate():
    """一般對局的候選 SHALL 一組都不被介面擋下（`battle-ui`〈玩家操作選牌〉）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await c.js("document.getElementById('start-btn').click(); 0")
            end = asyncio.get_event_loop().time() + 25
            while asyncio.get_event_loop().time() < end:
                if await c.js("!!document.querySelector('#hand .cand')"):
                    break
                await asyncio.sleep(0.08)
            else:
                raise AssertionError("等不到第一回合的候選牌")
            return json.loads(await c.js("""JSON.stringify({
              locked: document.querySelectorAll("#hand .cand.tut-locked").length,
              coach: %s})""" % COACH_SHOWN))
    seen = _run(run)
    assert seen == {"locked": 0, "coach": False}, f"一般對局冒出了教學的東西：{seen}"


@pytest.mark.slow
@browser
def test_skipping_the_playback_does_not_skip_the_coaching():
    """跳過 SHALL 只跳演出，該回合剩下的講解 SHALL 仍逐則顯示（`tutorial-match`）。

    按跳過的意思是「動畫我看過了」，不是「別跟我說話」。
    """
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _start_tutorial(c)
            await _advance(c, 4)                      # 講完 briefing，按下指定的那一組
            # 兩步選牌：點候選＝預覽，Enter＝確定。確定之後才有演出可跳。
            await c.js('document.querySelector("#hand .cand.tut-pick").click(); 0')
            await asyncio.sleep(0.25)
            await c.js('document.getElementById("you-page").dispatchEvent('
                       'new KeyboardEvent("keydown", {key: "Enter", bubbles: true})); 0')
            await asyncio.sleep(0.25)
            await c.js('document.getElementById("skip-btn").click(); 0')   # 立刻跳過演出
            end = asyncio.get_event_loop().time() + 20
            while asyncio.get_event_loop().time() < end:
                if await c.js(COACH_SHOWN):
                    return await c.js('document.getElementById("coach-text").textContent')
                await asyncio.sleep(0.08)
            return ""
    text = _run(run)
    assert text.strip(), "按了跳過之後，該回合的講解就再也沒出現過"


@pytest.mark.slow
@browser
def test_leaving_the_tutorial_asks_first():
    """教學進行中點字標 SHALL 先確認（`tutorial-match`／`battle-ui`）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _start_tutorial(c)
            await c.js('document.getElementById("brand").click(); 0')
            await asyncio.sleep(0.2)
            asked = await c.js(
                '!document.getElementById("brand-confirm").classList.contains("hidden")')
            stayed = await c.js(
                '!document.getElementById("battle").classList.contains("hidden")')
            await c.js('document.getElementById("brand-yes").click(); 0')
            await asyncio.sleep(0.3)
            left = await c.js(
                '!document.getElementById("start").classList.contains("hidden")'
                ' && document.getElementById("coach").classList.contains("hidden")')
            return asked, stayed, left
    asked, stayed, left = _run(run)
    assert asked, "教學中點字標沒有先問"
    assert stayed, "還沒確認就離開了教學"
    assert left, "確認之後沒有回到開始畫面，或教練沒有跟著收掉"


@pytest.mark.slow
@browser
def test_switching_language_mid_tutorial_keeps_the_same_beat():
    """教學中切語言 SHALL 停在同一則、以新語言重新呈現，對局 SHALL 不變（`tutorial-match`）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _start_tutorial(c)
            await _advance(c, 3)                 # 走到帶數字的那一則（拆解），換語言最看得出來
            observe = ("JSON.stringify({round: state.board.round, hps: state.board.hps,"
                       " cands: [...document.querySelectorAll('#hand .cand')]"
                       ".map(e => e.dataset.slot)})")
            before = json.loads(await c.js(observe))
            text_zh = await c.js('document.getElementById("coach-text").textContent')
            await c.js('switchLang("ja"); 0')
            end = asyncio.get_event_loop().time() + 20
            while asyncio.get_event_loop().time() < end:
                text_ja = await c.js('document.getElementById("coach-text").textContent')
                if text_ja and text_ja != text_zh:
                    break
                await asyncio.sleep(0.1)
            shown = await c.js(COACH_SHOWN)
            return before, json.loads(await c.js(observe)), text_zh, text_ja, shown
    before, after, text_zh, text_ja, shown = _run(run)
    assert before == after, "切語言動到了對局"
    assert shown, "切語言之後講解不見了"
    assert text_ja and text_ja != text_zh, "切了語言但講解還是原來那一種語言"
    # 同一則：拆解那句在兩種語言下引的是同一組數字
    assert "11" in text_zh and "11" in text_ja, (text_zh, text_ja)


@pytest.mark.slow
@browser
def test_the_deck_you_chose_survives_the_tutorial():
    """教學 SHALL NOT 影響玩家在開始畫面選的牌組（`tutorial-match`）。"""
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await c.js('document.getElementById("your-deck").value = "tio";'
                       'document.getElementById("your-deck").onchange(); 0')
            await _start_tutorial(c)
            used = await c.js("JSON.stringify(state.snapshot.you.character.id)")
            await c.js('document.getElementById("brand").click();'
                       'document.getElementById("brand-yes").click(); 0')
            await asyncio.sleep(0.4)
            return json.loads(used), await c.js('document.getElementById("your-deck").value')
    used, after = _run(run)
    assert used == SCRIPT["deck"], f"教學沒有用腳本指定的牌組，而是 {used}"
    assert after == "tio", f"離開教學後玩家原本選的牌組變成了 {after}"


#: 在瀏覽器裡連跑數步，回報狀態。整段跑在頁面內，不必為每一步往返一次。
DRIVE = """(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const $$ = (id) => document.getElementById(id);
  const coachUp = () => !$$("coach").classList.contains("hidden");
  const over = () => !$$("result").classList.contains("hidden");
  let blockedLate = window.__blockedLate || 0;
  for (let i = 0; i < 40 && !over(); i++) {
    if (coachUp()) {
      // 引導結束之後就不該再有要按「下一步」才走得下去的講解
      if (state.board && state.board.round > %d) blockedLate++;
      $$("coach-next").click();
    } else if (state.playing) {
      await wait(140); continue;
    } else if (state.preview) {
      // 選牌是兩步（polish-battle-staging）：點一下只是預覽，還要確定才送得出去。
      // 驅動腳本走鍵盤那條路——按住要等 --hold-ms，鍵盤的 Enter 一次就到。
      $$("you-page").dispatchEvent(new KeyboardEvent("keydown",
        {key: "Enter", bubbles: true}));
    } else {
      const c = document.querySelector("#hand .cand.tut-pick")
            || document.querySelector("#hand .cand:not(.tut-locked)");
      if (c) c.click(); else await wait(140);
    }
    await wait(160);
  }
  window.__blockedLate = blockedLate;
  return JSON.stringify({ over: over(), blockedLate,
    round: state.board ? state.board.round : 0,
    replay: !$$("tut-again").classList.contains("hidden") && !!$$("tut-again").textContent,
    home: !$$("tut-home").classList.contains("hidden") && !!$$("tut-home").textContent,
    againHidden: $$("again-btn").classList.contains("hidden") });
})()"""


@pytest.mark.slow
@browser
def test_the_tutorial_plays_to_the_end_and_offers_a_replay():
    """打完 SHALL 顯示結果並提供重打教學與回到開始畫面（`tutorial-match`）。

    順便守住另一條：第四回合起 SHALL NOT 再有要按「下一步」才走得下去的講解——
    引導結束就是真的放手，不是換一種方式繼續牽著。
    """
    async def run():
        async with shot.open_app(lang="zh-TW", seed=7) as c:
            await _start_tutorial(c)
            seen = {}
            for _ in range(16):
                seen = json.loads(await c.js(DRIVE % SCRIPT["guidedRounds"]))
                if seen["over"]:
                    break
            return seen
    seen = _run(run)
    assert seen["over"], f"教學沒打到結束就停住了：{seen}"
    assert seen["blockedLate"] == 0, (
        f"第 {SCRIPT['guidedRounds']} 回合之後還有要按下一步的講解（{seen['blockedLate']} 則）")
    assert seen["replay"], "結果畫面沒有「再打一次教學」"
    assert seen["home"], "結果畫面沒有「回到開始畫面」"
    assert seen["againHidden"], "結果畫面還留著「再來一局」——那會照開始畫面的牌組重開，不是教學"


@pytest.mark.slow
@browser
def test_the_tutorial_button_does_not_break_the_start_screen():
    """開始畫面的按鈕 SHALL 分成主次兩列且形狀不隨語言變（`battle-ui`〈畫面佈局穩定〉）。

    按鈕的字長隨語言變，全部平鋪一列時日文就排不下了——折行與否碰運氣，
    開始畫面的高度也跟著碰運氣。改成刻意的兩列：第一列是「現在就開打」
    （單人、連線），第二列是打之前的準備與學習（牌組三顆、教學、規則）。
    三語都該是同一個形狀。窄視窗一併量：那裡折行可以，溢出不行。

    教學與規則相鄰也一併釘住：它們是同一組「我還不會，先學一下」的入口，
    曾經為了讓七顆擠進一列而把規則那顆拿掉過。
    """
    look = ("(() => { const rows = [...document.querySelectorAll('#start .startbtns')];"
            " const ids = r => [...r.querySelectorAll('button')].map(b => b.id);"
            " return JSON.stringify({"
            " rows: rows.map(r => ({"
            "   ids: ids(r),"
            "   lines: new Set([...r.querySelectorAll('button')]"
            "     .map(b => Math.round(b.getBoundingClientRect().top))).size,"
            "   overflow: Math.round(r.scrollWidth - r.clientWidth) })),"
            " label: document.getElementById('tutorial-btn').textContent,"
            " rulesLabel: document.getElementById('rules-btn').textContent }); })()")

    async def run():
        out = {}
        for lang in ("zh-TW", "ja", "en"):
            async with shot.open_app(1100, 620, lang=lang, seed=7) as c:
                out[(lang, "wide")] = json.loads(await c.js(look))
            async with shot.open_app(430, 932, lang=lang, seed=7) as c:
                out[(lang, "narrow")] = json.loads(await c.js(look))
        return out
    got = _run(run)
    for (lang, size), m in got.items():
        where = f"{lang}/{size}"
        assert len(m["rows"]) == 2, f"{where} 的開始畫面有 {len(m['rows'])} 列按鈕，不是兩列"
        first, second = m["rows"]
        assert first["ids"] == ["start-btn", "online-btn"], \
            f"{where} 的第一列不是「開打」那兩顆：{first['ids']}"
        assert second["ids"] == ["edit-btn", "new-deck-btn", "decks-btn",
                                 "tutorial-btn", "rules-btn"], \
            f"{where} 的第二列不對：{second['ids']}"
        assert second["ids"][-2:] == ["tutorial-btn", "rules-btn"], \
            f"{where} 的教學與規則不再相鄰：{second['ids']}"
        assert m["label"].strip(), f"{where} 的教學按鈕沒有字"
        assert m["rulesLabel"].strip(), f"{where} 的規則按鈕沒有字"
        for i, r in enumerate(m["rows"], 1):
            assert r["overflow"] <= 0, f"{where} 第 {i} 列溢出了 {r['overflow']}px"
            if size == "wide":
                assert r["lines"] == 1, f"{lang} 在寬視窗下把第 {i} 列折成了 {r['lines']} 行"
