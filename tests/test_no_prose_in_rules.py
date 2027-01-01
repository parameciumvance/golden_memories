"""規則層不得產生面向玩家的句子（add-trilingual-ui 任務 2.4、design 決策 4）。

為什麼需要一支測試來守：寫一句中文錯誤訊息是最自然不過的事，而它會一路送到玩家眼前。
這個專案就這樣幹過兩次——`validate_deck` 原本回傳 12 句中文，`IllegalCommand` 回傳 4 句，
甚至為此在 `characters.py` 擺了一張 `SIDE_NAMES` 把 `mamodo` 譯成「魔物」。介面只有一種語言時
那是對的；有三種之後，規則層持有某一種語言的用字就是放錯層。

掃的是什麼：**會被呈現給玩家當成一條理由**的例外，也就是 `issues.RuleError` 的子類
（`DeckError`、`IllegalCommand`）與 `validate_deck` 的回報。

刻意不在此列的是資料／DSL 壞掉時丟的那些（`CardDataError`、`CharacterDataError`、
`HouseRulesError`，以及 effects 裡「未知 action 型別」這類 `ValueError`）。它們的觸發條件是
`data/` 的內容不對或 DSL 打錯字——壞的是 build 而不是玩家的操作，呈現層也不會把它們當理由顯示。
把它們一起禁掉只會逼人寫出比現在更難除錯的訊息，而且擋不住任何面向玩家的句子。

分界不是靠「看起來像不像給玩家看的」，而是靠型別：要讓某個錯誤被呈現給玩家，就得讓它是
`RuleError`，而 `RuleError` 只收 code 與具名值——這條路上沒有地方可以放句子。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1] / "src/golden/engine"

CJK = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")

# 會被呈現給玩家當成理由的例外：`issues.RuleError` 的子類。新增一個就加進來——
# 漏加的代價是它可以偷渡句子，所以下面另有一條測試確認這份清單沒有漏掉任何子類。
PLAYER_FACING = {"DeckError", "DeckCodeError", "IllegalCommand", "RuleError"}


def _raised_strings(path: Path) -> list[tuple[int, str, str]]:
    """找出 `raise SomeError("...")` 裡的字面字串。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
            continue
        func = node.exc.func
        name = getattr(func, "id", None) or getattr(func, "attr", "")
        if name not in PLAYER_FACING:
            continue
        for arg in list(node.exc.args) + [kw.value for kw in node.exc.keywords]:
            for sub in ast.walk(arg):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    out.append((sub.lineno, name, sub.value))
                elif isinstance(sub, ast.JoinedStr):       # f-string
                    out.append((sub.lineno, name, "<f-string>"))
    return out


@pytest.mark.parametrize("path", sorted(ENGINE.rglob("*.py")), ids=lambda p: p.name)
def test_rule_exceptions_carry_codes_not_sentences(path: Path):
    offenders = [
        (line, exc, text) for line, exc, text in _raised_strings(path)
        if CJK.search(text) or text == "<f-string>"
    ]
    assert not offenders, (
        f"{path.name} 的規則例外帶了人類語言的句子（或 f-string 插值組成的訊息）："
        f"{offenders}。改為 `code` 加具名值，成句交給呈現層（design 決策 4）。"
    )


def test_validate_deck_returns_codes_with_named_values():
    """正面確認：回報的是種類與值，不是句子。"""
    from golden.engine.deck import load_deck, validate_deck

    deck = load_deck("gash")
    deck.skills = ()                       # 兩側都沒掛 → 必然產生兩條理由
    errs = validate_deck(deck)
    assert errs, "刻意弄壞的牌組應該要有理由"
    for e in errs:
        assert e.code and not CJK.search(e.code), f"種類不該是中文：{e.code}"
        assert isinstance(e.values, dict)
        for v in e.values.values():
            if isinstance(v, str):
                assert not CJK.search(v) or v in _allowed_data_values(), (
                    f"具名值裡出現了人類語言的句子：{e}"
                )


def _allowed_data_values() -> set[str]:
    """具名值裡**可以**出現日文——角色名、能力名、卡名本來就是日文的遊戲資料。

    禁止的是句子，不是資料。這兩者的分界：資料是從 `data/` 讀出來的既有值，
    句子是在規則層現組的。
    """
    from golden.engine.cards import card_db
    from golden.engine.characters import all_characters

    names = {c.name_ja for c in card_db().values()}
    for ch in all_characters():
        names |= {ch.name_ja, ch.partner_ja} | {s.name_ja for s in ch.skills}
        names |= {s.unimplemented for s in ch.skills if s.unimplemented}
    names |= {c.unimplemented for c in card_db().values() if c.unimplemented}
    return {n for n in names if n}


def test_the_player_facing_list_covers_every_ruleerror_subclass():
    """上面那份清單是人工維護的，而漏掉一個子類就等於替它開了一條可以放句子的路。

    所以反過來確認一次：引擎裡每一個 `RuleError` 的子類都在清單裡。
    """
    import golden.engine.deck  # noqa: F401  （載入以註冊子類）
    import golden.engine.deckcode  # noqa: F401
    import golden.engine.engine  # noqa: F401
    from golden.engine.issues import RuleError

    def subclasses(cls):
        for sub in cls.__subclasses__():
            yield sub
            yield from subclasses(sub)

    found = {c.__name__ for c in subclasses(RuleError)} | {"RuleError"}
    assert found <= PLAYER_FACING, (
        f"這些 RuleError 子類不在 PLAYER_FACING 裡：{sorted(found - PLAYER_FACING)}"
    )


def test_the_engine_never_receives_a_display_name_for_a_player():
    """玩家名是內部標籤，不是給人讀的字。

    這條補的是本檔其餘檢查看不到的一個洞：它們掃的是 `raise`，而這句中文是當作
    *資料* 傳進引擎的（`new_game(..., names=("你", "AI"))`），一路存進 PlayerState、
    進快照、印在對戰畫面的資訊列上。日文與英文介面因此照樣寫著「你」。
    """
    import re

    src = (ENGINE.parent / "api/app.py").read_text(encoding="utf-8")
    for m in re.finditer(r"names\s*=\s*\(([^)]*)\)", src):
        assert not re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", m.group(1)), (
            f"引擎收到了人話當玩家名：{m.group(0)}")
