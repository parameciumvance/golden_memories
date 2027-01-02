"""匯入牌組的結構檢查（`frontend/deck-import.js`）。

為什麼這支測試存在：匯入是這份前端唯一一條「外來資料」入口，原本卻完全不驗證——
`importDecks()` 只確認 character 存在且 pages 是陣列就直接寫進 localStorage，不合法的
牌組會安靜混進選單，要按下開始對戰才被伺服器擋下（見 add-deck-manager 的 proposal）。

為什麼能測到：`frontend/app.js` 一載入就綁 document 上的事件，node 載不動；但結構檢查
被抽成不碰 DOM 的純模組，node 載得動（design 決策 11）。

meta 取自真正的 `/api/meta`（TestClient，不必起伺服器），不手寫假資料——「卡號在不在
卡表裡」這種事只有真卡池答得出來。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from golden.api.app import app

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "frontend/deck-import.js"

# node 不是這個專案的相依，只是本機與 CI 的 ubuntu-latest 恰好都有。沒有就跳過。
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 才能執行前端模組")


@pytest.fixture(scope="module")
def meta() -> dict:
    return TestClient(app).get("/api/meta").json()


def check(specs: list, meta: dict) -> list[dict]:
    """把每一副 spec 餵給 node 執行的 checkDeckShape，回傳結果清單。"""
    script = f"""
      const {{ checkDeckShape }} = require({json.dumps(str(MODULE))});
      const [meta, specs] = JSON.parse(require("fs").readFileSync(0, "utf8"));
      console.log(JSON.stringify(specs.map((s) => checkDeckShape(s, meta))));
    """
    r = subprocess.run(["node", "-e", script], input=json.dumps([meta, specs]),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def good_spec(meta: dict) -> dict:
    """一副結構完整的牌組：全空格。規則上不合法（沒填滿），但形狀是對的——
    結構檢查刻意放行它：規則上合不合法由伺服器說了算，不在結構這一層擋（design 決策 5）。"""
    ch = meta["characters"][0]
    return {
        "id": "d-ok",
        "name": "形狀正確的空牌組",
        "character": ch["id"],
        "skills": [],
        "pages": [[None, None] for _ in range(meta["deck_pages"])],
    }


def test_a_well_shaped_deck_passes(meta):
    assert check([good_spec(meta)], meta) == [{"ok": True}]


def test_an_unfinished_deck_is_not_rejected_by_shape(meta):
    """半成品要帶得進來：匯入的嚴格程度不該超過本機儲存。"""
    spec = good_spec(meta)
    first = next(n for n in meta["cards"])
    spec["pages"][0][0] = first
    assert check([spec], meta)[0]["ok"] is True


@pytest.mark.parametrize("payload", [None, "不是物件", 7, [], [{"character": "gash"}]],
                         ids=["null", "字串", "數字", "空陣列", "陣列"])
def test_a_non_object_is_rejected(meta, payload):
    res = check([payload], meta)[0]
    assert res["ok"] is False and res["issue"]["code"] == "import_not_a_deck", res


@pytest.mark.parametrize("mutate, expect", [
    (lambda s, m: s.pop("character"), "import_no_character"),
    (lambda s, m: s.update(character="nobody"), "import_character_unknown"),
    (lambda s, m: s.update(name=7), "import_name_not_text"),
    (lambda s, m: s.update(id=7), "import_id_not_text"),
    (lambda s, m: s.update(pages="不是陣列"), "import_pages_not_array"),
    (lambda s, m: s["pages"].pop(), "import_wrong_page_count"),
    (lambda s, m: s["pages"].__setitem__(0, [None]), "import_page_not_a_pair"),
    (lambda s, m: s["pages"].__setitem__(0, [None, None, None]), "import_page_not_a_pair"),
    (lambda s, m: s["pages"][0].__setitem__(0, 123), "import_slot_not_a_number"),
    (lambda s, m: s["pages"][0].__setitem__(1, "99-999"), "import_card_unknown"),
    (lambda s, m: s.update(skills="不是陣列"), "import_skills_not_array"),
    (lambda s, m: s.update(skills=[123]), "import_skill_not_text"),
    (lambda s, m: s.update(skills=["這不是能力"]), "import_skill_not_on_character"),
], ids=["缺角色", "角色不存在", "名稱型別", "id型別", "pages型別",
        "對頁數不符", "對頁只有一格", "對頁三格", "卡號型別", "卡號不存在",
        "skills型別", "skills項目型別", "能力不屬於該角色"])
def test_bad_shapes_are_rejected_with_a_reason(meta, mutate, expect):
    """斷言理由的種類，不是它的措辭——措辭在呈現層，而且有三種語言。"""
    spec = good_spec(meta)
    mutate(spec, meta)
    res = check([spec], meta)[0]
    assert res["ok"] is False, f"這種壞法沒有被擋下：{spec!r}"
    assert res["issue"]["code"] == expect, f"理由種類不對：{res['issue']}"


@pytest.mark.allow_skip("略過與環境無關：取決於 data/characters.json 目前的內容")
def test_both_skills_on_one_side_is_rejected(meta):
    """每側至多一個能力。找一個同側有兩個已實作能力的角色；沒有就跳過。"""
    for ch in meta["characters"]:
        for side in ("mamodo", "partner"):
            names = [s["name_ja"] for s in ch["skills"] if s["side"] == side and s["implemented"]]
            if len(names) >= 2:
                spec = good_spec(meta)
                spec["character"] = ch["id"]
                spec["skills"] = names[:2]
                res = check([spec], meta)[0]
                assert res["ok"] is False, res
                assert res["issue"]["code"] == "import_two_skills_on_side", res
                assert res["issue"]["values"]["side"] == side, res
                return
    pytest.skip("沒有任何角色在同一側有兩個已實作的能力")


@pytest.mark.allow_skip("略過與環境無關：全部能力都實作完時就沒有可測的素材了")
def test_unimplemented_skill_is_rejected(meta):
    for ch in meta["characters"]:
        for sk in ch["skills"]:
            if not sk["implemented"]:
                spec = good_spec(meta)
                spec["character"] = ch["id"]
                spec["skills"] = [sk["name_ja"]]
                res = check([spec], meta)[0]
                assert res["ok"] is False, res
                assert res["issue"]["code"] == "import_skill_unimplemented", res
                return
    pytest.skip("目前所有能力都已實作")


@pytest.mark.allow_skip("略過與環境無關：取決於兩個角色的能力名稱有沒有重疊")
def test_skill_of_another_character_is_rejected(meta):
    """掛別人的能力要被擋下——這是換角色時最容易留下的髒資料。"""
    a, b = meta["characters"][0], meta["characters"][1]
    foreign = next((s["name_ja"] for s in b["skills"]
                    if not any(x["name_ja"] == s["name_ja"] for x in a["skills"])), None)
    if foreign is None:
        pytest.skip("兩個角色的能力名稱完全重疊")
    spec = good_spec(meta)
    spec["character"] = a["id"]
    spec["skills"] = [foreign]
    res = check([spec], meta)[0]
    assert res["ok"] is False, res
    assert res["issue"]["code"] == "import_skill_not_on_character", res
    assert res["issue"]["values"]["skill"] == foreign, res


def test_extra_fields_are_ignored(meta):
    spec = good_spec(meta)
    spec["好感度"] = 999
    assert check([spec], meta)[0]["ok"] is True


def same_deck(a: dict, b: dict) -> bool:
    script = f"""
      const {{ sameDeckContent }} = require({json.dumps(str(MODULE))});
      const [a, b] = JSON.parse(require("fs").readFileSync(0, "utf8"));
      console.log(JSON.stringify(sameDeckContent(a, b)));
    """
    r = subprocess.run(["node", "-e", script], input=json.dumps([a, b]),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_same_content_ignores_id_and_name(meta):
    """識別碼相撞時靠這個判斷「是不是備份還原」：改過 id 或名字仍算同一副。"""
    a = good_spec(meta)
    b = dict(a, id="另一個id", name="改過名字")
    assert same_deck(a, b) is True


def test_different_pages_are_different_decks(meta):
    a = good_spec(meta)
    b = json.loads(json.dumps(a))
    b["pages"][0][0] = next(n for n in meta["cards"])
    assert same_deck(a, b) is False


def test_different_character_or_skills_are_different_decks(meta):
    a = good_spec(meta)
    assert same_deck(a, dict(a, character=meta["characters"][1]["id"])) is False
    assert same_deck(a, dict(a, skills=["隨便一個"])) is False
