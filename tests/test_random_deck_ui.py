"""牌組來源的兩條隨機路（random-deck-options 的第 4～6 組）。

為什麼要用瀏覽器：這幾條要驗的是「選單裡有什麼」「送出去的請求長什麼樣」「切換來源時
那一列會不會跳」——全部是 DOM 與 CSS 疊出來的結果，讀原始碼看不出來。送出的請求尤其
要實跑：`deckBody` 是四個入口共用的那一個判斷，寫錯了會以 200 的形式安靜地用錯牌組。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("golden_shot", ROOT / "tools/shot.py")
shot = importlib.util.module_from_spec(_spec)
try:
    _spec.loader.exec_module(shot)
except Exception as exc:                                  # pragma: no cover - 環境問題
    shot, _why = None, f"（{exc}）"
else:
    _why = ""

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                       reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}"),
]

PICK, BUILD = "random:pick", "random:build"


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- 4. 兩個來源

def test_both_selects_offer_the_two_random_sources():
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            got = json.loads(await c.js("""(() => {
              const vals = id => [...document.getElementById(id).options].map(o => o.value);
              const txt = id => [...document.getElementById(id).options].map(o => o.textContent);
              return JSON.stringify({you: vals("your-deck"), ai: vals("ai-deck"),
                                     youText: txt("your-deck").slice(0, 2)});
            })()"""))
            for side in ("you", "ai"):
                assert got[side][:2] == [PICK, BUILD], side
                assert len(got[side]) > 2, f"{side} 只剩隨機來源，預設牌組不見了"
            assert all(t.strip() for t in got["youText"]), got["youText"]
    run(go())


def test_the_opponent_starts_on_build_and_you_start_on_a_real_deck():
    """每局換一個對手是這個選項存在的理由，所以 NPC 那側預設停在它。

    你這側不是：初次進來就被丟進一場不知道自己用什麼的對局，比換對手難接受得多。
    """
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            got = json.loads(await c.js("""(() => JSON.stringify({
              you: document.getElementById("your-deck").value,
              ai: document.getElementById("ai-deck").value}))()"""))
            assert got["ai"] == BUILD
            assert got["you"] not in (PICK, BUILD), got["you"]
    run(go())


def test_the_request_body_says_which_random_source_it_is():
    """四個入口共用 `deckBody`，所以這一個判斷對了，四個入口就都對了。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            got = json.loads(await c.js("""(() => JSON.stringify({
              build: deckBody("random:build"),
              pick: deckBody("random:pick"),
              preset: deckBody("gash"),
              oppBuild: opponentBody("random:build"),
              oppPreset: opponentBody("tio"),
            }))()"""))
            assert got["build"] == {"random_deck": {"kind": "build"}}
            assert got["pick"]["random_deck"]["kind"] == "pick"
            assert "gash" in got["pick"]["random_deck"]["decks"]
            assert got["preset"] == {"deck": "gash"}
            # 對手那側的欄位名不一樣，但「是哪一種」的判斷只有一處
            assert got["oppBuild"] == {"opponent_random": {"kind": "build"}}
            assert got["oppPreset"] == {"opponent_deck": "tio"}
    run(go())


def test_an_illegal_custom_deck_is_left_out_of_the_draw():
    """抽到一副開不了局的牌組，等於這個選項壞了。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            await c.js("""(() => {
              localStorage.setItem("golden.decks.v1", JSON.stringify({
                bad: {id: "bad", name: "壞的", character: "gash", skills: [], pages: []},
              }));
              return 1; })()""")
            await c.js("location.reload(); 0")
            await asyncio.sleep(1.2)
            # 先讓合法性快取問到答案，再看候選
            await c.js('deckStatusOf("custom:bad"); 0')
            await asyncio.sleep(0.8)
            pool = json.loads(await c.js('JSON.stringify(randomPickPool())'))
            assert pool["kind"] == "pick"
            assert pool["decks"], "預設牌組應該都在候選裡"
            assert pool["specs"] == [], "不合法的自訂牌組不該進候選"
    run(go())


# ---------------------------------------------------------------- 5. 未定狀態

def test_a_random_source_shows_an_undecided_face_not_a_character():
    """顯示一個之後會被換掉的值，比不顯示更難讀。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            got = json.loads(await c.js("""(() => {
              const sel = document.getElementById("your-deck");
              const look = () => {
                const box = document.getElementById("your-faces");
                return {undecided: box.querySelectorAll(".undecided").length,
                        faces: box.querySelectorAll(".avatar").length,
                        text: box.textContent.trim(),
                        note: document.getElementById("deck-note").textContent,
                        edit: document.getElementById("edit-btn").disabled};
              };
              const out = {};
              for (const v of ["random:build", "random:pick", "gash"]) {
                sel.value = v; sel.dispatchEvent(new Event("change"));
                out[v] = look();
              }
              return JSON.stringify(out);
            })()"""))
            for v in (BUILD, PICK):
                assert got[v]["undecided"] == 2, (v, got[v])
                assert got[v]["text"] == "??", (v, got[v])
                assert got[v]["note"].strip(), f"{v} 沒說這個選項會做什麼"
                assert got[v]["edit"] is True, f"{v} 沒有哪一副可以當編輯的底"
            assert got["gash"]["undecided"] == 0
            assert got["gash"]["faces"] == 2
            assert got["gash"]["edit"] is False
    run(go())


@pytest.mark.parametrize("lang", ["zh-TW", "ja", "en"])
def test_switching_to_a_random_source_does_not_move_anything(lang: str):
    """未定狀態 SHALL NOT 改變那一列的高度或位置（random-deck〈未定狀態不撐版面〉）。"""
    async def go():
        async with shot.open_app(1100, 900, lang=lang) as c:
            got = json.loads(await c.js("""(() => {
              const row = document.querySelector(".deckpick");
              const at = () => { const r = row.getBoundingClientRect();
                return [Math.round(r.width), Math.round(r.height),
                        Math.round(r.top), Math.round(r.left)]; };
              const sel = document.getElementById("your-deck");
              const first = sel.value, out = {};
              for (const v of [first, "random:build", "random:pick", first]) {
                sel.value = v; sel.dispatchEvent(new Event("change"));
                out[v] = (out[v] || []).concat([at()]);
              }
              return JSON.stringify(out);
            })()"""))
            boxes = [b for v in got for b in got[v]]
            assert len({tuple(b) for b in boxes}) == 1, (lang, got)
    run(go())


def test_after_the_match_starts_you_can_see_who_you_got():
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW", seed=5) as c:
            await c.js("""(() => {
              for (const [id, v] of [["your-deck", "random:build"], ["ai-deck", "random:build"]]) {
                const s = document.getElementById(id); s.value = v;
                s.dispatchEvent(new Event("change"));
              }
              document.getElementById("start-btn").click(); return 1; })()""")
            await asyncio.sleep(1.8)
            got = json.loads(await c.js("""(() => JSON.stringify({
              inBattle: !document.getElementById("battle").classList.contains("hidden"),
              faces: [...document.querySelectorAll("#battle .side .avatar")].map(a => a.title),
              undecided: document.querySelectorAll("#battle .undecided").length,
              hp: [...document.querySelectorAll("#battle .hp .now")].map(e => e.textContent),
            }))()"""))
            assert got["inBattle"], "隨機來源開不了局"
            assert len(got["faces"]) == 4 and all(got["faces"]), got["faces"]
            assert got["undecided"] == 0, "開局後還在畫「？」"
    run(go())


# ---------------------------------------------------------------- 6. 打完存得下來

async def _play_to_the_end(c):
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    import test_battle_staging as T
    for _ in range(12):
        if await c.js('!document.getElementById("result").classList.contains("hidden")'):
            return True
        await T._play_round(c)
    return await c.js('!document.getElementById("result").classList.contains("hidden")')


def test_the_deck_you_played_with_can_be_kept():
    """沒有這條路，隨機組一副就是一個會把自己的產出丟掉的功能。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW", seed=3) as c:
            await c.js("""(() => {
              for (const [id, v] of [["your-deck", "random:build"], ["ai-deck", "random:build"]]) {
                const s = document.getElementById(id); s.value = v;
                s.dispatchEvent(new Event("change"));
              }
              document.getElementById("start-btn").click(); return 1; })()""")
            await asyncio.sleep(1.8)
            assert await _play_to_the_end(c), "這一局沒打完"
            before = json.loads(await c.js("""(() => {
              const b = document.getElementById("save-deck-btn");
              return JSON.stringify({visible: !b.classList.contains("hidden"),
                disabled: b.disabled, label: b.textContent.trim(),
                stored: Object.keys(JSON.parse(
                  localStorage.getItem("golden.decks.v1") || "{}")).length});
            })()"""))
            assert before["visible"] and not before["disabled"], before
            assert before["stored"] == 0

            after = json.loads(await c.js("""(() => {
              const b = document.getElementById("save-deck-btn");
              b.click(); b.click();                       // 連按兩次只該存下一副
              const all = JSON.parse(localStorage.getItem("golden.decks.v1") || "{}");
              const ids = Object.keys(all);
              const one = ids.length === 1 ? all[ids[0]] : null;
              return JSON.stringify({n: ids.length, deck: one,
                label: b.textContent.trim(), disabled: b.disabled,
                inSelect: [...document.getElementById("your-deck").options]
                  .filter(o => o.value === "custom:" + ids[0]).length});
            })()"""))
            assert after["n"] == 1, after
            assert after["deck"]["pages"] and len(after["deck"]["pages"]) == 12
            assert len(after["deck"]["skills"]) == 2
            assert after["deck"]["name"].strip()
            assert after["disabled"] is True, "存過了還能再按一次"
            assert after["label"] != before["label"], "按鈕沒說已經存起來了"
            assert after["inSelect"] == 1, "存下來的沒出現在牌組選擇裡"
    run(go())


def test_keeping_the_deck_is_offered_whatever_the_source_was():
    """以預設牌組打完也可能想存一份來改；「只有隨機來的存得下來」是一條要額外解釋的規則。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW", seed=3) as c:
            await c.js("""(() => {
              document.getElementById("your-deck").value = "gash";
              document.getElementById("ai-deck").value = "tio";
              document.getElementById("start-btn").click(); return 1; })()""")
            await asyncio.sleep(1.8)
            assert await _play_to_the_end(c), "這一局沒打完"
            got = json.loads(await c.js("""(() => {
              const b = document.getElementById("save-deck-btn");
              b.click();
              const all = JSON.parse(localStorage.getItem("golden.decks.v1") || "{}");
              const one = Object.values(all)[0] || null;
              return JSON.stringify({visible: !b.classList.contains("hidden"),
                character: one && one.character, pages: one && one.pages.length});
            })()"""))
            assert got["visible"], "預設牌組打完也該給存"
            assert got["character"] == "gash", got
            assert got["pages"] == 12
    run(go())
