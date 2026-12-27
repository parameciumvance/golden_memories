"""卡面上的屬性，與卡框（update-card-face）。

這支測試問的是只有瀏覽器答得出來的三件事：

1. **屬性真的印在卡面上**，而不是只有右鍵的卡片詳情查得到。22 張卡的效果以
   「自己開的是某屬性的見開き」為發動條件，選牌當下三組六張同時在場——資訊若要
   逐張開詳情才拿得到，等於不存在。

2. **屬性沒有把卡面撐開。** 中日文的屬性（「守護」）行框比拉丁文高 2px，而卡片總高
   是固定的；那 2px 會被插圖或效果區吸走，於是同一列裡有屬性的卡與沒屬性的卡內部
   佈局就不一樣了。這條在三種語言下各問一次。

3. **卡框的粗細只有一處定義。** 不比對座標常數，而是當場把 --cbw 改掉再量一次：
   卡圖裁切點與合計攻擊力的位置都要跟著動，且動到算式說的位置。寫死常數的版本
   會在這一步留在原地。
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

LANGS = ("zh-TW", "ja", "en")
RARITIES = ("legend", "sr", "r", "c")

# 屬性的日文原值 → 各語言的寫法。譯名表在 data/cards.<lang>.json 的保留鍵 _attributes，
# 測試自己讀一次，不向前端問——向前端問等於拿它的答案對它自己的答案。
_CARDS = json.loads((ROOT / "data/cards.json").read_text("utf-8"))
ATTR_JA = {c["number"]: c.get("attribute") for c in _CARDS}
ATTR_TEXT = {
    lang: json.loads((ROOT / f"data/cards.{lang}.json").read_text("utf-8")).get("_attributes", {})
    for lang in ("zh-TW", "en")
}
ATTR_TEXT["ja"] = {ja: ja for ja in {a for a in ATTR_JA.values() if a}}

# 兩副都帶屬性的牌組：蒂歐 10 張守護 ＋ 14 張無屬性（同一列裡兩種情況都有），
# 黃雷則是信愛與格闘——屬性不只一種，才看得出讀的是卡自己的屬性。
DECK, OPP = "tio", "wonrei"

READ = """
(() => {
  const pick = (e) => {
    const meta = e.querySelector(".meta");
    const attr = meta.querySelector(".attr");
    const cs = getComputedStyle(e);
    return {
      n: e.dataset.number,
      where: e.closest(".cand") ? "cand" : "field",
      rarity: [...e.classList].find((k) => ["legend", "sr", "r", "c"].includes(k)) || null,
      attr: attr ? attr.textContent : null,
      metaKids: meta.children.length,
      metaH: meta.clientHeight,
      metaClipped: meta.scrollWidth > meta.clientWidth,
      frame: cs.backgroundImage,
      borderColor: cs.borderTopColor,
      ring: cs.boxShadow,
      borderW: parseFloat(cs.borderTopWidth),
      offsetW: e.offsetWidth,
      cssW: parseFloat(cs.width),
    };
  };
  const cand = document.querySelector("#hand .cand");
  return JSON.stringify({
    cards: [...document.querySelectorAll("#battle .card[data-number]")].map(pick),
    candBorder: cand ? getComputedStyle(cand).borderTopColor : null,
    gold: getComputedStyle(document.documentElement).getPropertyValue("--gold").trim(),
  });
})()
"""

# 卡框粗細改變後，這三處都該跟著動。數字只有一組算式，與 style.css 的那一條相同。
GEOM = """
(() => {
  const card = document.querySelector("#you-page .card");
  const art = card.querySelector(".art");
  return JSON.stringify({
    cbw: parseFloat(getComputedStyle(card).borderTopWidth),
    cw: parseFloat(getComputedStyle(card).width),
    artMax: parseFloat(getComputedStyle(art).maxHeight),
    oppTop: parseFloat(getComputedStyle(document.getElementById("atk-opp")).top),
    candTop: parseFloat(getComputedStyle(document.querySelector(".cand-atk")).top),
    candInner: (() => {
      const k = document.querySelector("#hand .cand .card");
      const cs = getComputedStyle(k);
      return parseFloat(cs.width) - 2 * parseFloat(cs.borderTopWidth);
    })(),
  });
})()
"""


async def _until(c, expr: str, what: str, tries: int = 300):
    for _ in range(tries):
        if await c.js(expr) in (True, "true"):
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"等不到{what}")


async def _play_one_round(c):
    for key, deck in (("your-deck", DECK), ("ai-deck", OPP)):
        await c.js(f"(() => {{ const s = document.getElementById('{key}');"
                   f" s.value = {json.dumps(deck)}; return s.value; }})()")
    await c.js("document.getElementById('start-btn').click(); 0")
    await _until(c, "!!document.querySelector('#hand .cand')", "第一回合的候選")
    await c.js("document.querySelectorAll('#hand .cand')[0].click(); 0")
    # 場上要有牌才量得到對頁那一側，所以等畫面回到選牌狀態
    await _until(c,
                 "document.querySelectorAll('#you-page .card').length === 2"
                 " && !!document.querySelector('#hand .cand')"
                 " && !!document.querySelector('.cand-atk')",
                 "第二回合的選牌畫面")


@pytest.fixture(scope="module")
def seen() -> dict:
    async def go():
        out = {}
        for lang in LANGS:
            async with shot.open_app(1440, 1000, lang=lang, seed=5) as c:
                await _play_one_round(c)
                out[lang] = json.loads(await c.js(READ))
                if lang == "zh-TW":
                    before = json.loads(await c.js(GEOM))
                    await c.js("document.documentElement.style.setProperty('--cbw','7px'); 0")
                    await asyncio.sleep(0.2)
                    after = json.loads(await c.js(GEOM))
                    out["geom"] = {"before": before, "after": after}
        return out

    try:
        return asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")


# ---------- 屬性 ----------

def test_a_card_with_an_attribute_shows_it_on_the_card_face(seen):
    """有屬性的卡，屬性就印在卡面上——候選區與場上都要有。"""
    for lang in LANGS:
        cards = seen[lang]["cards"]
        withattr = [c for c in cards if ATTR_JA.get(c["n"])]
        assert withattr, f"{lang}：這一場裡一張有屬性的卡都沒有，測不到東西"
        for c in withattr:
            want = ATTR_TEXT[lang][ATTR_JA[c["n"]]]
            assert c["attr"] == want, (
                f"{lang} 的 {c['n']}（{c['where']}）卡面上的屬性是 {c['attr']!r}，應為 {want!r}")
        assert {c["where"] for c in withattr} >= {"cand", "field"}, (
            f"{lang}：候選區與場上沒有同時測到有屬性的卡")


def test_a_card_without_an_attribute_leaves_no_placeholder(seen):
    """沒有屬性的卡不留空位——「沒發生的事不佔位」是本作一貫的做法。"""
    for lang in LANGS:
        none = [c for c in seen[lang]["cards"] if not ATTR_JA.get(c["n"])]
        assert none, f"{lang}：這一場裡每張卡都有屬性，測不到東西"
        for c in none:
            assert c["attr"] is None, f"{lang} 的 {c['n']} 沒有屬性卻印了 {c['attr']!r}"
            assert c["metaKids"] == 2, (
                f"{lang} 的 {c['n']} 卡號列有 {c['metaKids']} 格，沒有屬性時應只有卡號與稀有度")


def test_the_attribute_does_not_change_the_height_of_the_card_number_row(seen):
    """有屬性與沒屬性的卡，卡號列高度必須相同——否則效果區分到的高度就不一樣。"""
    for lang in LANGS:
        for where in ("cand", "field"):
            rows = [c for c in seen[lang]["cards"] if c["where"] == where]
            heights = {c["metaH"] for c in rows}
            assert len(heights) == 1, (
                f"{lang} 的{where}裡卡號列有 {sorted(heights)} 這幾種高度；"
                f"有屬性的是 {sorted({c['metaH'] for c in rows if c['attr']})}、"
                f"沒屬性的是 {sorted({c['metaH'] for c in rows if not c['attr']})}")


def test_the_card_number_row_does_not_overflow_in_any_language(seen):
    """三語都要放得下。英文的屬性最長（Protection），卡最窄的是候選區。"""
    for lang in LANGS:
        bad = [c["n"] for c in seen[lang]["cards"] if c["metaClipped"]]
        assert not bad, f"{lang} 的卡號列放不下：{bad}"


# ---------- 卡框 ----------

def test_every_rarity_gets_the_same_gold_frame(seen):
    """四種稀有度的卡框是同一個金框——稀有度不再以卡框的顏色編碼。"""
    cards = seen["zh-TW"]["cards"]
    frames = {c["frame"] for c in cards}
    assert len(frames) == 1, f"卡框不只一種長相：{frames}"
    frame = frames.pop()
    assert "gradient" in frame and frame.count("gradient") >= 2, (
        f"卡框不是「卡底 ＋ 金箔漸層」的雙層背景：{frame}")
    assert {c["borderColor"] for c in cards} == {"rgba(0, 0, 0, 0)"}, (
        "卡框的 border-color 不是透明——漸層是鋪在 border-box 上的，"
        "一旦有實色就會把金箔蓋掉")


def test_rarity_is_a_line_outside_the_frame_that_costs_no_space(seen):
    """稀有度退居最外緣，而且不吃卡內空間：offsetWidth 必須等於卡寬本身。"""
    for c in seen["zh-TW"]["cards"]:
        assert c["offsetW"] == pytest.approx(c["cssW"], abs=0.5), (
            f"{c['n']} 的外緣線佔了版面：offsetWidth {c['offsetW']} ≠ 卡寬 {c['cssW']}")
        if c["rarity"] == "legend":
            # legend 的外緣是彩虹，box-shadow 做不出漸層，改由 ::after 畫
            assert c["ring"] == "none", f"legend 的 {c['n']} 不該同時有單色外緣線"
        else:
            assert "0px 0px 0px 1px" in c["ring"], (
                f"{c['n']}（{c['rarity']}）沒有 1px 的外緣線：{c['ring']}")


def test_the_four_rarities_are_still_told_apart(seen):
    """改成金框之後稀有度仍要分得出來——四種外緣線不能是同一個顏色。"""
    rings = {}
    for c in seen["zh-TW"]["cards"]:
        if c["rarity"] and c["rarity"] != "legend":
            rings.setdefault(c["rarity"], set()).add(c["ring"])
    seen_colours = {r: next(iter(v)) for r, v in rings.items()}
    assert len(set(seen_colours.values())) == len(seen_colours), (
        f"有兩種稀有度的外緣線同色：{seen_colours}")


def test_the_picked_candidate_group_is_not_gold(seen):
    """候選組的外框不能也是金的——卡框已經是金的，兩層金會黏成一塊。"""
    s = seen["zh-TW"]
    assert s["candBorder"], "讀不到候選組的外框色"
    assert s["candBorder"] != _rgb(s["gold"]), (
        f"候選組的外框與卡框同為金色（{s['candBorder']}），分不出選的是哪一組")


def test_the_frame_width_has_a_single_definition(seen):
    """把 --cbw 改掉，卡圖裁切點與兩處合計攻擊力都要跟著動到算式說的位置。

    這一條是在問「有沒有人又把邊框寫死成數字」。寫死的那一處不會動，差距會落在
    零點幾個像素——所以這裡不給容差地重算，而不是比「有沒有變」。
    """
    for when in ("before", "after"):
        g = seen["geom"][when]
        inner = g["cw"] - 2 * g["cbw"]
        assert g["artMax"] == pytest.approx(inner * 0.80, abs=0.1), (
            f"--cbw={g['cbw']}px 時卡圖裁切點是 {g['artMax']}，算式說該是 {inner * 0.80}")
        assert g["oppTop"] == pytest.approx(4 + g["cbw"] + inner * 0.1121, abs=0.1), (
            f"--cbw={g['cbw']}px 時對手的合計攻擊力在 {g['oppTop']}")
    a, b = seen["geom"]["before"], seen["geom"]["after"]
    assert a["cbw"] != b["cbw"], "--cbw 沒有真的被改掉，這條測試沒測到東西"
    assert a["artMax"] != b["artMax"] and a["oppTop"] != b["oppTop"], (
        "改了卡框粗細，卡圖裁切點或合計攻擊力卻留在原地——某處又把邊框寫死了")
    # 候選那一側用的是另一個「上方空隙」（.cand 的 6px 內距），但同樣得吃 --cbw。
    # 候選卡與場上卡的 --cw 不同，所以這裡用候選自己的卡寬重算。
    for g in (a, b):
        assert g["candTop"] == pytest.approx(6 + g["cbw"] + g["candInner"] * 0.1121, abs=0.1), (
            f"--cbw={g['cbw']}px 時候選的合計攻擊力在 {g['candTop']}")


def _rgb(hexcolor: str) -> str:
    h = hexcolor.lstrip("#")
    return "rgb({}, {}, {})".format(*(int(h[i:i + 2], 16) for i in (0, 2, 4)))
