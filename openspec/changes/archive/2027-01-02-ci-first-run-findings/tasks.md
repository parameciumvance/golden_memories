## 1. 重現環境（本機，不進 repo）

- [x] 1.1 下載 `fonts-noto-cjk` 到 scratchpad 並做一份只含 Noto CJK ＋ DejaVu 的 `fonts.conf`（不裝進系統、不碰使用者借來的 Windows 字型）。
- [x] 1.2 確認兩條紅在「CI 字型 ＋ 完整 Chromium」下重現：大廳那條 spread 25（CI 是 30）、規則頁那條需要完整 Chromium 才紅。
- [x] 1.3 量出兩個機制：圖在視窗下方 2541px 且 `loading="lazy"`；`.tnum` 實得 56px、日文需 78px。

## 2. 規則頁那張圖

- [x] 2.1 `tests/test_rules_page.py` 的 `_await_figure_shots`：等之前先 `scrollIntoView()`，並在 docstring 記下「完整 Chrome 照 lazy 規則辦事、`chrome-headless-shell` 不照」這個差別。
- [x] 2.2 以完整 Chromium ＋ CI 字型跑 `tests/test_rules_page.py` 全檔，確認轉綠。
- [x] 2.3 以 `chrome-headless-shell` ＋ 開發機字型再跑一次，確認沒有因為捲動而壞掉別的斷言。

## 3. 大廳的桌號

- [x] 3.1 `frontend/style.css` 的 `.tablerow`：`grid-template-columns: 56px 1fr auto` → `minmax(56px, max-content) 1fr auto`，並寫明為什麼是 minmax 而不是 auto。
- [x] 3.2 量中文與英文的那一欄仍是 56px（版面一個像素都不變），日文長到 78px 且五列等寬。
- [x] 3.3 `tests/test_online_ui.py`：把「三語高度差 ≤ 8px」換成行數斷言（`Range.getClientRects()` 去重 `top`），並在 docstring 寫清楚為什麼不量高度。
- [x] 3.4 以兩種字型環境各跑一次那一條，確認都綠。
- [x] 3.5 確認這條新斷言真的抓得到折行：暫時把欄寬改回 `56px`，看它是否變紅，再改回來。

## 4. 全套與 CI

- [x] 4.1 開發機字型下跑全套嚴格模式，確認 CSS 那一行沒有碰到別的東西。（1026 passed, 1 skipped，1398 秒）
- [ ] 4.2 推 `dev`，看 CI 是否全綠。

## 5. 規格

- [x] 5.1 `deployment`：需求更名並改寫（字型／度量／瀏覽器三段）。
- [x] 5.2 `game-tables`〈固定牌桌與列表〉：補「桌號三語都一行、欄寬隨最長的桌號走」。
