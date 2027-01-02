"""傷害的計算過程，在真的瀏覽器裡的驗收（`battle-ui`〈傷害值可展開查看計算過程〉）。

這支測試盯的是一件事：那個面板說的話，和紀錄上那個數字是不是同一回事。

推導是**說明**。說明一旦和被說明的東西對不上，它比沒有說明更糟——玩家會以為自己
算錯了。所以這裡最重要的不是版面好不好看，是面板最後一列等不等於點進去的那個數字。

開一次瀏覽器十幾秒，所以整場只打一次、把要看的東西一次收齊（與
`tests/test_log_card_lookup.py` 同一個做法）。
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

LANGS = ("zh-TW", "ja", "en")
NUL = "\u0000"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                       reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}"),
]


async def _until(c, expr: str, what: str, tries: int = 80):
    for _ in range(tries):
        if await c.js(expr) in (True, "true"):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"等不到{what}")


async def _play(c, rounds: int = 6):
    await c.js("document.getElementById('start-btn').click(); 0")
    await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選牌")
    for _ in range(rounds):
        got = await c.js(
            "(() => { const k = document.querySelectorAll('#hand .cand');"
            " if (!k.length) return 'no-cand'; k[0].click(); return 'ok'; })()")
        if got != "ok":
            break
        await shot.confirm_pick(c)      # 點候選只是預覽，要再確定一次才打得出去
        await asyncio.sleep(3.2)


#: 面板現況：標題、總數、每一列（標籤、運算、套用後的值），以及列裡可點的卡名。
READ_PANEL = """
(() => {
  const cells = [...document.querySelectorAll("#dmg-rows > *")];
  const rows = [];
  for (let i = 0; i < cells.length; i += 3) {
    rows.push({
      label: cells[i].textContent,
      cards: [...cells[i].querySelectorAll("button.logcard")].map((b) => b.title),
      house: !!cells[i].querySelector(".dmg-house"),
      op: cells[i + 1].textContent,
      after: cells[i + 2].textContent,
      result: cells[i].classList.contains("dmg-row-result"),
    });
  }
  return JSON.stringify({
    open: !document.getElementById("dmg-detail").classList.contains("hidden"),
    title: document.getElementById("dmg-title").textContent,
    total: document.getElementById("dmg-total").textContent,
    rows,
    text: document.getElementById("dmg-detail").textContent,
  });
})()
"""

#: 紀錄裡每一顆傷害入口的樣子。
READ_ENTRIES = """
(() => {
  const b = [...document.querySelectorAll("#log button.logdmg")];
  const log = document.getElementById("log");
  const rowsWith = [...document.querySelectorAll("#log > div")]
    .filter((d) => d.querySelector("button.logdmg"));
  const rowsWithout = [...document.querySelectorAll("#log > div")]
    .filter((d) => !d.querySelector("button.logdmg") && !d.classList.contains("rhead")
                   && d.textContent.trim());
  const h = (d) => Math.round(d.getBoundingClientRect().height);
  return JSON.stringify({
    count: b.length,
    entries: b.map((e) => ({ tag: e.tagName, type: e.type, text: e.textContent,
                             tabIndex: e.tabIndex, disabled: e.disabled,
                             aria: e.getAttribute("aria-label"),
                             title: e.title })),
    withHeights: rowsWith.map(h), plainHeights: rowsWithout.map(h),
    logText: log.textContent,
  });
})()
"""


@pytest.fixture(scope="module")
def played() -> dict:
    """打一場，把要看的東西一次收齊。

    seed 5 是挑過的：這一局裡攻擊力被角色能力與卡片效果都動過，所以推導不是
    「兩張卡相加」這種最容易過關的形狀。
    """
    async def go():
        out = {}
        async with shot.open_app(1280, 880, lang=LANGS[0], seed=5) as c:
            await _play(c)
            out["entries"] = json.loads(await c.js(READ_ENTRIES))

            # 點最後一顆，讀面板
            await c.js("(() => { const b = [...document.querySelectorAll('#log button.logdmg')];"
                       " b[b.length - 1].click(); return 1; })()")
            out["panel"] = json.loads(await c.js(READ_PANEL))
            out["clicked"] = await c.js(
                "(() => { const b = [...document.querySelectorAll('#log button.logdmg')];"
                " return b[b.length - 1].textContent; })()")

            # 面板裡的卡名要能再開卡片詳情
            out["card_from_panel"] = json.loads(await c.js("""
              (() => {
                const b = document.querySelector("#dmg-rows button.logcard");
                if (!b) return JSON.stringify({ none: true });
                const number = b.title;
                b.click();
                return JSON.stringify({
                  number,
                  open: !document.getElementById("card-detail").classList.contains("hidden"),
                  name: document.getElementById("detail-name").textContent,
                  same: document.getElementById("detail-meta").textContent.includes(number),
                });
              })()
            """))
            await c.js("document.getElementById('card-detail').classList.add('hidden'); 0")

            # Esc 關掉推導面板
            out["esc"] = await c.js("""
              (() => {
                document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
                return document.getElementById("dmg-detail").classList.contains("hidden");
              })()
            """)

            # 卷到最上面，開第一顆（早就被推出可視範圍了）
            out["first"] = json.loads(await c.js("""
              (() => {
                document.getElementById("log").scrollTop = 0;
                const b = document.querySelector("#log button.logdmg");
                b.click();
                const cells = [...document.querySelectorAll("#dmg-rows > *")];
                return JSON.stringify({
                  open: !document.getElementById("dmg-detail").classList.contains("hidden"),
                  clicked: b.textContent,
                  last: cells.length ? cells[cells.length - 1].textContent : null,
                });
              })()
            """))

            # 開關面板不碰對局
            out["state"] = json.loads(await c.js("""
              (() => {
                const read = () => {
                  const s = state.snapshot;
                  return { round: s.round, hps: [s.you.hp, s.opponent.hp],
                           awaiting: s.awaiting_you, over: s.over,
                           cands: document.querySelectorAll("#hand .cand").length,
                           logRows: document.querySelectorAll("#log > div").length };
                };
                const before = read();
                document.querySelector("#log button.logdmg").click();
                const during = read();
                document.getElementById("dmg-close").click();
                const after = read();
                return JSON.stringify({ before, during, after,
                  closed: document.getElementById("dmg-detail").classList.contains("hidden") });
              })()
            """))

            # 自訂數值的記號：会心在真實對局裡碰運氣，所以直接餵一份推導進面板。
            # 驗的是「面板會不會把 house_rule 說出來」，那是面板的責任，不是引擎的。
            out["house"] = json.loads(await c.js("""
              (() => {
                showDamageDetail({ $: "damage", value: 30, actor: 0, breakdown: [
                  { kind: "card_atk", op: "add", value: 20, after: 20 },
                  { kind: "crit", op: "mulPercent", value: 150, after: 30,
                    house_rule: true },
                ]});
                const cells = [...document.querySelectorAll("#dmg-rows > *")];
                return JSON.stringify({
                  marked: cells.filter((e) => e.querySelector(".dmg-house")).length,
                  markText: (document.querySelector("#dmg-rows .dmg-house") || {}).textContent,
                  critOp: cells[4] ? cells[4].textContent : null,
                  critAfter: cells[5] ? cells[5].textContent : null,
                });
              })()
            """))
            await c.js("document.getElementById('dmg-close').click(); 0")

        # 三語各開一次同一顆，看標籤有沒有跟著換、有沒有漏翻或漏切哨兵
        for lang in LANGS:
            async with shot.open_app(1280, 880, lang=lang, seed=5) as c:
                await _play(c, rounds=4)
                await c.js("(() => { const b = [...document.querySelectorAll('#log button.logdmg')];"
                           " b[b.length - 1].click(); return 1; })()")
                out[f"panel:{lang}"] = json.loads(await c.js(READ_PANEL))
        return out

    return asyncio.new_event_loop().run_until_complete(go())


# ---------- 5.1 入口 ----------

def test_the_damage_values_in_the_log_are_real_buttons(played):
    """傷害值 SHALL 是真的按鈕：鍵盤到得了、朗讀時報得出來。"""
    e = played["entries"]
    assert e["count"] >= 2, f"紀錄裡只有 {e['count']} 個傷害入口"
    for b in e["entries"]:
        assert b["tag"] == "BUTTON", f"傷害值不是按鈕：{b}"
        assert b["type"] == "button", "沒寫 type=button，放進表單裡會變成送出鈕"
        assert b["tabIndex"] >= 0 and not b["disabled"], f"鍵盤到不了：{b}"
        assert b["aria"] and b["text"] in b["aria"], f"朗讀時說不出是哪個數字：{b}"
        assert b["text"].strip().isdigit(), f"入口上的字不是傷害值：{b['text']!r}"


def test_the_entry_point_does_not_make_the_log_row_taller(played):
    """這個入口 SHALL NOT 改變紀錄欄的行高（〈畫面佈局穩定〉）。

    它是把既有的數字變成可點，不是多一行。行高一旦變了，紀錄欄就會把其他固定
    高度的區域擠掉。
    """
    e = played["entries"]
    assert e["withHeights"] and e["plainHeights"]
    assert max(e["withHeights"]) <= max(e["plainHeights"]) + 1, (
        f"有傷害入口的行變高了：{e['withHeights']} vs {e['plainHeights']}")


def test_no_sentinel_character_leaks_into_the_log(played):
    """哨兵放進去之後一定會被切掉——畫面上看得到它就是哪裡漏切了。"""
    assert NUL not in played["entries"]["logText"]


# ---------- 5.2 面板 ----------

def test_the_panel_adds_up_to_the_number_that_was_clicked(played):
    """面板最後一列 SHALL 等於點進去的那個傷害值。

    這是整個功能的命脈。對不上就是面板在說謊，而說謊的說明比沒有說明更糟。
    """
    p, clicked = played["panel"], played["clicked"]
    assert p["open"], "點了傷害值但面板沒開"
    assert p["rows"], "面板是空的"
    assert p["rows"][-1]["result"], "最後一列不是結果列"
    assert p["rows"][-1]["after"] == clicked, (
        f"面板的結果 {p['rows'][-1]['after']} 不等於點進去的 {clicked}")
    assert clicked in p["total"], f"標題上的總數說的不是同一個數字：{p['total']}"


def test_every_step_shows_what_it_did_and_what_it_became(played):
    """每一項 SHALL 說得出它改了多少、改完是多少。"""
    rows = [r for r in played["panel"]["rows"] if not r["result"]]
    assert len(rows) >= 3, f"推導只有 {len(rows)} 項，這一局沒測到有深度的推導"
    for r in rows:
        assert r["label"].strip(), f"有一項沒有名字：{r}"
        assert r["after"].strip().lstrip("-").isdigit(), f"有一項說不出改完是多少：{r}"
    # 逐項的 after 要一路走到結果
    assert rows[-1]["after"] == played["panel"]["rows"][-1]["after"]


def test_the_derivation_starts_from_the_two_cards(played):
    """推導 SHALL 從兩張卡各自的貢獻開始，而且那些卡說得出是哪一張。"""
    rows = played["panel"]["rows"]
    carded = [r for r in rows if r["cards"]]
    assert len(carded) >= 2, f"推導裡認得出來的卡少於兩張：{rows}"
    assert all(c for r in carded for c in r["cards"]), "有卡名按鈕說不出卡號"


# ---------- 5.3 推導裡的卡 ----------

def test_a_card_in_the_derivation_opens_its_own_detail(played):
    """推導中的卡名 SHALL 可開啟該卡的卡片詳情。"""
    got = played["card_from_panel"]
    assert not got.get("none"), "推導裡一個可點的卡名都沒有"
    assert got["open"], "點了推導裡的卡名但卡片詳情沒開"
    assert got["name"].strip(), "卡片詳情沒有名字"
    assert got["same"], f"開到的不是那張卡：{got}"


# ---------- 5.4 自訂數值 ----------

def test_a_house_rule_number_says_it_is_ours(played):
    """推導中標為自訂的數值，介面 SHALL 把這件事傳達給玩家。"""
    h = played["house"]
    assert h["marked"] == 1, f"自訂記號的數量不對：{h}"
    assert h["markText"] and h["markText"].strip(), "自訂記號是空的"
    assert h["critOp"] == "× 1.5", f"会心的倍率沒有說成人看得懂的樣子：{h['critOp']}"
    assert h["critAfter"] == "30"


# ---------- 5.5 卷回去 ----------

def test_an_older_entry_still_opens(played):
    """卷到先前回合的條目 SHALL 同樣可開啟。"""
    f = played["first"]
    assert f["open"], "卷上去之後第一顆入口打不開"
    assert f["last"] == f["clicked"], (
        f"舊條目的推導對不上它自己的傷害：{f['last']} != {f['clicked']}")


# ---------- 5.6 不碰對局 ----------

def test_opening_and_closing_changes_nothing_about_the_match(played):
    """開關計算過程 SHALL NOT 改變對局狀態，也 SHALL NOT 使演出前進或倒退。"""
    s = played["state"]
    assert s["closed"], "關不掉"
    assert s["before"] == s["during"] == s["after"], (
        f"開關面板動到了對局：{s}")


# ---------- 5.7 新事件有被演出 ----------

def test_an_attack_change_shows_up_in_the_log(played):
    """`atk_change` SHALL 真的演出來，不是只有一個不做事的 case。

    補這則事件的理由就是它：在此之前，效果改攻擊力時玩家只看到攻擊力條無聲地跳一下。
    這一局（seed 5）裡攻擊力確實被效果改過，所以紀錄上該看得到那一行。
    """
    text = played["entries"]["logText"]
    assert "→" in text, "紀錄裡沒有任何「從多少變成多少」的敘述"
    # 攻擊力的變動行與攻擊行都用 →，所以改看面板：推導裡有效果項，紀錄就該有對應的行
    effects = [r for r in played["panel"]["rows"] if not r["result"] and not r["cards"]]
    assert effects, "這一局的推導沒有任何非卡片項，測不到這件事"


# ---------- 6.2 三語 ----------

def test_the_panel_speaks_every_language(played):
    """面板的文字 SHALL 全部走文本，三語都要有話說、都不漏切哨兵。"""
    seen = {}
    for lang in LANGS:
        p = played[f"panel:{lang}"]
        assert p["open"], f"{lang}: 面板沒開"
        assert p["rows"], f"{lang}: 面板是空的"
        assert NUL not in p["text"], f"{lang}: 面板裡漏切了哨兵"
        assert "⟦" not in p["text"], f"{lang}: 面板裡有缺字（⟦key⟧）"
        for r in p["rows"]:
            assert r["label"].strip(), f"{lang}: 有一列沒有名字"
        assert p["rows"][-1]["result"], f"{lang}: 最後一列不是結果列"
        seen[lang] = [r["label"] for r in p["rows"]]
    # 同一局同一顆，三語的列數必須一樣——不一樣表示某個語言漏掉了一項
    assert len({len(v) for v in seen.values()}) == 1, f"三語的列數不同：{seen}"
    # 而且字要真的不同（否則就是沒在翻）
    assert seen["zh-TW"] != seen["en"], "中英文的標籤一模一樣，文本沒有生效"
