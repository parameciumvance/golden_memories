"""從對戰紀錄查卡，在真的瀏覽器裡的驗收（add-log-card-lookup 任務 4.1–4.6）。

這支測試盯的是一件事：紀錄的每一行從「一個字串」變成「文字節點與按鈕交錯的串」之後，
有沒有把原本的性質弄丟。

原本的性質有三個，而且都是安靜地失去的那種：
1. 紀錄存的是事件不是句子，所以換語言時整段重新成句——卡名也必須跟著換，不能在產生
   事件的當下就定型。
2. 紀錄只經 `textContent`，所以資料不可能變成標記。卡名是資料。
3. 哨兵（`logLineEl` 用來標出卡名該插在哪的字元）放進去之後一定會被切掉。漏切一次，
   畫面上就會出現一個看不出是什麼的怪字，而沒有人會知道要去哪裡找它。

開一次瀏覽器要十幾秒，所以整場只打一次，把每條測試要看的東西一次收齊（與
`tests/test_trilingual_ui.py` 的 `three_matches` 同一個做法）。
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


# 紀錄欄現況：每一行的字、以及該行有哪些可點的卡名。
READ_LOG = """
(() => {
  const rows = [...document.querySelectorAll("#log > div")].map((d) => ({
    text: d.textContent,
    cards: [...d.querySelectorAll("button.logcard")].map((b) => ({
      tag: b.tagName, name: b.textContent, number: b.title,
      type: b.type, disabled: b.disabled, tabIndex: b.tabIndex,
    })),
    elements: [...d.children].map((e) => e.tagName),
  }));
  const log = document.getElementById("log");
  return JSON.stringify({ rows, scrollable: log.scrollHeight > log.clientHeight + 1,
                          text: log.textContent });
})()
"""


@pytest.fixture(scope="module")
def played() -> dict:
    """開一場打幾回合，把每條測試要看的東西一次收齊。"""
    async def go():
        out = {}
        async with shot.open_app(1280, 880, lang=LANGS[0], seed=7) as c:
            await c.js("document.getElementById('start-btn').click(); 0")
            await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選牌")
            for _ in range(6):
                got = await c.js(
                    "(() => { const k = document.querySelectorAll('#hand .cand');"
                    " if (!k.length) return 'no-cand'; k[0].click(); return 'ok'; })()")
                if got != "ok":
                    break
                await shot.confirm_pick(c)   # 點候選只是預覽，要再確定一次才打得出去
                await asyncio.sleep(3.2)
            out["log"] = json.loads(await c.js(READ_LOG))

            # 4.1 + 4.3：卷到最上面，點**第一則**卡名（它早就被後來的回合推出可視範圍了），
            # 並與直接用 showCardDetail 開同一張卡的結果比對。
            out["click"] = json.loads(await c.js("""
              (() => {
                const log = document.getElementById("log");
                const wasAtBottom = log.scrollTop > 0;
                log.scrollTop = 0;
                const b = document.querySelector("#log button.logcard");
                if (!b) return JSON.stringify({ none: true });
                const number = b.title;
                b.click();
                const read = () => ({
                  name: document.getElementById("detail-name").textContent,
                  meta: document.getElementById("detail-meta").textContent,
                  eff: document.getElementById("detail-eff").textContent,
                  open: !document.getElementById("card-detail").classList.contains("hidden"),
                });
                const fromLog = read();
                document.getElementById("card-detail").classList.add("hidden");
                showCardDetail(CARDS[number]);
                const direct = read();
                document.getElementById("card-detail").classList.add("hidden");
                return JSON.stringify({ wasAtBottom, number, clicked: b.textContent,
                                        fromLog, direct });
              })()
            """))

            # 4.2：三種語言各讀一次紀錄，連同事件本身（鍵與具名值）一起取。
            out["langs"] = {}
            for lang in LANGS:
                await c.js(f"switchLang({json.dumps(lang)}); 0")
                await asyncio.sleep(0.4)
                out["langs"][lang] = json.loads(await c.js(f"""
                  (() => {{
                    const rows = {READ_LOG};
                    return JSON.stringify({{
                      lang: I18n.lang(),
                      rows: JSON.parse(rows).rows,
                      entries: logEntries.map((e) => [e.key, e.values ?? null]),
                    }});
                  }})()
                """))
            await c.js(f"switchLang({json.dumps(LANGS[0])}); 0")
            await asyncio.sleep(0.4)

            # 4.4：卡池查無的卡號。
            out["unknown"] = json.loads(await c.js("""
              (() => {
                const el = logLineEl({ key: "log.effect",
                                       values: { source: ofCard("99-999X") } });
                return JSON.stringify({ text: el.textContent,
                                        buttons: el.querySelectorAll("button").length,
                                        elements: [...el.children].map((e) => e.tagName) });
              })()
            """))

            # 4.5：卡名含看起來像標記的字元。不放會執行的東西——headless Chrome 的
            # alert() 會把整個瀏覽器卡住，測試會從「紅」變成「掛著」。
            out["markup"] = json.loads(await c.js("""
              (() => {
                const number = Object.keys(CARDS)[0];
                const card = CARDS[number];
                const keep = card.name;
                card.name = { "zh-TW": "<b>心</b>5 &amp; <i>盾</i>" };
                const el = logLineEl({ key: "log.effect",
                                       values: { source: ofCard(number) } });
                card.name = keep;
                return JSON.stringify({ text: el.textContent,
                                        inner: [...el.querySelectorAll("*")]
                                                 .map((e) => e.tagName) });
              })()
            """))

            # 4.6：兩個邊界。模板缺字時 t() 回 ⟦key⟧，一個哨兵都沒有；同一行有兩個卡片
            # 插值（而且其中一個用了兩次）時，每個切口要指回對的那一張。
            out["edges"] = json.loads(await c.js("""
              (() => {
                const [a, b] = Object.keys(CARDS);
                const missing = logLineEl({ key: "log.__no_such_key__",
                                            values: { source: ofCard(a) } });
                const realT = I18n.t;
                I18n.t = (k, p) => `${p.x}／${p.y}／${p.x}`;
                let two;
                try {
                  two = logLineEl({ key: "whatever",
                                    values: { x: ofCard(a), y: ofCard(b) } });
                } finally { I18n.t = realT; }
                return JSON.stringify({
                  missing: { text: missing.textContent,
                             buttons: missing.querySelectorAll("button").length },
                  two: { text: two.textContent,
                         numbers: [...two.querySelectorAll("button.logcard")]
                                    .map((e) => e.title) },
                  expect: [a, b, a],
                });
              })()
            """))
        return out

    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


def _card_rows(log: dict) -> list[dict]:
    return [r for r in log["rows"] if r["cards"]]


def test_the_log_says_which_card_it_was(played):
    """紀錄中提到某張卡的行 SHALL 以卡名呈現，SHALL NOT 只呈現卡號
    （`battle-ui`〈紀錄說得出發動的是哪張卡〉）。
    """
    log = played["log"]
    rows = _card_rows(log)
    assert rows, "整場打完紀錄裡一張卡都沒提到，這條測試什麼都沒驗到"
    for row in rows:
        for card in row["cards"]:
            assert card["name"], f"卡名是空的：{row['text']}"
            assert card["name"] != card["number"], (
                f"紀錄顯示的還是卡號：{row['text']}")
            assert card["number"] not in row["text"], (
                f"卡號仍然出現在行內（決策 5 是只放卡名）：{row['text']}")


def test_the_card_name_is_a_real_button(played):
    """卡名 SHALL 可由鍵盤操作，SHALL NOT 只有指標裝置點得到（`battle-ui`〈結算回饋〉）。

    問的是「它是不是真的按鈕」而不是「它看起來像不像」：`tabIndex` 與 `tagName` 決定
    鍵盤到不到得了，而加了 click 的 `<span>` 兩者都不滿足（決策 4）。
    """
    for row in _card_rows(played["log"]):
        for card in row["cards"]:
            assert card["tag"] == "BUTTON", f"卡名是 {card['tag']}，不是按鈕"
            assert card["type"] == "button", "沒有 type=button，放進表單裡會變成送出鈕"
            assert card["disabled"] is False
            assert card["tabIndex"] >= 0, "鍵盤走不到"


def test_clicking_a_card_in_the_log_opens_the_same_detail(played):
    """從紀錄選取卡名 SHALL 開啟該卡的卡片詳情，內容 SHALL 與從其他入口開啟時相同
    （`battle-ui`〈從紀錄開啟卡片詳情〉）。
    """
    got = played["click"]
    assert not got.get("none"), "紀錄裡沒有可點的卡名"
    assert got["fromLog"]["open"], "點了卡名，卡片詳情沒有打開"
    assert got["fromLog"] == got["direct"], (
        f"從紀錄開與直接開不是同一張卡的同一份內容：\n"
        f"  紀錄：{got['fromLog']}\n  直接：{got['direct']}")
    assert got["clicked"] in got["fromLog"]["name"], (
        f"點的是「{got['clicked']}」，開出來的卻是「{got['fromLog']['name']}」")


def test_an_entry_scrolled_out_of_sight_is_still_openable(played):
    """卷動過去的回合其卡名 SHALL 同樣可開啟，SHALL NOT 只有最新一則可開啟
    （`battle-ui`〈卷動過去的回合仍查得到〉）。

    上面那條點的就是**第一則**卡名——它早就被後來的回合推出可視範圍了。這裡驗的是
    「它真的被推出去了」，否則上面那條只是又點了一次看得見的東西。
    """
    got = played["click"]
    assert played["log"]["scrollable"], (
        "紀錄欄根本沒有長到需要捲動，這條測試什麼都沒驗到——請多打幾回合")
    assert got["wasAtBottom"], "紀錄沒有停在底部，第一則不見得在可視範圍外"
    assert got["fromLog"]["open"], "卷上去的那一則點不開"


def test_switching_language_changes_the_name_not_the_entries(played):
    """換語言時卡名 SHALL 改以新語言呈現，而紀錄的條目與順序 SHALL 不變
    （`localization`〈語言可隨時切換且記得住〉）。

    這條同時是決策 1 的對價：具名值存的是標記不是卡名，所以三種語言的 `logEntries`
    必須一字不差。哪天有人把卡名寫死進 `values`，這裡就會紅。
    """
    got = played["langs"]
    assert [got[la]["lang"] for la in LANGS] == list(LANGS), (
        f"三輪根本不是三種語言：{[got[la]['lang'] for la in LANGS]}")
    base = got[LANGS[0]]
    for lang in LANGS[1:]:
        assert got[lang]["entries"] == base["entries"], (
            f"{lang} 的紀錄事件與 {LANGS[0]} 不同——卡名被寫死進具名值了")
    names = {la: [c["name"] for r in got[la]["rows"] for c in r["cards"]] for la in LANGS}
    numbers = {la: [c["number"] for r in got[la]["rows"] for c in r["cards"]] for la in LANGS}
    assert names[LANGS[0]], "紀錄裡一個卡名都沒有"
    for lang in LANGS[1:]:
        assert numbers[lang] == numbers[LANGS[0]], (
            f"{lang} 指到的卡與 {LANGS[0]} 不同：{numbers[lang]} / {numbers[LANGS[0]]}")
    assert names["ja"] != names["zh-TW"] or names["en"] != names["zh-TW"], (
        f"三種語言的卡名一模一樣，卡名沒有跟著語言換：{names}")


def test_a_card_the_pool_does_not_know_stays_plain_text(played):
    """卡池查無該卡號時 SHALL 原樣呈現卡號，且 SHALL NOT 可開啟
    （`battle-ui`〈查無卡時不留死入口〉）。
    """
    got = played["unknown"]
    assert "99-999X" in got["text"], f"查無的卡號沒有原樣顯示：{got['text']}"
    assert got["buttons"] == 0, "查無的卡仍然做出了一顆點了沒反應的按鈕"
    assert got["elements"] == [], f"那一行不該有任何元素：{got['elements']}"


def test_a_card_name_still_cannot_turn_into_markup(played):
    """任何插值的值含有看起來像標記的字元時 SHALL 原樣呈現為文字
    （`localization`〈插值不會讓句子變成可被注入的標記〉）。

    改之前整行一路到 `textContent`，所以這是白送的；改之後是一串節點，白送的東西就
    不再白送了。哪天有人圖方便把它接回 `innerHTML`，這條會紅。
    """
    got = played["markup"]
    assert "<b>心</b>5 &amp; <i>盾</i>" in got["text"], (
        f"標記字元沒有逐字出現：{got['text']}")
    assert got["inner"] == ["BUTTON"], (
        f"卡名產生了額外的元素，字被當成標記解讀了：{got['inner']}")


def test_the_sentinel_never_reaches_the_screen(played):
    """哨兵 SHALL NOT 出現在畫面上，模板缺字或一行有多個卡片插值時亦然（design 風險項）。

    哨兵是 `logLineEl` 用來標出卡名該插在哪的字元。放進去的那一段一定會被切掉——
    漏切一次，畫面上就多一個看不出是什麼的怪字，而沒有人會知道要去哪裡找它。
    """
    assert NUL not in played["log"]["text"], "整場打完的紀錄裡有哨兵漏出來"
    for lang, got in played["langs"].items():
        for row in got["rows"]:
            assert NUL not in row["text"], f"{lang} 的這一行有哨兵：{row['text']!r}"

    edges = played["edges"]
    miss = edges["missing"]
    assert NUL not in miss["text"], f"模板缺字時漏出哨兵：{miss['text']!r}"
    assert "⟦" in miss["text"], f"模板缺字時應該是 ⟦key⟧：{miss['text']!r}"
    assert miss["buttons"] == 0, "模板根本沒用到那個插值，卻還是放了一顆按鈕"

    two = edges["two"]
    assert NUL not in two["text"], f"一行兩個卡片插值時漏出哨兵：{two['text']!r}"
    assert two["numbers"] == edges["expect"], (
        f"切口指回的卡不對：{two['numbers']}，應為 {edges['expect']}")
