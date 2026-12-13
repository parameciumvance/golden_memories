"""Task 2.3：i18n 顯示文字覆蓋每張卡（僅供顯示，不作實作依據）。"""

from __future__ import annotations

import json

from golden.engine.cards import card_db
from golden.paths import data_dir


def test_zh_tw_covers_every_card():
    i18n = json.loads((data_dir() / "cards.zh-TW.json").read_text(encoding="utf-8"))
    for number in card_db():
        assert number in i18n, f"zh-TW 缺少 {number}"
        assert i18n[number].get("name") and i18n[number].get("effect")
