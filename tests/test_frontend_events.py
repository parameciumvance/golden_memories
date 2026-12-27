"""前端的對戰紀錄要認得引擎發出的每一種事件。

引擎的 `emit` 是演出的唯一來源（design 決策 9）。`frontend/app.js` 的 `step()` 用一個
switch 分派，不認得的 kind 會掉進 `default: break` ——**靜靜消失**。這一輪補完 28 張卡時
就撞到了：`heal_blocked`、`set_destroyed` 這些新事件打出去畫面上毫無反應，而且順手挖出
会心那一輪留下的同一種洞（`crit_zeroed`、`evasion_zeroed` 從來沒人接）。

所以這條測試盯的不是畫面好不好看，是「有沒有事件被無聲吞掉」。
刻意不演出的事件也要寫一個 `case`（附理由）才算數，不能靠掉進 default。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: 會 emit 事件的檔案——`emitted_kinds` 只看這兩個。
ENGINE_FILES = (ROOT / "src/golden/engine/engine.py",
                ROOT / "src/golden/engine/effects/__init__.py")
#: 判斷「死碼」時要看的字串來源：整個引擎套件，不只會 emit 的那兩個檔。
#: app.js 的 switch 不是只有事件分派一個——傷害推導的項目種類也是 switch，
#: 而那些種類（`card_atk` 等）產生在 deck.py。只掃會 emit 的檔，就會把它們誤判成
#: 「在等一個沒人發的事件」。
ENGINE_PACKAGE = sorted((ROOT / "src/golden/engine").rglob("*.py"))
APP_JS = ROOT / "frontend/app.js"

_EMIT = re.compile(r'emit\(\s*"([a-z_0-9]+)"')
_CASE = re.compile(r'case "([a-z_0-9]+)":')


def emitted_kinds() -> set[str]:
    return {m for f in ENGINE_FILES for m in _EMIT.findall(f.read_text(encoding="utf-8"))}


def handled_kinds() -> set[str]:
    return set(_CASE.findall(APP_JS.read_text(encoding="utf-8")))


def test_every_emitted_event_has_a_case_in_the_battle_log():
    missing = sorted(emitted_kinds() - handled_kinds())
    assert not missing, (
        "這些事件引擎會發、但 frontend/app.js 的 step() 沒有對應的 case，"
        "會掉進 default 被靜靜吞掉：\n  " + "\n  ".join(missing))


def test_the_battle_log_does_not_wait_for_events_that_never_come():
    """反過來也掃一遍：app.js 裡若有已經沒人發的 kind，那是改名或刪掉後留下的死碼。"""
    # switch 裡也有非事件的 case（別處的狀態分派、傷害推導的項目種類），故只比對
    # 「看起來像事件」的那些：事件 kind 一律是小寫加底線，且至少出現過一次在
    # 引擎套件裡的任何字串中。
    engine_text = "".join(f.read_text(encoding="utf-8") for f in ENGINE_PACKAGE)
    stale = sorted(k for k in handled_kinds() - emitted_kinds()
                   if "_" in k and f'"{k}"' not in engine_text)
    assert not stale, "app.js 還在等這些沒人發的事件：" + ", ".join(stale)
