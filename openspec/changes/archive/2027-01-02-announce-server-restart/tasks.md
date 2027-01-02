## 1. 伺服器：boot id

- [x] 1.1 `app.py` 加一個模組層級的 boot id（`secrets.token_hex(8)`，見 design 決策 2）
      （`BOOT_ID = secrets.token_hex(8)`）
- [x] 1.2 `/api/meta` 多回這個鍵
- [x] 1.3 測試：同一個行程內兩次查詢相同；兩個不同的 app 實例不同

## 2. 伺服器：關機前通知

- [x] 2.1 `rooms.py` 加一個「對所有房間的所有連線推一則關閉訊息」的函式，
      走既有的 `Conn.queue.put_nowait`，同步、不 await（見 design 決策 4）
      （`rooms.close_all(reason)`，房間**不刪**——隨行程一起消失，再 pop 一次是白工）
- [x] 2.2 `app.py` 加 lifespan，shutdown 段呼叫它，原因值與 `room_gone` 區分開
      （原因值 `server_restart`，與關房的 `room_gone` 分開）
- [x] 2.3 確認沒有任何房間連線時也不出錯
- [x] 2.4 測試：連著的連線在 lifespan 結束後，佇列裡有那一則帶原因的訊息

## 3. 前端：單人那一側

- [x] 3.1 開局成功時記下當時的 `META.boot_id`（見 design 決策 6）
      （`startMatch` 與 `startTutorial` 兩處）
- [x] 3.2 收到 `match_not_found` 時**重抓** `/api/meta` 比對（不讀快取的 `META`，決策 5）
- [x] 3.3 抓不到 meta 時退回原本的說法，不猜（決策 5）
- [x] 3.4 boot id 變了就顯示「伺服器更新過，這一局沒有保留」

## 4. 前端：連線對戰那一側

- [x] 4.1 `closed` 訊息多一個 reason 分支，顯示伺服器重啟而非一般斷線
      （`roomClosed()` 先判 `server_restart`，回開始畫面而非大廳——大廳第一件事就是去問牌桌，而伺服器正在消失）
- [x] 4.2 確認它沒有走進〈斷線重連〉的自動重連提示

## 5. 三語文案

- [x] 5.1 `i18n/zh-TW.json`、`ja.json`、`en.json` 各加兩句（單人重啟、線上重啟）
      （三語各 +2 鍵，既有 393 鍵一字未動）
- [x] 5.2 三語的鍵齊備（既有的三語一致性測試會抓，確認它真的涵蓋新鍵）
      （`test_the_three_languages_carry_exactly_the_same_keys` 與 `test_no_language_carries_a_key_nobody_uses` 兩條都涵蓋到，44 passed）

## 6. 測試

- [x] 6.1 boot id：同行程相同、不同實例不同
- [x] 6.2 關機通知：有連線時收得到、沒連線時不出錯
- [x] 6.3 404 `match_not_found` 的狀態碼與內容**沒有變**——〈過期與不存在無從分辨〉
      那條現有測試必須仍綠（反向確認我沒有動到它）
- [x] 6.4 前端：boot id 變了 → 重啟說法；沒變 → 原說法；meta 抓不到 → 原說法
      （`tests/test_restart_notice_ui.py` 4 條）
- [x] 6.5 反向回測 6.4：把比對拿掉，測試要紅
      （把比對換成 `false &&`，正確紅在「說的是 '找不到這局對戰'，預期重啟的說法」）

## 7. 驗收

- [x] 7.1 全套測試綠
      **1024 passed, 1 skipped, 0 failed**（1395 秒）。比上一輪多 13 條，就是 `test_restart_notice.py`（9）與 `test_restart_notice_ui.py`（4）
- [x] 7.2 `openspec validate --changes` 通過
- [x] 7.3 `TODO.md` §4 的那張表把「關機前說一句」標為已做
