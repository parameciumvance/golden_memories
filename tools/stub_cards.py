"""把卡圖替身鋪進資源目錄：CI 用，開發機不需要。

為什麼需要替身：卡圖不在 repo 裡（版權，見 .gitignore 與 openspec design 決策 6），但
**有沒有卡圖是兩種版面**——前端的 HAS_ART 為假時 `.art` 不加 `hasimg`，插圖區的
max-height 規則整條不生效，其下效果框吸到的剩餘高度也跟著變。CI 若照沒有卡圖的樣子量，
那 216 條介面測試是跑了，量的卻是玩家看不到的那個版面。

替身是一張我們自己畫的 370×535 純色圖（tools/stub-card.jpg，非原作素材），複製成 180 個
卡號檔名。原作卡圖 180 張全部是 370×535，而 `.artimg` 是 width:100%、高度取自原寸比例，
所以只要尺寸對得上，版面量值與真卡圖**完全相同**。

只用 stdlib：CI 依 requirements-dev.lock 安裝（--require-hashes），不該為了鋪替身多一個相依。

用法：
    python tools/stub_cards.py            # 鋪到 frontend/assets/cards/（已存在的檔案不動）
    python tools/stub_cards.py --force    # 連已存在的也覆蓋
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = pathlib.Path(__file__).resolve().parent / "stub-card.jpg"


def target_dir() -> pathlib.Path:
    """與 golden.paths.resolve_assets 同一套規則，但不匯入套件（tools/ 不該要求專案已安裝）。"""
    override = os.environ.get("GOLDEN_ASSETS_DIR")
    base = pathlib.Path(override) if override else ROOT / "frontend" / "assets"
    return base / "cards"


def main(argv: list[str]) -> int:
    force = "--force" in argv
    if not SOURCE.is_file():
        print(f"找不到替身來源：{SOURCE}", file=sys.stderr)
        return 1
    numbers = [c["number"] for c in json.loads((ROOT / "data" / "cards.json").read_text("utf-8"))]
    out = target_dir()
    out.mkdir(parents=True, exist_ok=True)
    made = kept = 0
    for number in numbers:
        # 檔名規則來自 api/views.py 的 `/assets/cards/{number}.jpg`，那裡寫死 .jpg。
        dst = out / f"{number}.jpg"
        if dst.exists() and not force:
            kept += 1          # 開發機上誤跑不會蓋掉真卡圖
            continue
        shutil.copyfile(SOURCE, dst)
        made += 1
    print(f"替身 {made} 張寫進 {out}（原有 {kept} 張保留不動）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
