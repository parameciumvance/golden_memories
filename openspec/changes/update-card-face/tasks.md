## 1. 卡框粗細收斂為單一變數

- [x] 1.1 在 `:root` 新增 `--cbw`（卡框粗細，先設為現值 2px），並把 `.card` 的 `border` 改為吃它；驗收：`git grep -c -- '2px solid var(--c)' frontend/style.css` 為 0，且全套測試仍綠
- [x] 1.2 把五處 `(var(--cw) - 4px)` 改寫為 `calc(var(--cw) - 2 * var(--cbw))`——`.card .art.hasimg` 的 `max-height`、`#atk-opp`、`#atk-you`（含窄螢幕 media query 內的第二份）、`.cand-atk`；驗收：`git grep -c -- '--cw) - 4px' frontend/style.css` 為 0。**實作追加**：星芒縱向起點的 `6px`（`#atk-opp`／`#atk-you`）與 `8px`（`.cand-atk`）裡各還藏著一道卡片上邊框（原始碼註解已寫明），一併改為引用 `--cbw`，否則加粗後星芒仍會偏移
- [x] 1.3 在 `--cbw` 仍為 2px 的狀態下截圖，與改動前的畫面比對卡圖裁切點與合計攻擊力星芒位置；驗收：兩張圖在這兩處無可見差異（這一步是為了把「收斂常數」與「改變外觀」分開，確認 1.1–1.2 本身不改變任何畫面）

## 2. 金色卡框與稀有度外緣細線

- [x] 2.1 把 `--cbw` 改為 3px，`.card` 的邊框改為金屬漸層（`background-clip` 雙層背景，手法同既有的 `.card.legend`）；移除 `.card.sr` / `.card.r` / `.card.c` 的 `border-color` 與 `.card.legend` 的彩虹邊框；驗收：四種稀有度的卡框皆為金色且有明暗層次
- [x] 2.2 以 `box-shadow: 0 0 0 1px` 加上稀有度外緣細線（legend 先用單色，見 design 決策 4 的 (a)）；驗收：外緣線不佔版面——量 `.card` 的 `clientWidth` 與加線前相同
- [x] 2.3 跑 `tests/test_effect_text_wrap.py`，確認卡內少 2px 之後效果文的截斷行為；驗收：測試綠，且若有卡新進入截斷狀態，確認其淡出提示正常顯示
- [x] 2.4（可選）試拿掉 `.card` 的 `overflow: hidden`、改用 `::after` 於 `inset: -1px` 做 legend 的漸層外環；驗收：卡面底部圓角無露餡且插圖未溢出——任一條不成立就還原，維持 2.2 的單色做法。**結果：成立，已採用。** 插圖區補上由 `--crad`／`--cbw` 推導的上緣圓角；另把稀有度色收成 `--rare`，讓 `@keyframes flash` 的每一格都帶著外緣線（否則效果發動的 0.5 秒會把它整條蓋掉）

## 3. 候選選中態改色

- [x] 3.1 把 `.cand:hover` / `.cand:focus` / `.hand.busy .cand.picked` 的外框色與光暈由 `--gold` 改為 `--ink`；驗收：截候選區的圖，已選那組的外框與其中卡片的金框一眼可分

## 4. 卡面顯示屬性

- [x] 4.1 `cardEl()` 的 `.meta` 由兩格改為三格，中間格填屬性（以 `tx(c.attribute, c.attribute_ja)` 取當前語言譯名）；屬性為空時不插入該元素；驗收：有屬性的卡看得到屬性，無屬性的卡的 `.meta` 仍只有兩個子元素
- [x] 4.2 釘死 `.card .meta` 的行高並加 `white-space: nowrap`（見 design 決策 2）；驗收：以瀏覽器量同一列中「守護」卡與無屬性卡的 `.meta` `clientHeight`，三語皆相同
- [x] 4.3 確認卡片詳情（右鍵）裡的屬性呈現未被這次改動影響；驗收：開啟任一張有屬性的卡的詳情，屬性仍如常顯示

## 5. 規則說明

- [x] 5.1 `RULE_CARD_PARTS` 加入屬性所在的選擇器，三語 `icons` 章節的 `cardface` `parts` 各加一條對應說明；驗收：`tests/` 中「標號數量等於說明條數」的測試綠
- [x] 5.2 三語規則說明加入屬性的機制說明（發動條件與角色能力的加成範圍，不列屬性清單——見 design 決策 6）；驗收：`tests/test_i18n.py` 與規則說明三語結構一致的測試綠
- [x] 5.3 重拍 `frontend/img/battle-{zh-TW,ja,en}.webp` 三張對戰畫面截圖；驗收：三張圖中的卡框為新的金框，且規則說明中疊加的標號仍落在正確位置

## 6. 測試與驗收

- [x] 6.1 新增卡面屬性的驗收測試：有屬性顯示、無屬性不佔位、三語譯名正確、切換語言即時更新；驗收：新測試綠
- [x] 6.2 新增卡框的驗收測試：四種稀有度的卡框同色、外緣線不佔版面、`--cbw` 改變時卡圖裁切點與星芒隨之調整；驗收：新測試綠
- [ ] 6.3 跑全套 `GOLDEN_CHROME_LIBS=... python -m pytest -q`；驗收：通過數不低於改動前（改動前為 766 passed, 1 skipped），無新增 skip
- [ ] 6.4 三語 × 寬窄（1440／780／430）共 6 組截圖目視驗收：卡號列不折行不溢出、卡框與候選選中態可區分、場上與候選的合計攻擊力未錯位
