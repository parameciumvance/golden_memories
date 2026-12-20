#!/usr/bin/env python3
"""把人工裁切的卡圖對齊成統一版面。

卡圖是從遊戲截圖手工裁出來的，原本 180 張有 167 種尺寸，縮放與位置都不一致。
凡是要按比例指到卡面某處的東西——角色頭像的取景框（data/characters.json 的
`avatar.rect`）、蓋住卡圖攻擊力的覆蓋層（frontend/style.css 的 `.atkover`）——
都得逐張遷就，根本做不到。這支把每張裡的卡框找出來，裁成同一個標準框，
之後一組比例就能通用。

2026-12-20 起，雲端同步夾裡的原檔已經就地整理過：外圍留了一圈等比例的邊（含卡框下方的
卡號與稀有度），而且左右邊距是**鏡像**的——L 頁窄左寬右、R 頁寬左窄右。會這樣是因為
卡號是遊戲 UI 畫在螢幕上的、不屬於卡面：見開き左右頁的卡框鏡像擺放，卡號卻一律在各半邊
右下，所以卡號相對卡框的位置天生 L≠R（實測差 0.0192 卡框高，約 10px）。把差額平分進
左右邊距，卡號就對齊了，總寬也不變；代價是卡框在圖中的水平位置改成 L/R 各偏一邊。
對這支來說來源的性質沒變——照樣是「帶邊的截圖」，照樣裁到卡框。

    python tools/align_cards.py --margins 0.0054,0.020,0.0246,0.110  # 整理過的原檔：直接回推
    python tools/align_cards.py                 # 沒裁過的截圖：偵測卡框
    python tools/align_cards.py --check out.png # 不寫檔，產出偵測框的對照圖

只需 Pillow（專案已有）。

## 怎麼找到卡框

正面強攻（整張做模板比對、或四邊各自做峰值搜尋）實測都不穩：插圖每張都不同，
卡內也常有大片暗區與亮柱。可靠的只有兩件事，這支就只靠這兩件：

1. **上下緣**：卡身寬度內「每列明亮像素的比例」，卡內普遍過半、框外幾乎為零
   （框外是遊戲畫面的深色背景）。取比例超過 `BRIGHT_FRAC` 的最上與最下列。
2. **左右緣**：卡的長寬比是定值（同款遊戲、同種卡框），所以寬度由高度乘上
   `ASPECT` 得出，只剩水平位置一個未知數，用「左右兩側框條同時最亮」滑動求解。
   左右若也各自做峰值搜尋，180 張裡有 10 張會跑進卡內（L 卡壞在右側、
   R 卡壞在左側，那裡正好有亮柱）；把寬度鎖死就沒有這個失敗模式。

`ASPECT` 與 `OUT_W`/`OUT_H` 是從 180 張的偵測結果取中位數得來的。驗證方式是把
對齊後的 180 張疊成平均圖：邊框、角落頭像圈、名稱橫幅、效果框若都保持銳利，
就表示確實對齊了（糊掉代表沒有）。`--check` 會順便產出這張平均圖。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "assets" / "cards-raw"
OUT = ROOT / "frontend" / "assets" / "cards"

ASPECT = 0.692          # 卡框 寬/高
BRIGHT = 120            # 灰階「明亮」門檻
BRIGHT_FRAC = 0.5       # 一列裡明亮像素要佔多少才算在卡內
OUT_W, OUT_H = 370, 535 # 輸出尺寸（中位數：多數卡幾乎不必縮放）
JPEG_QUALITY = 92


def _smooth(v: list[float], k: int = 1) -> list[float]:
    n = len(v)
    return [sum(v[max(0, i - k):min(n, i + k + 1)]) / len(v[max(0, i - k):min(n, i + k + 1)])
            for i in range(n)]


def _row_means(im: Image.Image) -> list[float]:
    """每一列的平均值。用 resize 到寬度 1 來算，比逐像素快得多。"""
    return list(im.resize((1, im.height), Image.BOX).tobytes())


def _col_means(im: Image.Image) -> list[float]:
    return list(im.resize((im.width, 1), Image.BOX).tobytes())


def box_from_margins(im: Image.Image, m: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    """來源已經裁好、外圍留了已知比例的邊時，直接回推卡框，不偵測。

    為什麼要有這條路：偵測有 ±2px 的脾氣，而且**對已經裁過的圖答案會變**——上下緣靠
    「中段 60% 的欄裡明亮像素過半」判斷，裁掉邊界之後那 60% 落在卡面的不同位置。
    整理過的原檔卡框位置是算出來的，再偵測一次只會引進誤差（實測 180 張裡有 64 張
    位移到看得出來）。無法靠長寬比自動分辨兩種來源——原始截圖的長寬比與整理後的區間
    重疊（實測 0.6331、0.6406 落在 0.6371–0.6415 之內），所以只能由呼叫端明講。
    """
    W, H = im.size
    h = H / (1 + m[1] + m[3])
    left, top = round(m[0] * h), round(m[1] * h)
    return left, top, round(W - m[2] * h), top + round(h)


def page_margins(m: tuple[float, float, float, float], stem: str) -> tuple[float, float, float, float]:
    """把 L 頁的邊距換成這張卡該用的邊距：R 頁左右對調。

    整理過的原檔左右邊距是鏡像的（見模組說明），所以必須知道這張是左頁還是右頁。
    卡號尾碼就是頁別，沒有尾碼就無從判斷——那種檔不該走 `--margins` 這條路。
    """
    if stem.endswith("L"):
        return m
    if stem.endswith("R"):
        return (m[2], m[1], m[0], m[3])
    raise ValueError("檔名沒有 L/R 頁別尾碼，無法套用鏡像邊距")


def find_box(im: Image.Image) -> tuple[int, int, int, int]:
    """回傳卡框 (left, top, right, bottom)，right/bottom 為 exclusive。

    **不要用「整張的長寬比接近 ASPECT」當作「已經裁到卡框」的判準。** 試過，會誤判：
    603 張原始截圖裡有 17 張整張的長寬比就落在 0.692±0.005（最近的只差 0.0012），
    手工裁切本來就裁得很貼。來源一律當成沒裁過處理；這支的輸入本來就該是帶邊的截圖。
    """
    g = im.convert("L")
    W, H = g.size
    bright = g.point(lambda v: 255 if v > BRIGHT else 0)

    # 上下緣：取影像中段 60% 的欄來統計，避開左右可能混進來的鄰卡
    frac = _smooth([v / 255 for v in _row_means(bright.crop((int(W * .2), 0, int(W * .8), H)))])
    rows = [y for y, f in enumerate(frac) if f > BRIGHT_FRAC]
    if not rows:
        raise ValueError("找不到卡的上下緣")
    top, bot = rows[0], rows[-1] + 1

    # 左右緣：寬度鎖死，滑動找兩側框條同時最亮處
    w = round((bot - top) * ASPECT)
    if w > W:
        raise ValueError(f"推算出的卡寬 {w} 超過影像寬 {W}")
    cols = _smooth(_col_means(g.crop((0, top, W, bot))), 2)
    bw = max(3, int(w * 0.025))
    pre = [0.0]
    for c in cols:
        pre.append(pre[-1] + c)
    def band(a: int, b: int) -> float:
        return (pre[b] - pre[a]) / (b - a)
    left = max(range(W - w + 1), key=lambda x: min(band(x, x + bw), band(x + w - bw, x + w)))
    return left, top, left + w, bot


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=SRC, help=f"來源目錄（預設 {SRC}）")
    ap.add_argument("--out", type=Path, default=OUT, help=f"輸出目錄（預設 {OUT}）")
    ap.add_argument("--check", type=Path, metavar="PNG",
                    help="不寫出卡圖，改產生對照圖：偵測框疊在原圖上，外加 180 張的平均圖")
    ap.add_argument("--margins", metavar="L,T,R,B",
                    help="來源已經裁好、外圍留著這些等比例的邊（以卡框高為單位，如 "
                         "0.0054,0.020,0.0246,0.110）：直接回推卡框，不偵測。給的是 **L 頁** "
                         "的邊距，R 頁自動左右對調（整理過的原檔左右邊距是鏡像的，見模組說明）。"
                         "雲端那批整理過的原檔走這條；沒裁過的新截圖不要給這個參數")
    args = ap.parse_args()
    margins = None
    if args.margins:
        margins = tuple(float(x) for x in args.margins.split(","))
        if len(margins) != 4:
            print("--margins 要四個值：L,T,R,B", file=sys.stderr)
            return 1

    paths = sorted(args.src.glob("*.jpg"))
    if not paths:
        print(f"{args.src} 裡沒有 .jpg", file=sys.stderr)
        return 1

    acc = [0.0] * (OUT_W * OUT_H * 3)
    marked, failed = [], []
    if not args.check:
        args.out.mkdir(parents=True, exist_ok=True)

    for p in paths:
        im = Image.open(p).convert("RGB")
        try:
            box = box_from_margins(im, page_margins(margins, p.stem)) if margins else find_box(im)
        except ValueError as e:
            failed.append(f"{p.name}: {e}")
            continue
        card = im.crop(box).resize((OUT_W, OUT_H), Image.LANCZOS)
        if args.check:
            d = ImageDraw.Draw(im)
            d.rectangle([box[0], box[1], box[2] - 1, box[3] - 1], outline=(255, 0, 0), width=3)
            marked.append(im)
            for i, v in enumerate(card.tobytes()):
                acc[i] += v
        else:
            card.save(args.out / p.name, quality=JPEG_QUALITY)

    n = len(paths) - len(failed)
    if args.check:
        mean = Image.frombytes("RGB", (OUT_W, OUT_H), bytes(round(v / n) for v in acc))
        th = 300
        cells = [m.resize((round(m.width * th / m.height), th)) for m in marked]
        cw, cols = max(c.width for c in cells), 10
        rows = (len(cells) + cols - 1) // cols + 1
        sheet = Image.new("RGB", (cw * cols, th * rows), (20, 20, 20))
        sheet.paste(mean.resize((round(OUT_W * th / OUT_H), th)), (0, 0))
        for i, c in enumerate(cells):
            sheet.paste(c, ((i % cols) * cw, (i // cols + 1) * th))
        sheet.save(args.check)
        print(f"{n} 張：對照圖 {args.check}（左上角是平均圖）")
    else:
        print(f"{n} 張 → {args.out}（{OUT_W}x{OUT_H}）")
    for f in failed:
        print("  失敗 " + f, file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
