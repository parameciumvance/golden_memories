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

import os

import pytest

from golden.engine import engine as engine_mod
from golden.engine import state as state_mod
from golden.engine.rules import NO_CHANCE


@pytest.fixture(autouse=True)
def no_chance_by_default(monkeypatch):
    monkeypatch.setattr(engine_mod, "house_rules", lambda: NO_CHANCE)
    monkeypatch.setattr(state_mod, "house_rules", lambda: NO_CHANCE)


#: 宣告「這個環境該有的東西都有」。CI 設它，開發機不設。
#: 設了之後，任何略過都算一次失敗——除非該條測試自己帶 allow_skip 宣告。
REQUIRE_FULL_ENV = os.environ.get("GOLDEN_REQUIRE_FULL_ENV", "") not in ("", "0", "false")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """完整環境裡，略過一律當成失敗。

    為什麼需要這條：瀏覽器測試是以「這台機器跑不了就略過」處理的，而**略過是綠的**。
    於是 CI 沒有瀏覽器這件事從 58 條長到 216 條都沒人發現，期間每一次 CI 都是綠燈。
    備妥瀏覽器只解決當下這一批；沒有這條，下一種環境相依會以同樣的方式、同樣無聲地再長一次。

    翻的是報告而不是改那 130 處 `pytest.skip`／`skipif`：要改 130 處的專案，下一個人就會
    忘記改第 131 處。預設是拒絕——新長出來的環境相依第一次就會說話。

    例外用 `@pytest.mark.allow_skip("為什麼這條的略過是對的")` 宣告在測試自己身上，
    不是在 conftest 裡列一份 nodeid 清單：清單離測試很遠、改名就失效，而且讀測試的人
    看不到自己正被豁免。
    """
    outcome = yield
    if not REQUIRE_FULL_ENV:
        return
    report = outcome.get_result()
    if not report.skipped or item.get_closest_marker("allow_skip") is not None:
        return
    # 略過理由：setup 階段的 skipif 與執行中的 pytest.skip 都落在 longrepr 的第三欄。
    why = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
    report.outcome = "failed"
    report.longrepr = (
        f"GOLDEN_REQUIRE_FULL_ENV 下不得略過：{why}\n"
        "這個環境宣告為完整，所以缺件是環境的問題，不是可以放過的事。"
        "若這條的略過與環境無關，請在測試上標 @pytest.mark.allow_skip(\"理由\")。"
    )
