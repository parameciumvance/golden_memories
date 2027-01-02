"""規則說明裡那張對戰畫面：每種語言拍一張，存成 frontend/img/battle-<lang>.webp。

為什麼是截圖而不是示意圖：規則頁要教的是「你等一下會看到什麼」。示意圖畫得再清楚，
玩家第一次進對戰時還是得自己把方框對應回畫面上的東西；截圖不必對應，它就是那個畫面。

為什麼每種語言各一張：畫面裡的字是畫面的一部分。標號的說明文字可以用 i18n 疊上去，
卡名、按鈕、紀錄欄裡的句子不行——日文玩家看一張中文截圖，等於沒教。

代價是它會過期：UI 改了，截圖不會跟著改，而且沒有測試抓得到「圖跟畫面長得不一樣」。
所以重拍必須是一道指令的事：

    GOLDEN_CHROME_LIBS=/tmp/chromelibs/root/usr/lib/x86_64-linux-gnu \
        .venv/bin/python tools/make_rules_figures.py

種子與回合數釘死在下面，重拍拍到的是同一場——否則每次重拍，標號指著的東西都在別處。
前置（瀏覽器、系統函式庫、中日文字型）見 tools/shot.py 開頭。
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "frontend" / "img"

# 標號的位置是按這一場算的（frontend/app.js 的 RULE_SCREEN_MARKS）。改這裡要一起改那裡。
# 打完第一回合，第二回合選牌時可同時看到空的 SET 格與已登錄的手。
SEED, ROUNDS = 7, 1
W, H = 1080, 800
LANGS = ("zh-TW", "ja", "en")
QUALITY = 82


def main() -> int:
    try:
        from PIL import Image
    except ImportError:
        print("需要 Pillow：.venv/bin/pip install pillow", file=sys.stderr)
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for lang in LANGS:
            raw = pathlib.Path(tmp) / f"{lang}.png"
            cmd = [sys.executable, str(ROOT / "tools" / "shot.py"), str(raw),
                   f"rounds={ROUNDS}", f"lang={lang}", f"seed={SEED}", f"w={W}", f"h={H}"]
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            if r.returncode != 0 or not raw.is_file():
                sys.stderr.write(r.stdout + r.stderr)
                return 1
            dst = OUT / f"battle-{lang}.webp"
            with Image.open(raw) as img:
                img.convert("RGB").save(dst, "WEBP", quality=QUALITY, method=6)
            print(f"{dst.relative_to(ROOT)}  {dst.stat().st_size // 1024} KiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
