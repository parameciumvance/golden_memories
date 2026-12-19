#!/usr/bin/env python3
"""把轉錄好的卡片插入 data/cards.json，照卡號排序，且**不動既有內容**。

既有條目是人手排版的（effects 手工對齊）。用 json.dump 整檔重寫會產生數百行
無意義 diff，所以這裡只在文字層級找出插入點、塞進新的文字塊。

用法：python tools/addcards.py batch.json
batch.json 是一個卡片物件的陣列，欄位與 data/cards.json 相同。
重複卡號會拒絕執行，不覆蓋既有資料。
"""
from __future__ import annotations

import json
import pathlib
import sys

TARGET = pathlib.Path("data/cards.json")


def fmt(c: dict) -> str:
    """新卡的排版：一個 effect 一行，夠簡潔也夠讀。"""
    def j(v):
        return json.dumps(v, ensure_ascii=False)

    effs = ",\n".join("      " + j(e) for e in c.get("effects") or [])
    eff_block = "[]" if not (c.get("effects") or []) else "[\n" + effs + "\n    ]"
    out = (
        "{\n"
        f'    "number": {j(c["number"])}, "name_ja": {j(c["name_ja"])}, '
        f'"color": {j(c["color"])}, "atk": {c["atk"]},\n'
        f'    "rarity": {j(c["rarity"])}, "exclusive": {j(c["exclusive"])}, '
        f'"character": {j(c.get("character"))}, "attribute": {j(c.get("attribute"))},\n'
        f'    "effect_ja": {j(c["effect_ja"])},\n'
        f'    "effect_icon": {j(c.get("effect_icon"))},\n'
        f'    "effects": {eff_block},\n'
    )
    if c.get("unimplemented"):
        out += (f'    "page_lock": {j(c.get("page_lock"))},\n'
                f'    "unimplemented": {j(c["unimplemented"])},\n'
                f'    "notes": {j(c.get("notes"))}\n')
    else:
        out += f'    "page_lock": {j(c.get("page_lock"))}, "notes": {j(c.get("notes"))}\n'
    return out + "}"


def split_objects(text: str) -> list[tuple[str, str]]:
    """切出每個 top-level 物件的原文與卡號，順序保持。"""
    out: list[tuple[str, str]] = []
    depth = 0
    start = None
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                block = text[start:i + 1]
                out.append((json.loads(block)["number"], block))
    return out


def main(path_new: str) -> None:
    text = TARGET.read_text(encoding="utf-8")
    new = json.loads(pathlib.Path(path_new).read_text(encoding="utf-8"))
    existing = split_objects(text)
    have = {num for num, _ in existing}
    dup = sorted(c["number"] for c in new if c["number"] in have)
    if dup:
        sys.exit(f"已存在，拒絕覆蓋：{dup}")

    blocks = existing + [(c["number"], fmt(c)) for c in new]
    blocks.sort(key=lambda nb: nb[0])
    # 每塊都補回行首兩格：split_objects 是從 `{` 開始切的，縮排不在塊裡
    TARGET.write_text("[\n" + ",\n".join("  " + b for _, b in blocks) + "\n]\n", encoding="utf-8")
    assert len(json.loads(TARGET.read_text(encoding="utf-8"))) == len(blocks)
    print(f"added {len(new)}, total {len(blocks)}")


if __name__ == "__main__":
    main(sys.argv[1])
