"""規則層對外回報「哪裡不對」的形式。

為什麼存在：這些回報會原封不動送到玩家眼前，而介面有三種語言
（見 add-trilingual-ui design 決策 4）。規則層知道「魔物側沒掛能力」這件事，
但不該知道它在繁中叫「魔物側」、在英文叫 Mamodo——那是呈現層的事。

所以這裡只有種類與具名值，沒有句子。組牌驗證（`deck.validate_deck`）、
組不出牌組（`deck.DeckError`）、非法指令（`engine.IllegalCommand`）共用這一套。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Issue:
    """一條問題：種類，加上說明它所需的具名值。"""

    code: str
    values: dict[str, object]

    def __str__(self) -> str:
        """除錯用。刻意不組成人話——它一旦讀起來像句子，就會有人把它直接顯示給玩家。"""
        args = ", ".join(f"{k}={v!r}" for k, v in self.values.items())
        return f"{self.code}({args})"

    def as_dict(self) -> dict[str, object]:
        """送上線的形式。`values` 不攤平進頂層，避免某個值剛好叫 `code` 時撞名。"""
        return {"code": self.code, "values": dict(self.values)}


def issue(code: str, **values: object) -> Issue:
    return Issue(code=code, values=dict(values))


class RuleError(ValueError):
    """帶 `Issue` 的例外。

    規則層丟出來的例外同樣會被呈現給玩家（API 會把它當成一條理由回報），
    所以 `str(e)` 不再是可顯示的內容，`.issue` 才是。
    """

    def __init__(self, code: str, **values: object) -> None:
        self.issue = issue(code, **values)
        super().__init__(str(self.issue))
