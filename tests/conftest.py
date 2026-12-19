"""測試共用設定。

**把会心／回避的機率釘成 0**：引擎的攻擊步驟會擲骰（見 engine._do_attack），觸發率來自
`data/house-rules.json`。那組數字是本專案自訂的，改它是預期中的事——但大部分測試斷言的是
精確傷害（盾擋多少、上限夾多少、排程的減攻有沒有生效），不該因為有人把会心率從 10 調到 15
就整批變紅。所以這裡預設讓每場對局拿 `rules.NO_CHANCE`，要測会心／回避的測試自己傳
`new_game(..., rules=...)` 蓋掉。

釘的是 `engine` 與 `state` 兩個模組裡的名字，不是 `rules.house_rules` 本身：兩邊都是
`from .rules import house_rules` 的 from-import，換掉來源模組的屬性對它們沒有作用。
"""

from __future__ import annotations

import pytest

from golden.engine import engine as engine_mod
from golden.engine import state as state_mod
from golden.engine.rules import NO_CHANCE


@pytest.fixture(autouse=True)
def no_chance_by_default(monkeypatch):
    monkeypatch.setattr(engine_mod, "house_rules", lambda: NO_CHANCE)
    monkeypatch.setattr(state_mod, "house_rules", lambda: NO_CHANCE)
