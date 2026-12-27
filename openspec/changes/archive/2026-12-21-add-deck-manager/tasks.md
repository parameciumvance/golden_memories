## 1. 匯入的結構驗證（先做，因為它是獨立的純邏輯）

- [x] 1.1 新增 `frontend/deck-import.js`：依 design 決策 5 第一層實作 `checkDeckShape(spec, meta)`，回傳 `{ok, reason}`；驗證方式為 `node --check frontend/deck-import.js` 通過
- [x] 1.2 新增 `tests/test_deck_import.py`：以 node 餵入壞掉的 payload（非物件、角色不存在、`pages` 長度不符、對頁不是長度 2 的陣列、卡號不在卡表中、`skills` 含該角色沒有的能力），驗證方式為 `pytest tests/test_deck_import.py` 通過且每種壞法都有對應的拒絕理由
- [x] 1.3 `frontend/index.html` 在 `app.js` 之前載入 `deck-import.js`，驗證方式為開始畫面仍正常渲染（`tools/shot.py out.png start=0`）

## 2. 重寫 importDecks

- [x] 2.1 改寫 `importDecks()`：逐副處理，結構不符者整副拒絕並記下索引與理由，不再 `continue` 跳過；驗證方式為 `node --check frontend/app.js` 通過
- [x] 2.2 實作識別碼相撞處理（design 決策 6）：內容相同則略過、不同則另給新 id，絕不覆蓋；驗證方式為在 headless 瀏覽器中匯出再匯入同一批，牌組數量不變
- [x] 2.3 匯入結果改為分類回報（成功／已存在／已改碼／被拒絕與理由），而非單一句「匯入了 N 副」；驗證方式為匯入一批混合好壞的資料後，`#io-msg` 同時出現這四類中實際發生的那幾類

## 3. 合法性與 HP 的共用快取

- [x] 3.1 新增 `deckStatus` 快取與 `deckStatusOf(id)`：預設牌組取自 `/api/meta`，自訂牌組懶載入 `POST /api/deck/validate`，請求失敗回傳可辨識的失敗狀態；驗證方式為 `node --check` 通過
- [x] 3.2 `putDeck()` / `dropDeck()` 使該 id 的快取失效；驗證方式為儲存一次編輯後，一覽上的 HP 與合法性反映新內容而非舊值
- [x] 3.3 開始畫面選到不合法的自訂牌組時停用開始鈕並寫出理由；驗證方式為在 headless 瀏覽器中選用一副半成品牌組，開始鈕為停用狀態且 `#start-hint` 有理由

## 4. 牌組管理畫面

- [x] 4.1 `frontend/index.html` 新增 `#decks` 區塊（第四個 `.screen`），開始畫面新增進入點；驗證方式為 `tools/shot.py start=0 'before=...'` 能拍到這個畫面
- [x] 4.2 實作清單渲染：預設與自訂並列，每列顯示名稱、角色頭像（用既有 `avatarStyle()`，不動 `avatarsHtml()`）、對頁數、HP、合法性；HP 與合法性未回來前先顯示佔位字元，列高固定
- [x] 4.3 實作「選用」：寫進 `#your-deck.value`，回到開始畫面時選中的是同一副；驗證方式為截圖加 `probe=` 取出 `#your-deck` 的值
- [x] 4.4 預設牌組標示為不可改動，且不提供刪除與改名；驗證方式為截圖中預設牌組那幾列沒有這兩個動作

## 5. 導覽、複製、刪除、改名

- [x] 5.1 `openBuilder(spec, from)` 收來源、`closeBuilder()` 依來源回 `#start` 或 `#decks`；驗證方式為兩條路徑各跑一次，`probe=` 確認離開後顯示的是正確的畫面
- [x] 5.2 `copyPreset()` 推廣為可從自訂牌組複製（改名以反映新職責），複本有自己的 id、來源不動；驗證方式為複製一副自訂牌組後兩副同時存在且內容獨立
- [x] 5.3 實作行內兩段式刪除（design 決策 7，不用 `confirm()`）：確認鍵與刪除鍵位置與顏色不同，點他處或切畫面即取消；驗證方式為截圖確認兩個狀態，且 `grep -c 'confirm(' frontend/app.js` 仍為 0
- [x] 5.4 刪除後開始畫面仍選中一副存在的牌組；驗證方式為刪掉正在選用的那副後 `probe=` 取出 `#your-deck.value` 指向存在的牌組
- [x] 5.5 實作就地改名（Enter／失焦存檔、Esc 取消）；驗證方式為改名後重開一覽，新名字仍在

## 6. 搬入口與驗收

- [x] 6.1 編輯器移除 `bd-delete` 與 `bd-io` 兩顆按鈕及其綁定，入口改到一覽；驗證方式為 `grep -n 'bd-delete\|bd-io' frontend/` 只剩一覽相關的程式碼，編輯器截圖中不再有這兩顆
- [x] 6.2 `fillDeckSelects()` 讓自訂牌組顯示的資訊與預設牌組一致（補上對頁數與 HP）；驗證方式為 `probe=` 取出下拉選項文字確認
- [x] 6.3 `frontend/style.css` 加上清單樣式，確認開始畫面在零副與十副自訂牌組下高度相同；驗證方式為兩種狀態各截一張圖，`probe=` 比對 `#start` 的 `offsetHeight`
- [x] 6.4 全套回歸：`pytest -q` 全綠、`node --check frontend/app.js frontend/deck-import.js` 通過、`openspec validate add-deck-manager --strict` 通過
- [x] 6.5 走一遍完整流程截圖（開始 → 一覽 → 編輯 → 回一覽 → 選用 → 開打），確認對戰畫面與既有版面一行未動
