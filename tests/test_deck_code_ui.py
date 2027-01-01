"""牌組碼的三個入口（`deck-code`〈介面上拿得到也貼得進去〉）。

為什麼要用瀏覽器：這幾條要驗的是「按鈕在不在、停不停用」「貼錯時既有牌組有沒有被動
到」「碼走的是不是伺服器那條路」——全部是 DOM、localStorage 與 fetch 疊出來的結果，
讀原始碼看不出來。尤其是「貼錯不弄壞既有牌組」：寫錯了會安靜地清空玩家的牌組。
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

_staging = importlib.util.spec_from_file_location(
    "golden_staging", ROOT / "tests/test_battle_staging.py")

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                       reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}"),
]


def run(coro):
    return asyncio.run(coro)


async def _seed_custom_deck(c, deck_id="d1", name="我的牌組"):
    """放一副貨真價實的自訂牌組進 localStorage，當作「既有牌組」的對照組。"""
    return json.loads(await c.js(f"""(async () => {{
      const got = await fetch("/api/deck/brago").then(r => r.json());
      const spec = {{ id: {deck_id!r}, name: {name!r}, character: got.character,
                      skills: got.skills, pages: got.pages }};
      const all = JSON.parse(localStorage.getItem("golden.decks.v1") || "{{}}");
      all[spec.id] = spec;
      localStorage.setItem("golden.decks.v1", JSON.stringify(all));
      return JSON.stringify(spec);
    }})()"""))


async def _code_of(c, character="brago"):
    return await c.js(f"""(async () => {{
      const got = await fetch("/api/deck/{character}").then(r => r.json());
      const r = await fetch("/api/deck-code", {{
        method: "POST", headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{name: got.name, character: got.character,
                               skills: got.skills, pages: got.pages}})}});
      return (await r.json()).code;
    }})()""")


async def _open_seeded_deck(c, deck_id="d1"):
    """重整後等那副自訂牌組真的出現在選單裡，再按「編輯」。

    不等的話 `select.value = "custom:d1"` 會靜靜地落空（選項還沒生成），`edit-btn`
    於是走成「以預設牌組為底複製一份」——測試照樣跑完，只是在驗一副不是你放的牌。
    """
    for _ in range(60):
        ok = await c.js(f"""(() => {{
          const s = document.getElementById("your-deck");
          return [...s.options].some(o => o.value === "custom:{deck_id}");
        }})()""")
        if ok:
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError(f"custom:{deck_id} 沒有出現在牌組選單裡")
    await c.js(f"""(() => {{
      const s = document.getElementById("your-deck");
      s.value = "custom:{deck_id}"; s.dispatchEvent(new Event("change"));
      document.getElementById("edit-btn").click();
    }})()""")
    await asyncio.sleep(0.8)


# ---------------------------------------------------------------- 編輯器

def test_the_copy_button_is_dead_while_the_deck_is_unfinished():
    """編不出碼時不留按了沒反應的死入口（`deck-code`〈編不出碼時不留死入口〉）。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            await c.js("""document.getElementById("new-deck-btn").click()""")
            await asyncio.sleep(0.4)
            got = json.loads(await c.js("""(() => JSON.stringify({
              shown: !document.getElementById("builder").classList.contains("hidden"),
              copyDisabled: document.getElementById("bd-code").disabled,
              saveDisabled: document.getElementById("bd-save").disabled,
            }))()"""))
            assert got["shown"], "沒進到編輯器"
            assert got["copyDisabled"], "空白牌組卻可以複製碼"
            assert got["saveDisabled"], "空白牌組卻可以存檔（這條是對照組）"
    run(go())


def test_a_complete_deck_can_be_copied_as_a_code():
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            await _seed_custom_deck(c)
            await c.js("""(() => { location.reload(); })()""")
            await asyncio.sleep(1.0)
            await _open_seeded_deck(c)
            got = json.loads(await c.js("""(() => JSON.stringify({
              copyDisabled: document.getElementById("bd-code").disabled,
            }))()"""))
            assert not got["copyDisabled"], "合法的牌組卻不能複製碼"

            await c.js("""document.getElementById("bd-code").click()""")
            await asyncio.sleep(1.2)
            got = json.loads(await c.js("""(() => {
              const box = document.getElementById("bd-code-in");
              return JSON.stringify({
                shown: !document.getElementById("bd-codebar").classList.contains("hidden"),
                code: box.value,
                msg: document.getElementById("bd-code-msg").textContent,
              });
            })()"""))
            assert got["shown"], "碼出來了卻沒顯示"
            assert len(got["code"].replace("-", "")) == 38, got["code"]
            assert got["msg"].strip(), "沒有任何回饋"
    run(go())


def test_pasting_a_code_replaces_the_deck_being_edited():
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            await _seed_custom_deck(c)
            code = await _code_of(c, "tio")
            await c.js("""(() => { location.reload(); })()""")
            await asyncio.sleep(1.0)
            await _open_seeded_deck(c)
            before = json.loads(await c.js(
                """(() => JSON.stringify({ch: draft.character, first: draft.pages[0][0]}))()"""))
            assert before["ch"] == "brago", before

            await c.js("""document.getElementById("bd-paste").click()""")
            await c.js(f"""(() => {{
              const i = document.getElementById("bd-code-in");
              i.value = {code!r};
              document.getElementById("bd-code-apply").click();
            }})()""")
            await asyncio.sleep(1.5)
            after = json.loads(await c.js("""(() => JSON.stringify({
              ch: draft.character,
              first: draft.pages[0][0],
              pages: draft.pages.length,
              skills: draft.skills.length,
              name: draft.name,
              msg: document.getElementById("bd-code-msg").textContent,
            }))()"""))
            assert after["ch"] == "tio", after
            assert after["pages"] == 12 and after["skills"] == 2, after
            assert after["first"] != before["first"], after
            # 碼裡沒有名字，所以編輯中那副的名字留著——清空等於替玩家做了他沒要求的事
            assert after["name"] == "我的牌組", after
            assert after["msg"].strip(), "換好了卻沒說"
    run(go())


def test_a_bad_code_changes_nothing():
    """貼錯不得弄壞既有的牌組（`deck-code`〈貼錯不會弄壞既有的牌組〉）。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            await _seed_custom_deck(c)
            await c.js("""(() => { location.reload(); })()""")
            await asyncio.sleep(1.0)
            await _open_seeded_deck(c)
            before = await c.js("""(() => JSON.stringify(draft))()""")
            stored_before = await c.js("""localStorage.getItem("golden.decks.v1")""")

            await c.js("""document.getElementById("bd-paste").click()""")
            await c.js("""(() => {
              document.getElementById("bd-code-in").value = "ZZZZ-ZZZZ-ZZZZ";
              document.getElementById("bd-code-apply").click();
            })()""")
            await asyncio.sleep(1.5)
            got = json.loads(await c.js("""(() => JSON.stringify({
              draft: JSON.stringify(draft),
              stored: localStorage.getItem("golden.decks.v1"),
              msg: document.getElementById("bd-code-msg").textContent,
              bad: document.getElementById("bd-code-msg").className.includes("bad"),
            }))()"""))
            assert got["draft"] == before, "編輯中的牌組被動到了"
            assert got["stored"] == stored_before, "存起來的牌組被動到了"
            assert got["msg"].strip(), "失敗卻沒說理由"
            assert got["bad"], "失敗的訊息沒有標成錯誤"
            assert "ZZZZ" not in got["msg"], "理由把原碼原樣吐回來了"
    run(go())


# ---------------------------------------------------------------- 匯出／匯入

def test_the_overlay_offers_both_a_code_and_the_bulk_json():
    """整批與單副在同一個地方（`deck-management`〈整批與單副在同一個地方〉）。"""
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            await c.js("""(() => {
              document.getElementById("decks-btn").click();
            })()""")
            await asyncio.sleep(0.5)
            opened = await c.js("""(() => {
              const b = [...document.querySelectorAll("button")]
                .find(x => x.id === "io-open" || /匯出|匯入/.test(x.textContent));
              if (b) { b.click(); return "clicked"; }
              openDeckIo(); return "called";
            })()""")
            assert opened
            await asyncio.sleep(0.5)
            got = json.loads(await c.js("""(() => JSON.stringify({
              shown: !document.getElementById("deckio").classList.contains("hidden"),
              hasCode: !!document.getElementById("io-code"),
              hasBulk: !!document.getElementById("io-text"),
              bulkFilled: document.getElementById("io-text").value.length > 0,
              codeLead: document.querySelectorAll("#deckio .sub").length,
            }))()"""))
            assert got["shown"] and got["hasCode"] and got["hasBulk"], got
            assert got["codeLead"] >= 2, "兩條路沒有各自的說明"
    run(go())


def test_a_code_pasted_into_the_overlay_becomes_a_new_deck():
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            code = await _code_of(c, "wonrei")
            before = json.loads(await c.js(
                """(() => JSON.stringify(Object.keys(customDecks())))()"""))
            await c.js("""openDeckIo()""")
            await asyncio.sleep(0.3)
            await c.js(f"""(() => {{
              document.getElementById("io-code").value = {code!r};
              document.getElementById("io-code-add").click();
            }})()""")
            await asyncio.sleep(1.5)
            got = json.loads(await c.js("""(() => {
              const all = customDecks();
              const ids = Object.keys(all);
              return JSON.stringify({
                ids,
                chars: ids.map(i => all[i].character),
                names: ids.map(i => all[i].name),
                msg: document.getElementById("io-code-msg").textContent,
                cleared: document.getElementById("io-code").value === "",
              });
            })()"""))
            assert len(got["ids"]) == len(before) + 1, got
            assert "wonrei" in got["chars"], got
            assert got["msg"].strip() and got["cleared"], got
            # 碼裡沒有名字，由呈現層命名——不能是空白
            assert all(n.strip() for n in got["names"]), got["names"]
    run(go())


def test_a_bad_code_in_the_overlay_adds_nothing():
    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW") as c:
            await _seed_custom_deck(c)
            await c.js("""(() => { location.reload(); })()""")
            await asyncio.sleep(1.2)
            await c.js("""openDeckIo()""")
            await asyncio.sleep(0.3)
            before = await c.js("""localStorage.getItem("golden.decks.v1")""")
            await c.js("""(() => {
              document.getElementById("io-code").value = "0000-0000-0000-0000";
              document.getElementById("io-code-add").click();
            })()""")
            await asyncio.sleep(1.5)
            got = json.loads(await c.js("""(() => JSON.stringify({
              stored: localStorage.getItem("golden.decks.v1"),
              msg: document.getElementById("io-code-msg").textContent,
              bad: document.getElementById("io-code-msg").className.includes("bad"),
            }))()"""))
            assert got["stored"] == before, "沒加成卻動到了既有牌組"
            assert got["msg"].strip() and got["bad"], got
    run(go())


# ---------------------------------------------------------------- 三語

@pytest.mark.parametrize("lang", ["zh-TW", "ja", "en"])
def test_every_entry_has_words_in_every_language(lang):
    """三個入口的按鈕在三種語言下都得有字——缺鍵時會印出 ⟦key⟧ 而不是空白。"""
    async def go():
        async with shot.open_app(1100, 900, lang=lang) as c:
            await c.js("""(() => { openDeckIo(); })()""")
            await asyncio.sleep(0.4)
            got = json.loads(await c.js("""(() => {
              const t = id => (document.getElementById(id) || {}).textContent || "";
              const ph = id => (document.getElementById(id) || {}).placeholder || "";
              return JSON.stringify({
                ioAdd: t("io-code-add"), ioPh: ph("io-code"),
                bdCopy: t("bd-code"), bdPaste: t("bd-paste"),
                bdApply: t("bd-code-apply"), bdPh: ph("bd-code-in"),
                result: t("deck-code-btn"),
              });
            })()"""))
            for key, value in got.items():
                assert value.strip(), f"{lang}: {key} 沒有字"
                assert "⟦" not in value, f"{lang}: {key} 查不到文案 → {value}"
    run(go())


# ---------------------------------------------------------------- 端到端

def test_a_random_deck_travels_from_one_match_to_the_next():
    """這個功能的起點，一路走完：隨機組一副 → 打完 → 複製碼 → 在編輯器貼上
    → 存起來 → 以該副開局。

    每一段單獨都有測試，但接起來才看得出接縫：結算畫面拿到的規格、碼的形式、編輯器
    吃進去的形狀、存進 localStorage 的樣子、開局時送出去的 body——任何一處形狀對不上，
    單段的測試都照樣綠。
    """
    import importlib.util as _ilu
    _s = _ilu.spec_from_file_location("golden_staging", ROOT / "tests/test_battle_staging.py")
    T = _ilu.module_from_spec(_s)
    _s.loader.exec_module(T)

    async def go():
        async with shot.open_app(1100, 900, lang="zh-TW", seed=11) as c:
            # 1) 以「隨機組一副」開局
            await c.js("""(() => {
              const s = document.getElementById("your-deck");
              s.value = "random:build"; s.dispatchEvent(new Event("change"));
            })()""")
            await T._start(c, rounds=1)
            for _ in range(12):
                if await c.js(
                        """(() => !document.getElementById("result")"""
                        """.classList.contains("hidden"))()"""):
                    break
                await T._play_round(c)
            played = json.loads(await c.js(
                """(() => JSON.stringify(myDeckThisMatch))()"""))
            assert played and len(played["pages"]) == 12, played

            # 2) 結算畫面複製碼
            await c.js("""document.getElementById("deck-code-btn").click()""")
            await asyncio.sleep(1.4)
            code = await c.js("""document.getElementById("deck-code-out").value""")
            assert len(code.replace("-", "")) == 38, code

            # 3) 回開始畫面，開一副空白牌組，把碼貼進去
            await c.js("""document.getElementById("again-btn").click()""")
            await asyncio.sleep(0.8)
            await c.js("""(() => { location.reload(); })()""")
            await asyncio.sleep(1.2)
            await c.js("""document.getElementById("new-deck-btn").click()""")
            await asyncio.sleep(0.5)
            await c.js("""document.getElementById("bd-paste").click()""")
            await c.js(f"""(() => {{
              document.getElementById("bd-code-in").value = {code!r};
              document.getElementById("bd-code-apply").click();
            }})()""")
            await asyncio.sleep(1.5)
            got = json.loads(await c.js("""(() => JSON.stringify({
              ch: draft.character, pages: draft.pages,
              saveDisabled: document.getElementById("bd-save").disabled,
            }))()"""))
            assert got["ch"] == played["character"], (got["ch"], played["character"])
            assert got["pages"] == played["pages"], "貼進來的牌組與打完那副不同"
            assert not got["saveDisabled"], "貼進來的牌組存不了"

            # 4) 存起來
            await c.js("""(() => {
              document.getElementById("bd-name").value = "旅行過的牌組";
              document.getElementById("bd-save").click();
            })()""")
            await asyncio.sleep(1.0)
            saved = json.loads(await c.js("""(() => {
              const all = customDecks();
              const id = Object.keys(all).find(k => all[k].name === "旅行過的牌組");
              return JSON.stringify({id, deck: id ? all[id] : null});
            })()"""))
            assert saved["id"], "沒存進去"
            assert saved["deck"]["pages"] == played["pages"], saved["deck"]

            # 5) 以該副開局
            await c.js(f"""(() => {{
              const s = document.getElementById("your-deck");
              s.value = "custom:{saved['id']}"; s.dispatchEvent(new Event("change"));
            }})()""")
            await T._start(c, rounds=1)
            alive = json.loads(await c.js("""(() => JSON.stringify({
              hp: state.board ? state.board.hps[0] : null,
              started: !document.getElementById("battle").classList.contains("hidden"),
            }))()"""))
            assert alive["started"] and alive["hp"] > 0, alive
    run(go())
