## 1. 基線

- [x] 1.1 記下改動前寬螢幕上 `.fieldaux` 所佔的高度，作為〈畫面佈局穩定〉的比對基準
      寬螢幕 1440x1000：`.fieldaux` 84x84.5、`.skip` 77x26、`.field` 602x715
- [x] 1.2 記下 `.roundinfo` / `.skip` / `.logbtn` 三者現有的內距與字級
      （`5px 10px` / `4px 14px` / `4px 10px`；改背景不改內距，見 design 決策 2）

## 2. 操作入口上不透明底

- [x] 2.1 `.skip` 與 `.logbtn` 改用 `.roundinfo` 那塊底板：
      `linear-gradient(180deg,#4a3614,#231906)` ＋ `1px solid var(--gold2)`
      實色寫在漸層後面（`linear-gradient(...) #36270d`）：漸層是 background-image，
      單靠它時 `backgroundColor` 仍算透明——`.roundinfo` 先前就是這樣，一併補上
- [x] 2.2 `:hover` / `:focus` 在新底板上仍分得出來（原本靠邊框與字色轉 `--gold`）
- [x] 2.3 確認 `:focus-visible` 的焦點環沒有被底板吃掉——深底上那是唯一看得出鍵盤位置的東西
      **上底板帶出的副作用**：邊框本來是 `#4a3a1a`，焦點轉 `--gold` 是很大的跳動；
      改成 `--gold2` 底板後只剩一階，看不出來。補 `:focus-visible` 的環，寫法沿用
      `.log .logcard:focus-visible` 與 `button.setslot:focus-visible`
- [x] 2.4 內距與字級未動，`.fieldaux` 高度與 1.1 相同
      改動後重量：`.fieldaux` 84x84.5、`.skip` 77x26、`.field` 602x715，與 1.1 相同；
      寬螢幕截圖與改動前**位元組相同**

## 3. 文字選取白名單

- [x] 3.1 全域 `user-select: none` ＋ `-webkit-touch-callout: none`
- [x] 3.2 例外：卡片詳情的文字（效果文、日文原文）開放選取
- [x] 3.3 例外：規則說明的內文開放選取
- [x] 3.4 例外：對戰紀錄與傷害推導面板開放選取，並確認紀錄中的卡名仍點得開卡片詳情
      紀錄裡的卡名是按鈕，點擊是單擊不是長按，兩者不衝突（實測開得出卡片詳情）
- [x] 3.5 例外：`input` / `textarea` 開放選取與編輯
- [x] 3.6 例外：`.codebox` 維持 `user-select: all`（`deck-code` 要求單擊即全選）
- [x] 3.8 例外：`.roomcode code` 改 `user-select: all`
      **全套測試抓到的回歸**：`copyRoomCode()` 在拿不到剪貼簿時的退路是幫玩家把房號
      選起來，全域關閉後選到空字串（`test_online_ui.py` 紅在「房號既沒複製也沒被選起來」）。
      掃過 `getSelection` / `selectNodeContents` / `.select()`，另外兩處都是 `<input>`，
      已被白名單涵蓋
- [x] 3.7 `app.js` 中 `#you-page` 那段 `pointerdown` 的註解補一句：擋選取現在有全域規則
      與這裡的 `preventDefault` 兩層，這裡不拿掉的理由見 design 決策 4

## 4. 測試

- [x] 4.1 幾何測試：`#skip-btn`、`.logbtn` 與 `#atk-opp .burst-bolts` 的 rect **相交時**，
      斷言該鈕 `backgroundColor` 的 alpha > 0。不相交則通過——釘的是規則不是座標
      `tests/test_overlay_controls.py`，三種手機尺寸 ＋ 整列一致性，共 4 條
- [x] 4.2 反向回測 4.1：把底板拿掉，測試必須紅，且訊息指得出是哪一顆鈕
      把兩顆鈕的底板改回 `transparent`，正確紅在
      「430x932 的 #skip-btn 與合計攻擊力的閃電相交，卻沒有不透明底（backgroundColor rgba(0, 0, 0, 0)）」
- [x] 4.3 選取樣式測試：對戰畫面上的卡、資訊列、候選列 `userSelect === "none"`
- [x] 4.4 卡片詳情、規則說明、對戰紀錄各做一次真選取（`createRange()` ＋ `getSelection()`）並讀回字串
      對戰紀錄在直式手機上是收起來的面板，要先按 ≡ 展開——沒渲染的文字 `toString()` 讀不到
- [x] 4.5 長按手勢仍生效：候選長按開卡片詳情、中縫按住確定出牌
- [x] 4.6 輸入欄位仍可選取與編輯

## 5. 驗收

- [x] 5.1 390×844 重拍一張，放大確認兩顆鈕在閃電上讀得出來
      ≡ 現在是一塊不透明底板，閃電從它背後過；跳過鈕顯示時整列是三塊一致的底板
- [x] 5.2 寬螢幕重拍一張，確認底板沒有把那一列變重或變高
      寬螢幕截圖與改動前位元組相同（`.logbtn` 在寬螢幕是 display:none，`.skip` 此刻 invisible，
      `.roundinfo` 的實色被不透明漸層蓋著）
- [x] 5.3 檢查規則說明的三張 `battle-*.webp` 是否含跳過鈕；含則重產
      重產後三張圖的差異**只有版本字串**（`-53-g76f59ab` → `-55-g7f67146`），
      逐像素比對其餘最大通道差 7（webp 編碼雜訊）。改動在寬螢幕沒有視覺差異，
      重產只會讓三個二進位檔無謂地進 diff——已還原，不收這次的重產
- [x] 5.4 全套測試綠
      **1011 passed, 1 skipped, 0 failed**（1383 秒）。比上一輪多 10 條，就是兩個新檔；
      中途那輪紅的 `test_online_ui.py` 已隨 3.8 的修正轉綠
- [x] 5.5 `openspec validate --changes` 通過
