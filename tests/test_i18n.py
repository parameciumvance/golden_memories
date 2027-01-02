"""介面文本機制（`frontend/i18n.js`）。

為什麼這支測試存在：缺一個文本鍵的失敗方式是「畫面上一片空白」——沒有例外、沒有紅字，
和 14.11 那次「引擎發的事件掉進 `step()` 的 default 被靜靜吞掉」是同一類陷阱
（design 決策 8）。所以查找失敗必須留下可觀測的痕跡，而這支測試就是在釘那個痕跡。

為什麼能測到：文本查找被抽成不碰 DOM 的純模組，node 載得動（同 `tests/test_deck_import.py`）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "frontend/i18n.js"
I18N_DIR = ROOT / "frontend/i18n"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 才能執行前端模組")


def run_js(body: str, payload: object = None) -> object:
    """在 node 裡載入模組並執行一段腳本，回傳它 console.log 出來的 JSON。"""
    script = f"""
      const I18n = require({json.dumps(str(MODULE))});
      const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
      const out = (() => {{ {body} }})();
      console.log(JSON.stringify(out));
    """
    r = subprocess.run(["node", "-e", script], input=json.dumps(payload),
                       capture_output=True, text=True)
    assert r.returncode == 0, f"node 失敗：{r.stderr}"
    return json.loads(r.stdout)


# ---------- 查找與插值 ----------


def test_a_plain_key_comes_back():
    out = run_js("""
      I18n.setCatalogue("zh-TW", { start: { begin: "開始對戰" } });
      I18n.setLang("zh-TW");
      return I18n.t("start.begin");
    """)
    assert out == "開始對戰"


def test_nested_keys_are_addressed_by_dotted_path():
    out = run_js("""
      I18n.setCatalogue("zh-TW", { a: { b: { c: "深處" } } });
      I18n.setLang("zh-TW");
      return [I18n.t("a.b.c"), I18n.has("a.b"), I18n.has("a.b.c")];
    """)
    assert out == ["深處", False, True]


def test_named_params_are_interpolated():
    out = run_js("""
      I18n.setCatalogue("zh-TW", { r: "第 {round} 回合（{who}先攻）" });
      I18n.setLang("zh-TW");
      return I18n.t("r", { round: 3, who: "你" });
    """)
    assert out == "第 3 回合（你先攻）"


def test_a_param_can_appear_more_than_once_and_in_any_order():
    """語序是各語言自己的事——模板必須容許插值位置不同、重複出現（design 決策：敘述以模板產生）。"""
    out = run_js("""
      I18n.setCatalogue("zh-TW", { x: "{a} 打 {b}" });
      I18n.setCatalogue("en", { x: "{b} is hit by {a}, and {a} smiles" });
      I18n.setCatalogue("ja", { x: "{b}に{a}が攻撃" });
      const got = {};
      for (const l of ["zh-TW", "en", "ja"]) { I18n.setLang(l); got[l] = I18n.t("x", { a: "甲", b: "乙" }); }
      return got;
    """)
    assert out == {"zh-TW": "甲 打 乙", "en": "乙 is hit by 甲, and 甲 smiles", "ja": "乙に甲が攻撃"}


def test_a_null_param_renders_as_empty_not_as_the_word_null():
    out = run_js("""
      I18n.setCatalogue("zh-TW", { x: "[{v}]" });
      I18n.setLang("zh-TW");
      return [I18n.t("x", { v: null }), I18n.t("x", { v: 0 })];
    """)
    assert out == ["[]", "[0]"]


# ---------- 缺字要吵 ----------


def test_a_missing_key_in_the_current_language_falls_back_without_showing_the_key():
    """翻譯進度的落差：玩家該看到讀得懂的字，不是鍵名（localization〈缺字不顯示鍵名〉）。"""
    out = run_js("""
      I18n.setCatalogue("zh-TW", { only: { here: "只有中文有" } });
      I18n.setCatalogue("en", {});
      I18n.setLang("en");
      const text = I18n.t("only.here");
      return { text, missing: I18n.missing() };
    """)
    assert out["text"] == "只有中文有"
    assert out["text"] != ""
    assert "only.here" not in out["text"]
    # 安靜地用回退語言，但不是無聲：落差仍被記下來，才有辦法被 1.4 的掃描抓到
    assert [m["lang"] for m in out["missing"]] == ["en"]


def test_a_key_missing_everywhere_is_loud_and_never_blank():
    """兩邊都缺是程式錯誤，不是翻譯缺漏。此時空白才是最糟的結果。"""
    out = run_js("""
      I18n.setCatalogue("zh-TW", {});
      I18n.setLang("zh-TW");
      const text = I18n.t("nobody.has.this");
      return { text, missing: I18n.missing() };
    """)
    assert out["text"] != ""
    assert "nobody.has.this" in out["text"]          # 看得出是哪個鍵在出事
    assert len(out["missing"]) == 2                  # 當前語言與回退語言各記一次
    assert all(m["kind"] == "key" for m in out["missing"])


def test_an_unsupplied_param_is_recorded_rather_than_leaking_silently():
    """沒被換掉的 {round} 漏到畫面上，和缺鍵是同一類無聲失敗。"""
    out = run_js("""
      I18n.setCatalogue("zh-TW", { r: "第 {round} 回合" });
      I18n.setLang("zh-TW");
      const text = I18n.t("r", {});
      return { text, missing: I18n.missing() };
    """)
    assert out["missing"] == [{"kind": "param", "key": "r", "lang": "zh-TW", "param": "round"}]


def test_nothing_is_recorded_when_everything_resolves():
    """痕跡要只在真的出事時留下，否則它什麼都證明不了。"""
    out = run_js("""
      I18n.setCatalogue("zh-TW", { r: "第 {round} 回合" });
      I18n.setLang("zh-TW");
      I18n.t("r", { round: 1 });
      return I18n.missing();
    """)
    assert out == []


# ---------- 實際的三份目錄 ----------


def test_the_three_catalogues_parse_and_declare_their_own_name():
    """語言切換入口要顯示語言名稱，而那個名稱得由該語言自己提供。"""
    for lang in ("zh-TW", "ja", "en"):
        data = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        assert isinstance(data.get("lang", {}).get("name"), str), f"{lang} 沒有宣告自己的名稱"


def test_every_catalogue_has_a_note_saying_card_text_lives_elsewhere():
    """文本與遊戲資料分兩處是刻意的（design 決策 3）；在檔案裡寫明白，免得有人把卡名搬進來。"""
    for lang in ("zh-TW", "ja", "en"):
        data = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        assert data.get("_note"), f"{lang} 缺少 _note"


# ---------- 雙向掃描（任務 1.4）----------
#
# 14.11 的教訓在這裡重演一次：當時 `step()` 的 switch 有個 default，引擎發了新事件而前端沒接，
# 事件就被靜靜吞掉，直到做了「引擎發的都有人接、前端沒在等沒人發的」雙向掃描才發現。
# 文本鍵完全一樣：少一個鍵畫面空白，多一個鍵沒人知道它已經沒用了。兩個方向都要掃。


# 以 code 定址、因此沒有字面呼叫點的命名空間。這些不靠掃程式，改對著**真正會發出的 code**
# 來驗（見 _emitted_codes）——那比掃字面值更強：它問的是「伺服器可能回報的每一種理由，
# 三種語言都講得出來嗎」，而不只是「程式裡寫過的那幾個鍵在不在」。
DYNAMIC_NS = ("reason.", "side.", "slot.", "block.", "icon.name.")


def _used_keys() -> set[str]:
    """掃出程式裡 `t("...")` 用到的鍵。

    只認字面值，且字串後面必須直接是 `)` 或 `,`——否則 `t("reason." + code)` 會被誤讀成
    用了一個叫 `reason.` 的鍵。動態定址的命名空間另有 DYNAMIC_NS 那條路。
    """
    import re
    keys: set[str] = set()
    for f in (ROOT / "frontend/app.js", ROOT / "frontend/index.html"):
        if not f.exists():
            continue
        text = f.read_text(encoding="utf-8")
        keys |= set(re.findall(r'\bt\(\s*"([a-zA-Z0-9_.]+)"\s*[,)]', text))
        # 不是字串的文本（目前只有數值圖示的對應表）走 I18n.data()，不走 t()
        keys |= set(re.findall(r'\bdata\(\s*"([a-zA-Z0-9_.]+)"\s*[,)]', text))
        # 對戰紀錄不經 t()：事件先存起來，呈現時才成句（app.js 的 logLine／renderLog），
        # 所以鍵是 logLine 的第一個參數。不掃它的話，28 種敘述在缺鍵檢查下全是盲區。
        keys |= set(re.findall(r'\blogLine\(\s*"([a-zA-Z0-9_.]+)"\s*[,)]', text))
        # 版面上的靜態文字把鍵寫在 HTML 標籤上（data-t／data-t-title／data-t-ph，
        # 見 app.js 的 applyStaticText），這些也是「程式用到的鍵」——不一起掃的話，
        # 缺鍵檢查會對整個版面視而不見，而那正是介面文字最多的地方。
        keys |= set(re.findall(r'\bdata-t(?:-title|-ph|-aria)?="([a-zA-Z0-9_.]+)"', text))
        # 有幾句話要隨狀況換一種說法（「離開」在連線對戰裡等於棄權），所以它們的鍵是
        # 在執行時換掉的 data-t，寫在 setStaticKey 的第二個參數上而不是 t() 的第一個。
        # 不一起掃的話，那幾句正是「問法錯了也看不出來」的那種文字。
        keys |= set(re.findall(r'\bsetStaticKey\([^,]+,\s*"([a-zA-Z0-9_.]+)"', text))
    return keys


def _drawable_icons() -> set[str]:
    """`frontend/icons.js` 畫得出來的數值圖示。

    與 `_emitted_codes` 同一條路：`icon.name.*` 是以圖示代號定址的，程式裡沒有字面呼叫點
    （`I18n.t(`icon.name.${icon}`)`），所以不掃程式、改對著**真正畫得出來的那幾個**驗。
    圖示沒有名稱，對讀螢幕的人來說就是一段空白——而空白正是 localization 明文禁止的。
    """
    import json as _json
    import subprocess
    out = subprocess.run(
        ["node", "-e",
         f"console.log(JSON.stringify(require({str(ROOT / 'frontend/icons.js')!r}).KEYS))"],
        capture_output=True, text=True, check=True)
    return set(_json.loads(out.stdout))


def _emitted_codes() -> set[str]:
    """伺服器與前端可能發出的理由 code。

    掃的是 `issue("...")`／`DeckError("...")`／`IllegalCommand("...")`／`localIssue("...")`
    ／`TableError("...")` 的字面第一參數。這些是 code 的唯一來源：規則層不組句子，只給種類。

    `TableError` 是後來加的，而它一度是個洞：牌桌把 code 包在例外裡、到 API 那一層才
    `issue(e.code, ...)` 動態帶進去，於是這個掃字面值的查帳一個也看不到——只有恰好在
    app.py 裡直接寫死的那一個被抓到。新增一種帶 code 的例外時，這裡要跟著加，否則那一
    整類理由會安靜地沒有文案。
    """
    import re
    pat = re.compile(
        r'\b(?:issue|DeckError|DeckCodeError|IllegalCommand|TableError|localIssue'
        r'|issueError|badIssue)'
        r'\(\s*"([a-z0-9_]+)"')
    codes: set[str] = set()
    for f in [*(ROOT / "src/golden").rglob("*.py"),
              ROOT / "frontend/app.js", ROOT / "frontend/deck-import.js"]:
        codes |= set(pat.findall(f.read_text(encoding="utf-8")))
    return codes


def _catalogue_keys(lang: str) -> set[str]:
    data = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))

    def flat(obj, prefix=""):
        out = set()
        for k, v in obj.items():
            if k.startswith("_"):
                continue
            key = f"{prefix}.{k}" if prefix else k
            out |= flat(v, key) if isinstance(v, dict) else {key}
        return out

    return flat(data)


LANGS = ("zh-TW", "ja", "en")


@pytest.mark.parametrize("lang", LANGS)
def test_every_key_the_code_uses_exists_in_every_language(lang: str):
    missing = sorted(_used_keys() - _catalogue_keys(lang))
    assert not missing, f"{lang} 缺少程式用到的文本鍵：{missing}"


@pytest.mark.parametrize("lang", LANGS)
def test_every_reason_the_server_can_report_has_a_template(lang: str):
    """組牌理由是以 code 定址的，所以不能靠掃字面值——要對著會發出的 code 驗。

    漏一條的後果很具體：玩家組了一副不合法的牌，介面卻說不出哪裡不對。
    """
    have = _catalogue_keys(lang)
    missing = sorted(c for c in _emitted_codes() if f"reason.{c}" not in have)
    assert not missing, f"{lang} 缺少這些理由的文案：{missing}"


@pytest.mark.parametrize("lang", LANGS)
def test_every_stat_icon_has_a_readable_name_in_every_language(lang: str):
    """畫得出來的每個數值圖示 SHALL 在每種語言都有名稱（`localization`）。

    缺一個的後果：那個位置對讀螢幕的人就是一段空白，而且滑鼠指上去也問不出是什麼。
    以圖示取代文字不可以讓那段內容變得讀不到——看不見的字與缺字是同一件事。
    """
    have = _catalogue_keys(lang)
    missing = sorted(k for k in _drawable_icons() if f"icon.name.{k}" not in have)
    assert not missing, f"{lang} 缺少這些數值圖示的名稱：{missing}"


def test_no_language_names_an_icon_that_cannot_be_drawn():
    """反方向：名稱留著而圖示已經不存在，代表譯者在維護一段死掉的文字。"""
    drawable = _drawable_icons()
    for lang in LANGS:
        stale = sorted(k[len("icon.name."):] for k in _catalogue_keys(lang)
                       if k.startswith("icon.name.") and k[len("icon.name."):] not in drawable)
        assert not stale, f"{lang} 有畫不出來的圖示名稱：{stale}"


@pytest.mark.parametrize("lang", LANGS)
def test_both_sides_have_a_name_in_every_language(lang: str):
    """側別名稱是 `SIDE_NAMES` 從引擎搬過來的那份知識（design 決策 4）。"""
    have = _catalogue_keys(lang)
    assert {"side.mamodo", "side.partner"} <= have, f"{lang} 缺少側別名稱"


def test_no_reason_template_is_for_a_code_nobody_emits():
    """反方向：文案留著而 code 已經不存在，代表譯者在維護一段死掉的文字。"""
    codes = _emitted_codes()
    # 這兩個不是規則層的 code，是介面自己的字：泛用的「不合法」標籤，與未實作原因的變體
    allowed = codes | {"illegal", "card_unimplemented_no_reason"}
    for lang in LANGS:
        stale = sorted(k[len("reason."):] for k in _catalogue_keys(lang)
                       if k.startswith("reason.") and k[len("reason."):] not in allowed)
        assert not stale, f"{lang} 有沒人發出的理由文案：{stale}"


# 由伺服器或語言切換入口讀取、不經 t() 的中繼資料。
NOT_UI_TEXT = ("lang.",)

# 已寫好文案、但程式還沒改成從目錄取的鍵（add-trilingual-ui 任務 3.2／3.3 的抽取範圍）。
# 這份清單只能變短：抽到哪裡就從這裡刪到哪裡，歸零之前第 3 組就還沒做完。
# 為什麼不乾脆先不要寫這些文案：日文那幾條是照 design 決策 5 對著原作截圖的用語定的
# （`ラウンド`／`見開き`），那是查證的成果，丟掉再寫一次只會重做一遍。
# 第 3 組全部抽完之後，這份清單歸零——任何新的「文案先寫好、程式還沒接上」都要
# 在這裡留名，不是留在某個沒人看得見的角落。
PENDING_EXTRACTION: set[str] = set()


def test_no_language_carries_a_key_nobody_uses():
    """沒人用的鍵不是無害的：它會讓譯者翻一堆用不到的字，也讓缺鍵檢查失去意義。"""
    used = _used_keys() | PENDING_EXTRACTION
    for lang in LANGS:
        unused = sorted(k for k in _catalogue_keys(lang) - used
                        if not k.startswith(DYNAMIC_NS + NOT_UI_TEXT))
        assert not unused, f"{lang} 有沒人使用的文本鍵：{unused}"


def test_the_pending_extraction_list_does_not_name_keys_that_are_already_wired():
    """清單只能變短。某個鍵已經接上了卻還留在清單裡，這條會提醒把它刪掉——

    否則清單會慢慢變成一張誰也不敢動的豁免表，而它存在的理由正好相反。
    """
    stale = sorted(PENDING_EXTRACTION & _used_keys())
    assert not stale, f"這些鍵已經接上了，請從 PENDING_EXTRACTION 移除：{stale}"


def test_the_three_languages_carry_exactly_the_same_keys():
    """三份目錄的鍵必須一致——某語言多一個鍵，代表另外兩個語言漏譯了它。"""
    sets = {lang: _catalogue_keys(lang) for lang in LANGS}
    base = sets["zh-TW"]
    for lang in ("ja", "en"):
        assert sets[lang] == base, (
            f"{lang} 與 zh-TW 的鍵不一致："
            f"多出 {sorted(sets[lang] - base)}；缺少 {sorted(base - sets[lang])}"
        )


# ---------- 卡片文字的回退鏈（任務 1.3）----------


def test_card_text_prefers_the_current_language():
    out = run_js("""
      I18n.setLang("zh-TW");
      return I18n.text({ "zh-TW": "巴歐", "en": "Baou" }, "バオウ", "01-002R");
    """)
    assert out == "巴歐"


def test_card_text_in_japanese_falls_through_to_the_authoritative_original():
    """日文不在譯文對照裡，所以查對照必然落空而退到 `ja`——這是設計，不是巧合。"""
    out = run_js("""
      I18n.setLang("ja");
      return I18n.text({ "zh-TW": "巴歐", "en": "Baou" }, "バオウ", "01-002R");
    """)
    assert out == "バオウ"


def test_card_text_falls_back_to_japanese_when_a_language_has_not_been_translated_yet():
    """英文卡表還沒建好時，英文介面顯示的是日文原文而不是空白。"""
    out = run_js("""
      I18n.setLang("en");
      return I18n.text({ "zh-TW": "巴歐" }, "バオウ", "01-002R");
    """)
    assert out == "バオウ"


def test_card_text_falls_back_to_the_card_number_when_there_is_no_text_at_all():
    out = run_js("""
      I18n.setLang("en");
      return [I18n.text(null, null, "01-002R"), I18n.text({}, "", "01-002R")];
    """)
    assert out == ["01-002R", "01-002R"]


def test_an_untranslated_card_is_not_recorded_as_a_missing_key():
    """某張卡還沒翻是進度問題不是錯誤；真正的缺漏由 pytest 逐張檢查，不是靠這個痕跡。"""
    out = run_js("""
      I18n.setLang("en");
      I18n.text({ "zh-TW": "巴歐" }, "バオウ", "01-002R");
      return I18n.missing();
    """)
    assert out == []


def test_every_block_kind_the_engine_can_report_has_a_name(lang_each=LANGS):
    """`block.*` 以 what 動態定址，掃不到字面值——改對著 app.js 認得的那份清單驗。

    兩個方向都要：引擎多一種封鎖而這裡沒文案，玩家會看到原始代號；
    文案留著而清單裡沒有，譯者在維護一段死掉的字。
    """
    import re
    src = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
    m = re.search(r'\[("(?:heal|heartDown|atkDown|atkChange)"(?:,\s*"[a-zA-Z]+")*)\]'
                  r'\.includes\(what\)', src)
    assert m, "找不到 blockText 認得的封鎖種類清單"
    kinds = set(re.findall(r'"([a-zA-Z]+)"', m.group(1)))
    for lang in lang_each:
        have = {k[len("block."):] for k in _catalogue_keys(lang) if k.startswith("block.")}
        assert have == kinds, f"{lang} 的 block 文案與程式認得的清單不一致：{have} vs {kinds}"


# ---------- 機制名在同一種語言裡只能有一種寫法（任務 8.6） ----------
#
# 会心（クリティカル）與回避是**自訂規則**的機制名（`data/house-rules.json`，design 決策 13），
# 而機制名同時出現在兩處：卡片的效果文，與對戰紀錄、提示氣泡、開始畫面那句自訂數值的說明。
# 兩處各自翻各自的，結果就是繁中介面上卡片寫「會心率+30%」、紀錄寫「会心！」——同一個機制
# 在同一個畫面上有兩種寫法。2026-12-25 由使用者拍板統一成卡片那一邊（會心／迴避）。
#
# 資料層與程式層不在這條的管轄範圍：`house-rules.json` 的鍵、引擎的識別字、`docs/` 的轉錄
# 都維持日文寫法，因為玩家看不到它們。這條只問玩家看得到的字。
MECHANIC_WORDS = {
    "会心": {"zh-TW": "會心", "ja": "会心", "en": "critical"},
    "回避": {"zh-TW": "迴避", "ja": "回避", "en": "evasion"},
}


# 玩家看得到的字＝**值**，不是鍵。鍵是英文識別字（`evasionZeroed`、`critZeroed`），
# 掃原始檔會把它們一起掃進來，於是每一種語言都「出現了 evasion」。
PLAYER_FACING_CARD_FIELDS = ("name", "effect", "name_ja", "effect_ja", "text_ja")


def _strings(node, *, keys: tuple[str, ...] | None = None) -> list[str]:
    """遞迴收字串值。`keys` 給定時只收那些欄位名下的字串（卡片資料裡還有 `notes`
    這種開發者註記，那不是玩家看得到的字）；底線開頭的鍵一律跳過（`_note` 同理）。"""
    if isinstance(node, str):
        return [node] if keys is None else []
    if isinstance(node, list):
        return [s for x in node for s in _strings(x, keys=keys)]
    if isinstance(node, dict):
        out = []
        for k, v in node.items():
            if k.startswith("_"):
                continue
            if keys is not None and isinstance(v, str):
                if k in keys:
                    out.append(v)
                continue
            out.extend(_strings(v, keys=keys))
        return out
    return []


def _player_facing_text(lang: str) -> dict[str, str]:
    """某語言下玩家看得到的字，分成「介面文字」與「卡片文字」兩疊。

    日文的卡片文字不是譯文而是資料本身（`data/cards.json` 的 `effect_ja`），所以那一疊
    從資料讀——正因為它是權威，它更該是那個被對齊的對象。
    """
    cat = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    out = {"介面文字": "\n".join(_strings(cat))}
    path = ROOT / ("data/cards.json" if lang == "ja" else f"data/cards.{lang}.json")
    if path.exists():
        cards = json.loads(path.read_text(encoding="utf-8"))
        out["卡片文字"] = "\n".join(_strings(cards, keys=PLAYER_FACING_CARD_FIELDS))
    return out


@pytest.mark.parametrize("lang", LANGS)
def test_a_mechanic_is_written_the_same_way_in_the_cards_and_in_the_interface(lang: str):
    """同一個機制在同一種語言的卡片文字與介面文字裡 SHALL 是同一個寫法。

    失敗方式很安靜：兩邊各自讀起來都通順，只有把卡片與紀錄並排看的人會覺得哪裡怪怪的，
    而那個人是玩的人，不是寫的人。
    """
    for ja_word, words in MECHANIC_WORDS.items():
        want = words[lang]
        wrong = {w for la, w in words.items() if la != lang} - {want}
        for layer, blob in _player_facing_text(lang).items():
            assert want in blob, (
                f"{lang} 的{layer}裡找不到「{want}」（{ja_word} 這個機制），"
                f"是不是改寫法時漏了一處")
            for other in sorted(wrong):
                assert other not in blob, (
                    f"{lang} 的{layer}裡出現了「{other}」——{ja_word} 在 {lang} 要寫成"
                    f"「{want}」。同一個機制兩種寫法，玩的人會以為是兩件事")


@pytest.mark.parametrize("lang", LANGS)
def test_the_engine_numbers_are_not_typed_into_the_interface_text(lang: str):
    """引擎說了算的數字 SHALL NOT 寫進介面文字（`rules-reference` 的同一條，推廣到文本目錄）。

    `start.lead` 原本三種語言各自寫著「10 回合」「最大10ラウンド」「up to 10 rounds」。
    那是同一個數字寫三次，而 `/api/meta` 的 `rule_numbers` 已經在報它——
    `applyStaticText()` 會把那組值餵給每一個 `data-t`，所以寫成佔位符就好。

    界線與 `tests/test_rules_page.py` 裡那條相同：只查值 >= 5 的數字。
    小數值在散文裡分不開（「兩張卡」的 2 和連號加成的 +2 是同一個字元）。
    底線開頭的鍵是寫給維護者的註解，不是玩家文字，略過。
    """
    import re

    from fastapi.testclient import TestClient

    from golden.api.app import app

    nums = TestClient(app).get("/api/meta").json()["rule_numbers"]
    watched = {k: v for k, v in nums.items() if v >= 5}
    data = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))

    def walk(obj, prefix=""):
        for k, v in obj.items():
            if k.startswith("_"):
                continue
            key = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                walk(v, key)
            elif isinstance(v, str):
                bare = re.sub(r"\{\w+\}", "", v)
                for name, value in watched.items():
                    assert not re.search(rf"(?<!\d){value}(?!\d)", bare), (
                        f"{lang} 的 {key} 把 {name} 的值 {value} 直接寫進了文字：{v[:60]}")

    walk(data)
