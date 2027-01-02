"""宣告為完整的環境，真的什麼都不缺（browser-tests-in-ci）。

這個檔案守的是〈環境缺件時測試不靜默通過〉與〈介面測試在無人值守環境量到的版面與開發機
相同〉兩條需求裡、conftest 的「略過就紅」接不到的那一半：

* **缺件**：略過會紅，但「沒有卡圖」不會讓任何介面測試略過——它們照樣跑完，只是量到
  另一個版面（HAS_ART 為假時 `.art` 不加 `hasimg`）。所以缺件要有一條自己直接去看的測試。
* **字型**：缺中日文字型同樣不會紅。每個漢字都變成同一個 .notdef 方框，頁面照樣渲染、
  測試照樣跑完，量到的換行與高度卻是另一套。

字型那條在開發機上也會跑，不只 CI：開發機的字型是手動借來的（見 tools/shot.py 開頭），
哪天家目錄清乾淨了，這條要第一個說話。
"""

from __future__ import annotations

import asyncio
import importlib.util
import shutil
from pathlib import Path

import pytest

from conftest import REQUIRE_FULL_ENV

from golden.paths import resolve_assets

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("golden_shot", ROOT / "tools/shot.py")
shot = importlib.util.module_from_spec(_spec)
try:
    _spec.loader.exec_module(shot)
except Exception as exc:                                  # pragma: no cover - 環境問題
    shot, _why = None, f"（{exc}）"
else:
    _why = ""


@pytest.mark.allow_skip("沒宣告完整環境時本來就不該要求這些東西都在——這條測的是「宣告」本身")
@pytest.mark.skipif(not REQUIRE_FULL_ENV,
                    reason="只在 GOLDEN_REQUIRE_FULL_ENV 下檢查（開發機缺東西是常態）")
def test_a_full_environment_really_has_everything_the_interface_tests_need():
    """宣告為完整時，介面測試需要的東西 SHALL 一件不缺。

    逐件列出來而不是「跑跑看有沒有紅」：缺件的症狀各不相同——缺瀏覽器會略過（那個
    conftest 接得到），缺卡圖不會略過也不會紅，只是量錯。把條件寫成斷言，壞的時候
    訊息直接說缺了哪一件。
    """
    missing = []
    if shutil.which("node") is None:
        missing.append("node（前端模組的測試要用它跑）")
    if shot is None or not shot.CHROME.exists():
        missing.append(f"瀏覽器：{getattr(shot, 'CHROME', '載不進 tools/shot.py')}{_why}")
    art = resolve_assets()
    if not art.installed:
        missing.append(f"卡圖目錄 {art.dir / 'cards'}（CI 用 tools/stub_cards.py 鋪替身）")
    else:
        n = len(list((art.dir / "cards").glob("*.jpg")))
        if n < 180:
            missing.append(f"卡圖只有 {n} 張，應為 180（tools/stub_cards.py）")
    assert not missing, "宣告為完整的環境缺了：" + "；".join(missing)


@pytest.mark.slow
@pytest.mark.skipif(shot is None or not shot.CHROME.exists(),
                    reason=f"需要 headless Chrome（見 tools/shot.py 開頭）{_why}")
def test_chinese_and_japanese_glyphs_actually_render():
    """瀏覽器 SHALL 真的畫得出漢字，而不是畫一排方框。

    怎麼證：把兩串**字數相同、字形完全不同**的漢字分別畫進 canvas，取像素比對。
    字型在，兩張圖必然不同；字型不在，兩串都是同一個 .notdef 方框重複七次，兩張圖會
    **逐像素相同**。

    為什麼不量寬度：等寬正是漢字的常態，方框也等寬，量不出差別。
    為什麼不讀 `document.fonts`：它回報的是「字型檔有沒有載到」，不是「這些漢字有沒有字形」。
    兩串都用漢字（不摻假名）：只缺漢字時，一個假名就足以讓兩張圖不同，那會讓這條測試
    在真正出事時說沒事。

    用的字型取自 `document.body` 的實際 font-family——要證的是**版面量到的那一套字**
    有沒有字形，不是瀏覽器某處有沒有字型。
    """
    probe = r"""(() => {
      const fam = getComputedStyle(document.body).fontFamily;
      const draw = (s) => {
        const cv = document.createElement("canvas");
        cv.width = 320; cv.height = 56;
        const g = cv.getContext("2d");
        g.fillStyle = "#fff"; g.fillRect(0, 0, cv.width, cv.height);
        g.fillStyle = "#000"; g.font = "36px " + fam; g.textBaseline = "top";
        g.fillText(s, 2, 6);
        return g.getImageData(0, 0, cv.width, cv.height).data;
      };
      const a = draw("日本語文字表示"), b = draw("中文字型測試法");
      let same = a.length === b.length;
      for (let i = 0; same && i < a.length; i++) if (a[i] !== b[i]) same = false;
      const ink = (d) => { for (let i = 0; i < d.length; i += 4) if (d[i] < 200) return true;
                           return false; };
      return JSON.stringify({family: fam, same, inkA: ink(a), inkB: ink(b)});
    })()"""

    async def body(c):
        import json
        return json.loads(await c.js(probe))

    async def go():
        async with shot.open_app(900, 700, lang="zh-TW") as c:
            return await body(c)
    try:
        r = asyncio.run(go())
    except shot.BrowserUnavailable as exc:
        pytest.skip(f"這台機器跑不了瀏覽器：{exc}")

    assert r["inkA"] and r["inkB"], (
        f"兩串漢字有一串根本沒畫出來（font-family: {r['family']}）——"
        "連方框都沒有，這台機器的字型比缺 CJK 還糟")
    assert not r["same"], (
        f"兩串字形完全不同的漢字畫出來一模一樣（font-family: {r['family']}）："
        "這台機器沒有中日文字型，每個漢字都是同一個 .notdef 方框。"
        "介面測試不會因此變紅，但量到的換行與高度不是玩家看到的那一套。"
        "CI 請裝 fonts-noto-cjk；WSL 可借 Windows 的字型，見 tools/shot.py 開頭。")
