## Why

`browser-tests-in-ci` 讓 CI 第一次真的跑那 216 條介面測試。第一次跑就紅了兩條
（`2 failed, 1020 passed, 5 skipped`，6m46s）。兩條都**不是** CI 設定沒弄好——新加的三個
步驟（Chrome、字型、卡圖替身）全過，也沒有任何一條偷偷略過。紅的是斷言本身，而且其中
一條一直蓋著一個真的缺陷。

逐條量過的結論：

**一、`test_rules_page.py::test_the_figures_render_with_every_mark_in_place`
——「等不到圖裡的對戰截圖載進來」**

量到的：規則頁那張截圖在視窗下方 **2541px**（視窗高 1000px），`img.loading = "lazy"`，
所以捲到它之前 `naturalWidth` 一直是 0；`scrollIntoView()` 之後 1.5 秒內變成 1080。

重現條件是**瀏覽器 binary**，不是字型、不是機器負載：用開發機原本的
`chrome-headless-shell` 跑是綠的，換成完整的 Chromium 就紅。`browser-tests-in-ci` 的
design 決策 3 說「兩種 binary 共用同一組參數」——參數確實一樣，**行為不一樣**：
完整 Chrome 照 lazy 規則辦事，`chrome-headless-shell` 不照。

這條測試一直在賭「圖會自己載進來」。賭贏了兩年，是因為開發機那支 binary 比較隨便。

**二、`test_online_ui.py::test_the_lobby_keeps_the_same_shape_in_all_three_languages`
——「三語的牌桌區高度差太多」**

那條斷言是 `max(高度) - min(高度) <= 8`，註解寫著「要擋的是某個語言多折了一行」。
量過之後發現它**兩頭都不對**：

| 環境 | zh-TW | ja | en | ja 的 `.tnum` 折行 |
|---|---|---|---|---|
| 開發機字型（msjh／meiryo） | 362 | 362 | 357 | **是**（每列 2 行） |
| CI 字型（Noto CJK） | 382 | 382 | 357 | **是**（每列 2 行） |

- **抓不到它要抓的東西**：日文的「1 番テーブル」在**兩個環境**都折成兩行，而高度差只有
  5px——`.tablerow` 是固定高度的 grid，文字在格子裡折行不會把容器撐高。這條測試一直綠著，
  它要擋的事一直在發生。
- **對無害的事開火**：CI 紅的那 30px（本機重現 25px）是 Noto CJK 與微軟正黑體的**行高差**，
  不是折行。換一套字型就會變的數字，不該拿來當斷言。

折行的原因量到了：`.tablerow` 的第一欄寫死 `56px`，日文那串需要 **78px**，而同一列的
`.twho` 佔著 686px——格子是被壓扁的，不是沒空間。

**三、`deployment` 那條需求的標題寫過頭了**

〈介面測試在無人值守環境量到的版面與開發機相同〉做不到，也不該要求：CI 裝的是
Noto CJK，開發機借的是 Windows 的微軟正黑體，行高本來就不同；要兩邊「相同」就得連字型
一起釘死，而那是另一件事（把介面字型打包成 webfont）。能做到而且真正有用的是：**兩邊都
有字形**（已做，字型自證那條），且**斷言不綁在某一台機器的字型度量上**。

## What Changes

- 規則頁那條測試：等圖之前先把圖捲進可視範圍，照玩家會做的事走，不再依賴某支 binary 對
  lazy 的寬容。
- 大廳那條測試：把「三語高度差 ≤ 8px」換成量**行數**——行數會因折行而變，不會因行高而變。
- `.tablerow` 第一欄 `56px` → `minmax(56px, max-content)`：中文與英文的版面一個像素都不變
  （它們要 43px，被 min 撐到 56px），日文不再折行。
- `deployment` 那條需求改寫成做得到的那一版，並補上「瀏覽器之間的差異不只在參數」這件事。

## Impact

- `tests/test_rules_page.py`、`tests/test_online_ui.py`（各一條斷言）
- `frontend/style.css` 一行（`.tablerow` 的 grid 欄寬）
- `openspec/specs/deployment/spec.md`（一條需求改寫並更名）、`openspec/specs/game-tables/spec.md`（新增一條）

不動：CI 設定、`tools/shot.py`、其餘 214 條介面測試。
