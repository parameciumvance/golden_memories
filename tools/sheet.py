#!/usr/bin/env python3
"""把指定卡號的卡圖並排拼成一張對照圖，供一次讀多張卡。

三張一批最順：文字仍清晰可讀，又比一張張開有效率得多。

用法：python tools/sheet.py 01-032R 01-033L 01-034R [-o 輸出路徑]
預設輸出 /tmp/sheet.png。卡圖取自 frontend/assets/cards/<卡號>.jpg。
"""
from __future__ import annotations

import argparse
import pathlib

from PIL import Image

CARDS = pathlib.Path("frontend/assets/cards")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("numbers", nargs="+")
    ap.add_argument("-o", "--out", default="/tmp/sheet.png")
    ap.add_argument("--height", type=int, default=620, help="每張卡縮放到的高度")
    args = ap.parse_args()

    ims = []
    for n in args.numbers:
        p = CARDS / f"{n}.jpg"
        if not p.exists():
            raise SystemExit(f"找不到卡圖：{p}")
        im = Image.open(p).convert("RGB")
        w = round(im.width * args.height / im.height)
        ims.append(im.resize((w, args.height), Image.LANCZOS))

    gap = 8
    sheet = Image.new("RGB", (sum(i.width for i in ims) + gap * (len(ims) - 1),
                              args.height), (0, 0, 0))
    x = 0
    for i in ims:
        sheet.paste(i, (x, 0))
        x += i.width + gap
    sheet.save(args.out)
    print(f"{args.out} {sheet.size}")


if __name__ == "__main__":
    main()
