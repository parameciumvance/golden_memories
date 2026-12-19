"""自訂規則數值（house rules）：原作查不到、由本專案定下的數字。

這個模組存在的理由就是「把編的數字跟還原的規則分開」。引擎其他地方的數值都有卡面或
教學圖當權威來源；只有会心（クリティカル）與回避沒有——停服後取不到觸發率與倍率，
全部教學圖都查過（見 `data/house-rules.json` 的 `_why`）。

照專案紀律「不臆測」的話，5 張卡與キャンチョメ「戦う覚悟」會永遠留空 effects。使用者
2026-12-19 選了折衷：**機制照做，數字集中在 `data/house-rules.json` 並明講是自訂的**。
所以這裡不給「看起來像原作」的預設值，而是要求資料檔明寫，讀進來只做範圍檢查。

單位：`*_rate_percent` 是百分點（10 = 10%），`*_damage_percent` 是百分比（150 = ×1.5）。
全部整數——引擎內部不用浮點，才保得住同 seed 同結果。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..paths import data_dir


class HouseRulesError(ValueError):
    """自訂規則數值不合法。"""


@dataclass(frozen=True)
class HouseRules:
    crit_base_rate_percent: int     # 没有任何加成時的会心率
    crit_damage_percent: int        # 会心時攻擊力放大到百分之幾（150 = ×1.5）
    evasion_base_rate_percent: int  # 没有任何加成時的回避率

    def crit_rate(self, mod: int, zeroed: bool) -> int:
        """本回合實際会心率。`zeroed`（「相手の会心率を0にする」）壓過一切加成。"""
        return 0 if zeroed else _clamp_rate(self.crit_base_rate_percent + mod)

    def evasion_rate(self, zeroed: bool) -> int:
        """本回合實際回避率。第 1 彈沒有任何卡「提高」回避率，故這裡還沒有 mod
        ——等真有卡要加再開欄位，不先放一個沒人寫的參數（見 TODO 1.3）。"""
        return 0 if zeroed else _clamp_rate(self.evasion_base_rate_percent)

    def crit_atk(self, atk: int) -> int:
        """会心時的攻擊力。整數運算：先乘後除，不經浮點。"""
        return atk * self.crit_damage_percent // 100


def _clamp_rate(v: int) -> int:
    return max(0, min(100, v))


_REQUIRED = ("crit_base_rate_percent", "crit_damage_percent", "evasion_base_rate_percent")


def load_house_rules(path: Path | None = None) -> HouseRules:
    path = path or (data_dir() / "house-rules.json")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise HouseRulesError("house-rules.json 必須是物件")
    missing = [k for k in _REQUIRED if k not in raw]
    if missing:
        raise HouseRulesError(f"house-rules.json 缺少欄位 {missing}")
    for k in _REQUIRED:
        # 刻意擋掉 bool：True 是 int 的子類，寫成 true 會被當成 1 而不報錯。
        if not isinstance(raw[k], int) or isinstance(raw[k], bool):
            raise HouseRulesError(f"house-rules.json 的 {k} 必須是整數，得到 {raw[k]!r}")
    for k in ("crit_base_rate_percent", "evasion_base_rate_percent"):
        if not 0 <= raw[k] <= 100:
            raise HouseRulesError(f"house-rules.json 的 {k} 是百分點，須落在 0〜100，得到 {raw[k]}")
    if raw["crit_damage_percent"] < 100:
        raise HouseRulesError(
            f"house-rules.json 的 crit_damage_percent 不得小於 100（会心不該比普通攻擊弱），"
            f"得到 {raw['crit_damage_percent']}")
    return HouseRules(**{k: raw[k] for k in _REQUIRED})


@lru_cache(maxsize=1)
def house_rules() -> HouseRules:
    return load_house_rules()


#: 全部關掉的一組：測試要精確斷言傷害時用，不想被機率擾動（見 tests/conftest.py）。
NO_CHANCE = HouseRules(crit_base_rate_percent=0, crit_damage_percent=150,
                       evasion_base_rate_percent=0)
