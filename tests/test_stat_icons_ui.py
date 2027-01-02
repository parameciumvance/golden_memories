"""數值圖示在真的瀏覽器裡的驗收（add-stat-icons 任務 3.2、3.4）。

`tests/test_stat_icons.py` 問的是「哪一段該變成圖示」，那在 node 下就答得出來。這一支問
的是只有瀏覽器答得出來的三件事：圖示真的畫進那兩個渲染點了嗎、它的名稱會不會跟著語言
換、以及——把文字換成節點之後，卡片文字有沒有因此獲得產生標記的能力。

最後那一件是這個改動最大的風險。改之前卡片文字一路到 `textContent`，所以卡名與效果文
完全不可能變成標記；改之後是一串節點。節點串本身仍然不可能變成標記，但只要哪天有人圖
方便把它接回 `innerHTML`，這個性質就會安靜地消失。所以這裡拿一段長得像標記的效果文餵
進去，要求它逐字出現在畫面上。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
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

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                       reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}"),
]


def _run(body):
    async def go():
        async with shot.open_app(lang=LANGS[0], seed=7) as c:
            await c.js("document.getElementById('start-btn').click(); 0")
            await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選牌")
            return await body(c)
    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


async def _until(c, expr: str, what: str, tries: int = 80):
    for _ in range(tries):
        if await c.js(expr) in (True, "true"):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"等不到{what}")


# 每一張場上卡與候選卡：卡號、`.eff` 裡的 <svg> 數、以及每個 <svg> 的 aria-label。
# 另外把同一張卡丟進卡片詳情，量 `#detail-eff`——那是第二個渲染點，字級也不同。
PROBE = """
(() => {
  const read = (el) => [...el.querySelectorAll("svg.sicon")].map(
    (s) => ({ key: [...s.classList].find((k) => k.startsWith("sicon-")).slice(6),
              label: s.getAttribute("aria-label"),
              title: s.querySelector("title") && s.querySelector("title").textContent }));
  const marks = (el) => [...el.querySelectorAll("span[class^='num-'],span[class^='kw-']")].map(
    (s) => ({ mark: s.className, text: s.textContent }));
  const cards = [...document.querySelectorAll(".card[data-number]")].map((el) => ({
    number: el.dataset.number,
    icons: read(el.querySelector(".eff")),
    marks: marks(el.querySelector(".eff")),
    text: el.querySelector(".eff").textContent,
  }));
  const one = cards[0] && CARDS[cards[0].number];
  let detail = null;
  if (one) {
    showCardDetail(one);
    detail = { number: one.number,
               icons: read(document.getElementById("detail-eff")),
               text: document.getElementById("detail-eff").textContent };
    document.getElementById("card-detail").classList.add("hidden");
  }
  return JSON.stringify({ lang: I18n.lang(), cards, detail });
})()
"""


# 兩方資訊列：有哪些圖示、盾那一格的數字與壓暗狀態。
BAR = """
(() => {
  const read = (side) => {
    const bar = document.getElementById(side + "-bar");
    const sh = document.getElementById("shield-" + side);
    return {
      icons: [...bar.querySelectorAll("svg.sicon")].map(
        (s) => [...s.classList].find((k) => k.startsWith("sicon-")).slice(6)),
      shieldIcon: sh.querySelectorAll("svg.sicon").length,
      // 數字包在 .statnum 裡（polish-battle-staging：跳號要能只改那個數字，
      // 不整段重繪資訊列）。直接問它，不必再濾掉 <svg> 裡給朗讀用的 <title>。
      shieldText: (sh.querySelector(".statnum") || {}).textContent || "",
      shieldOff: sh.classList.contains("off"),
      // SET 格：圖示的填色與整格的文字。有沒有登錄靠明暗分，所以量的是 fill。
      setFill: (() => {
        const path = document.querySelector("#set-" + side + " .sp-set");
        return path ? getComputedStyle(path).fill : null; })(),
      // 只算**看得見**的字：svg 裡那個 <title> 是給朗讀用的無障礙名稱，
      // 那一個要留著（名稱本來就該讀得到），畫面上不該有字。
      setText: [...document.getElementById("set-" + side).childNodes]
        .filter((n) => n.nodeType === 3).map((n) => n.textContent).join("").trim(),
    };
  };
  return JSON.stringify({ you: read("you"), opp: read("opp") });
})()
"""


def test_the_set_slot_is_the_hand_told_apart_by_brightness():
    """資訊列的 SET 格 SHALL 畫那隻手，有無登錄以**同一個圖示的明暗**分辨
    （`battle-ui`〈資訊列的 SET 格畫的是那隻手〉）。

    比的是兩態的亮度關係，不是兩個寫死的色碼：色票哪天微調，這條仍該說得出
    「登錄的比較亮」。SET 字樣則必須一個字都不剩——那是這條需求的另一半。
    """
    async def body(c):
        out = {}
        for name, held in (("empty", "false"), ("held", "true")):
            await c.js(f"state.board.sets = [{held}, {held}]; renderBars(); 0")
            await asyncio.sleep(0.2)
            out[name] = json.loads(await c.js(BAR))
        return out

    got = _run(body)
    for state, bars in got.items():
        for side, bar in bars.items():
            assert bar["setFill"], f"{side} 的 SET 格裡沒有那隻手（{state}）"
            assert bar["setText"] == "", (
                f"{side} 的 SET 格還印著 {bar['setText']!r}（{state}）——"
                f"這一格要的是圖示，不是數值的名稱文字")
    for side in ("you", "opp"):
        dim = _luma(got["empty"][side]["setFill"])
        lit = _luma(got["held"][side]["setFill"])
        assert lit > dim * 1.5, (
            f"{side} 的 SET 格登錄前後亮度沒拉開：沒登錄 {dim:.0f}、登錄 {lit:.0f}"
            f"（{got['empty'][side]['setFill']} → {got['held'][side]['setFill']}）")


def _luma(css_colour: str) -> float:
    """rgb(...) 的感知亮度。只用來比大小，係數取 Rec. 601。"""
    nums = [float(n) for n in re.findall(r"[\d.]+", css_colour)[:3]]
    r, g, b = nums
    return 0.299 * r + 0.587 * g + 0.114 * b


def test_the_icons_reach_both_places_the_effect_text_is_drawn():
    """候選／場上卡面的 `.eff` 與卡片詳情的 `#detail-eff` SHALL 都畫出圖示。

    數量對著 `StatIcons.tokenise` 當場算一次——不是對著寫死的數字，
    那樣只會驗到「我抄對了嗎」。
    """
    async def body(c):
        out = {}
        for lang in LANGS:
            await c.js(f"switchLang({json.dumps(lang)}); 0")
            await asyncio.sleep(0.4)
            got = json.loads(await c.js(PROBE))
            expect = json.loads(await c.js("""
              JSON.stringify(Object.fromEntries(
                [...document.querySelectorAll(".card[data-number]")].map((el) => {
                  const c = CARDS[el.dataset.number];
                  const rules = I18n.data("icon.rules");
                  const icons = effectLines(c).flatMap(
                    (l) => StatIcons.tokenise(l, rules).filter((p) => p.icon).map((p) => p.icon));
                  return [el.dataset.number, icons];
                })))
            """))
            out[lang] = (got, expect)
        return out

    got = _run(body)
    for lang, (seen, expect) in got.items():
        assert seen["cards"], f"{lang}：畫面上一張卡都沒有"
        for card in seen["cards"]:
            drawn = [i["key"] for i in card["icons"]]
            assert drawn == expect[card["number"]], (
                f"{lang} 的 {card['number']}：畫出 {drawn}，對應表說應該是 "
                f"{expect[card['number']]}（文字：{card['text']}）")
        assert seen["detail"] is not None, f"{lang}：卡片詳情沒打開"
        assert [i["key"] for i in seen["detail"]["icons"]] \
            == expect[seen["detail"]["number"]], \
            f"{lang}：卡片詳情的圖示與卡面上的不一致"
        total = sum(len(c["icons"]) for c in seen["cards"])
        assert total, f"{lang}：六張卡加起來一個圖示都沒有，這條測試什麼都沒驗到"


def test_a_raised_number_is_green_and_a_lowered_one_is_red():
    """增減數字 SHALL 上色：+N 綠、-N 紅，與卡面一致。

    顏色從 getComputedStyle 問出來——不是問 class 叫什麼，那只會驗到「我拼對了嗎」。
    """
    async def body(c):
        await c.js("showCardDetail(CARDS['01-178R']); 0")   # 心-2。盾+30。
        await asyncio.sleep(0.2)
        return json.loads(await c.js("""
          JSON.stringify([...document.getElementById("detail-eff")
            .querySelectorAll("span[class^='num-'],span[class^='kw-']")].map((s) => ({
              mark: s.className, text: s.textContent,
              colour: getComputedStyle(s).color })))
        """))

    got = _run(body)
    assert len(got) == 2, f"01-178R 應該有兩處上色（-2 與 +30），量到 {got}"
    by = {g["text"]: g for g in got}
    assert by["-2"]["mark"] == "num-down" and by["+30"]["mark"] == "num-up", got
    # rgb(77, 224, 59) = #4DE03B，rgb(210, 21, 26) = #D2151A
    assert by["+30"]["colour"] == "rgb(77, 224, 59)", by["+30"]
    assert by["-2"]["colour"] == "rgb(210, 21, 26)", by["-2"]


def test_a_keyword_is_green_and_an_attribute_name_is_cyan():
    """關鍵詞 SHALL 上色：金色回憶綠、屬性名水藍，與卡面一致。

    同樣從 getComputedStyle 問顏色。兩張卡一起看，是因為這兩種顏色必須分得開——
    量卡面時「金色メモリー」的綠（色相 113°）與盾圖示的綠（137°）就差在這裡。
    """
    async def body(c):
        out = {}
        for number in ("01-166L", "01-031L"):
            await c.js(f"showCardDetail(CARDS[{json.dumps(number)}]); 0")
            await asyncio.sleep(0.2)
            out[number] = json.loads(await c.js("""
              JSON.stringify([...document.getElementById("detail-eff")
                .querySelectorAll("span[class^='num-'],span[class^='kw-']")].map((s) => ({
                  mark: s.className, text: s.textContent,
                  colour: getComputedStyle(s).color })))
            """))
        return out

    got = _run(body)
    gold = [g for g in got["01-166L"] if g["mark"] == "kw-gold"]
    attr = [g for g in got["01-031L"] if g["mark"] == "kw-attr"]
    assert len(gold) == 1, f"01-166L 的金色回憶沒上色或上了不只一處：{got['01-166L']}"
    assert len(attr) == 1, f"01-031L 的重力沒上色或上了不只一處：{got['01-031L']}"
    # rgb(77, 224, 59) = #4DE03B（與 +N 同一個綠）、rgb(115, 213, 240) = #73D5F0（心之力的水藍）
    assert gold[0]["colour"] == "rgb(77, 224, 59)", gold[0]
    assert attr[0]["colour"] == "rgb(115, 213, 240)", attr[0]
    assert gold[0]["colour"] != attr[0]["colour"], "兩種關鍵詞的顏色變成同一個了"
    # 顏色只上在那個詞上，句子其餘部分還是原來的字
    assert gold[0]["text"] in ("金色回憶", "金色メモリー", "Golden Memory"), gold[0]
    assert attr[0]["text"] in ("重力", "Gravity"), attr[0]


def test_each_icon_carries_its_name_in_the_current_language():
    """每個圖示 SHALL 帶當前語言的名稱；切語言時圖示不變、名稱改變（`localization`）。"""
    async def body(c):
        out = {}
        for lang in LANGS:
            await c.js(f"switchLang({json.dumps(lang)}); 0")
            await asyncio.sleep(0.4)
            seen = json.loads(await c.js(PROBE))
            names, keys = {}, []
            for card in seen["cards"]:
                for i in card["icons"]:
                    names[i["key"]] = i["label"]
                    keys.append(i["key"])
                    assert i["title"] == i["label"], (
                        f"{lang}：{i['key']} 的 title 與 aria-label 不同"
                        f"（{i['title']} / {i['label']}）")
            out[lang] = (names, keys)
        return out

    got = _run(body)
    for lang, (names, _) in got.items():
        catalogue = json.loads(
            (ROOT / f"frontend/i18n/{lang}.json").read_text(encoding="utf-8"))["icon"]["name"]
        assert names, f"{lang}：沒量到任何圖示"
        for key, label in names.items():
            assert label == catalogue[key], \
                f"{lang} 的 {key} 讀出「{label}」，文本寫的是「{catalogue[key]}」"
            assert label and not label.startswith("⟦"), \
                f"{lang} 的 {key} 沒有名稱——對讀螢幕的人這裡就是一段空白"
    # 圖示本身不隨語言改變，名稱則必須改變
    assert len({tuple(keys) for _, keys in got.values()}) == 1, \
        f"切語言之後畫出來的圖示變了：{ {la: k for la, (_, k) in got.items()} }"
    per_key = {}
    for lang, (names, _) in got.items():
        for key, label in names.items():
            per_key.setdefault(key, set()).add(label)
    assert any(len(v) > 1 for v in per_key.values()), \
        f"三種語言的圖示名稱完全相同，這條測試量不到語言切換：{per_key}"


def test_the_info_bar_shield_is_an_icon_with_a_number():
    """資訊列的盾 SHALL 以圖示加數值呈現，與同列的 HP、心之力一致（`battle-ui`）。

    壓暗（盾為 0）的狀態不受影響：那是「這一格現在沒有東西」的訊號，與怎麼畫無關。
    """
    async def body(c):
        # 盾為 0 的那一刻先量一次，再塞一個盾量第二次——兩種狀態都要驗到
        out = {"zero": json.loads(await c.js(BAR))}
        # 資訊列畫的是 state.display（畫面走到哪），不是 state.board（盤面是多少）。
        # 直接戳 board 之後要讓顯示值追上去，否則畫面停在上一個數字——
        # 正式碼走的是 updateBoard→syncDisplay，這裡沒有事件可走，故手動同步。
        await c.js("state.board.shields = [12, 34];"
                   " syncDisplay({ instant: true }); renderBars(); 0")
        await asyncio.sleep(0.2)
        out["some"] = json.loads(await c.js(BAR))
        return out

    got = _run(body)
    for state, bars in got.items():
        for side, bar in bars.items():
            assert bar["icons"] == ["hp", "heart", "shield", "set"], (
                f"{side} 的資訊列圖示是 {bar['icons']}，"
                f"HP、心之力、盾與 SET 格應該都在，而且都是圖示")
            assert bar["shieldIcon"] == 1, f"{side} 的盾沒有圖示（{state}）"
    assert got["zero"]["you"]["shieldOff"] and got["zero"]["opp"]["shieldOff"], \
        "盾為 0 時沒有壓暗"
    assert got["some"]["you"]["shieldText"] == "12", got["some"]["you"]
    assert got["some"]["opp"]["shieldText"] == "34", got["some"]["opp"]
    assert not got["some"]["you"]["shieldOff"], "有盾卻還是壓暗的"


def test_card_text_still_cannot_turn_into_markup():
    """效果文裡長得像標記的字 SHALL 逐字呈現（add-stat-icons 決策 6）。

    改成節點串之前，卡片文字一路到 `textContent`，標記不可能產生。這條守住那個性質：
    哪天有人把渲染接回 `innerHTML`，這裡會紅，而畫面上只會看起來「少了一段字」。
    """
    # 刻意不放會執行的東西（onerror=alert 之類）：headless 的對話框會把整個瀏覽器卡住，
    # 變異就從「紅」變成「掛著」。要驗的是標記有沒有被當成標記，那用 <b> 與 &amp; 就夠了。
    MARKUP = "<b>心</b>5 &amp; <i>盾</i>"

    async def body(c):
        await c.js(f"""
          (() => {{
            const el = document.querySelector('.card[data-number]');
            const card = Object.assign({{}}, CARDS[el.dataset.number],
                                       {{ effect: {json.dumps(MARKUP)},
                                          effect_ja: {json.dumps(MARKUP)},
                                          effect_icon: null }});
            CARDS[el.dataset.number] = card;
            showCardDetail(card);
            return 0;
          }})()
        """)
        await asyncio.sleep(0.2)
        return json.loads(await c.js("""
          JSON.stringify({
            text: document.getElementById("detail-eff").textContent,
            tags: [...document.getElementById("detail-eff").querySelectorAll("*")]
                    .map((e) => e.tagName.toLowerCase()),
          })
        """))

    got = _run(body)
    # 「心」那個字會變成圖示，其餘每一個字元都要原樣在畫面上
    for chunk in ("<b>", "</b>", "5 &amp; ", "<i>", "</i>"):
        assert chunk in got["text"], f"「{chunk}」沒有逐字出現：{got['text']}"
    assert set(got["tags"]) <= {"svg", "path", "title"}, \
        f"效果文裡長出了不該有的元素：{got['tags']}"
