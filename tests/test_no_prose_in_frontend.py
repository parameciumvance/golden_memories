"""前端不自己寫死玩家看得見的中文。

這是 `test_no_prose_in_rules.py` 的前端版，理由一樣：
介面文字的唯一來源是 `frontend/i18n/*.json`，一旦有人把一句中文直接寫進
`app.js` 或 `index.html`，那句話在日文與英文介面就永遠換不掉——而且不會壞、
不會報錯、測試也不會紅，只是三種語言裡有一句始終說中文。這條就是那個會紅的地方。

抽取本身在 add-trilingual-ui 第 3 組；這支是讓它不會慢慢漏回去。

要例外時在那一行、或緊接在它上面的一行寫 `// i18n-exempt: <為什麼>`。清單不集中在這裡，
是因為集中式的豁免表最後都會變成沒人記得為什麼的一串行號。
"""
from __future__ import annotations

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

# 中日文字、全形標點。ASCII 不算——`SET`、`HP`、`R7` 這些在三種語言裡都一樣。
CJK = re.compile(r"[\u3000-\u303f\u3040-\u30ff\u4e00-\u9fff\uff00-\uffef]")
EXEMPT = re.compile(r"//\s*i18n-exempt:")

JS_FILES = ("frontend/app.js", "frontend/deck-import.js")


def _strip_comments(src: str) -> list[str]:
    """把註解塗白但保留行數與行內其餘內容，好指出是哪一行。"""
    src = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), src, flags=re.S)
    out = []
    for line in src.split("\n"):
        # 行註解：避開網址裡的 `//`（前面是 `:`）與字串裡的 `\/\/`
        out.append(re.sub(r'(^|[^:\\"])//[^\n]*', lambda m: m.group(1), line))
    return out


@pytest.mark.parametrize("rel", JS_FILES)
def test_no_player_facing_chinese_is_written_into_the_javascript(rel: str):
    raw = (ROOT / rel).read_text(encoding="utf-8").split("\n")
    stripped = _strip_comments("\n".join(raw))
    def exempt(i: int) -> bool:
        # 同一行寫得下就寫同一行；寫不下（長行、正則）就寫在緊接的上一行
        return bool(EXEMPT.search(raw[i]) or (i and EXEMPT.search(raw[i - 1])))

    bad = [f"{rel}:{i + 1}  {raw[i].strip()}"
           for i, line in enumerate(stripped)
           if CJK.search(line) and not exempt(i)]
    assert not bad, "這些中文要搬進 frontend/i18n/，或在行尾註明 i18n-exempt：\n" + "\n".join(bad)


def test_no_player_facing_chinese_is_written_into_the_html():
    raw = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    body = re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group(0)), raw, flags=re.S)
    bad = [f"index.html:{i + 1}  {line.strip()}"
           for i, line in enumerate(body.split("\n")) if CJK.search(line)]
    assert not bad, ("版面上的字要以 data-t 標鍵、文案放進 frontend/i18n/：\n" + "\n".join(bad))


def test_every_exemption_says_why():
    """`// i18n-exempt:` 後面必須真的寫出理由，不能只有標記。"""
    thin = []
    for rel in JS_FILES:
        for i, line in enumerate((ROOT / rel).read_text(encoding="utf-8").split("\n")):
            m = re.search(r"//\s*i18n-exempt:(.*)$", line)
            if m and len(m.group(1).strip()) < 6:
                thin.append(f"{rel}:{i + 1}")
    assert not thin, f"這些豁免沒說理由：{thin}"
