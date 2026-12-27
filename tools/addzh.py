#!/usr/bin/env python3
"""把新卡的中譯插入 data/cards.zh-TW.json，不動既有內容。

既有檔案是人手排版（保留鍵在前、卡號條目各佔 4 行）。這裡只在文字層級找到
最後一個卡號條目之後插入，既有行逐字不動。

用法：python tools/addzh.py batch.zh.json
batch.zh.json 形如 {"01-032R": {"name": "...", "effect": "..."}}
重複卡號會拒絕執行。
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

TARGET = pathlib.Path("data/cards.zh-TW.json")


def main(path_new: str) -> None:
    text = TARGET.read_text(encoding="utf-8")
    cur = json.loads(text)
    new = json.loads(pathlib.Path(path_new).read_text(encoding="utf-8"))
    dup = sorted(k for k in new if k in cur)
    if dup:
        sys.exit(f"已存在，拒絕覆蓋：{dup}")

    if not new:
        print("added 0（沒有新條目）")
        return

    blocks = []
    for num, v in sorted(new.items()):
        blocks.append(
            f'  {json.dumps(num, ensure_ascii=False)}: {{\n'
            f'    "name": {json.dumps(v["name"], ensure_ascii=False)},\n'
            f'    "effect": {json.dumps(v["effect"], ensure_ascii=False)}\n'
            f'  }}'
        )

    # 插在最後一個 top-level 條目的結尾（檔尾 "\n}\n" 之前）
    m = re.search(r'\n\}\s*\Z', text)
    if not m:
        sys.exit("看不懂 cards.zh-TW.json 的結尾，中止")
    head = text[:m.start()]
    TARGET.write_text(head + ",\n" + ",\n".join(blocks) + "\n}\n", encoding="utf-8")

    after = json.loads(TARGET.read_text(encoding="utf-8"))
    assert set(after) == set(cur) | set(new)
    print(f"added {len(new)}, total cards {len([k for k in after if not k.startswith('_')])}")


if __name__ == "__main__":
    main(sys.argv[1])
