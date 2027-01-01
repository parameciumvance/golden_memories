# 字標第三行改 RECALL

## 1. 字型子集

- [ ] 1.1 照 `frontend/fonts/README.md` 的指令重取子集，文字改為 `GASH GOLDEN MEMORIES RECALL`；驗收：`file` 認得是 woff2，且取回的 `unicode-range` 涵蓋 `C`、不再需要 `V`
- [ ] 1.2 覆蓋 `frontend/fonts/oswald-title.woff2`；驗收：檔案開頭仍是 `wOF2`，大小仍在 ~3KB 量級
- [ ] 1.3 更新 `frontend/fonts/README.md` 的字集說明與 `text=` 參數

## 2. 名稱與字標

- [ ] 2.1 `frontend/index.html`：`<title>` 改為 `Gash Golden Memories Recall`
- [ ] 2.2 `frontend/index.html`：兩處字標的第三行 `REVIVE` → `RECALL`（頂列小尺寸、開始畫面大尺寸）
- [ ] 2.3 `frontend/i18n/{zh-TW,ja,en}.json`：`app.title` 與 `start.title` 共 6 處
- [ ] 2.4 `frontend/style.css`：提到 `REVIVE` 的那行註解

## 3. 測試

- [ ] 3.1 `tests/test_site_identity.py` 的 `NAME` 常數改為 `Gash Golden Memories Recall`
- [ ] 3.2 新增一條：字型子集的涵蓋範圍蓋得住名稱的每一個字（`site-identity`〈字型子集蓋得住名稱的每一個字〉）。今天是靠人工比對字母才發現缺 `C`，下次改名的人不會比對——這條讓「忘了重取字型」從看不出來變成會紅

## 4. 驗收

- [ ] 4.1 三語目視：字標三行的字型一致，`C` 沒有掉回系統字體
- [ ] 4.2 頂列高度仍是 36px（`site-identity`〈小尺寸不換行〉；那個數字被對頁與候選卡寬的兩個常數包著）
- [ ] 4.3 全套測試綠
