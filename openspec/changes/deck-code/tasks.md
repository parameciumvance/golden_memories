# 牌組碼

## 1. 引擎：編解碼

- [x] 1.1 新檔 `src/golden/engine/deckcode.py`。格式：`版本 4 bit + 角色 3 bit + 能力 2×2 bit + 12×(左 7 bit + 右 7 bit) + 容錯 8 bit` = 187 bit → base32 38 字元。實作為 `src/golden/engine/deckcode.py`，`TOTAL_BITS=187`、`CODE_LENGTH=38`
- [x] 1.2 卡號 ↔ 索引：左卡與右卡各自一張依卡號排序的表。索引穩定的前提是「新彈的卡號一律排在 01- 之後」——寫進註解，並由測試釘住今天的 88／92。`_tables()` 回傳左右兩表；穩定性的前提（新彈卡號字串排序必在 `01-` 之後）寫進 docstring
- [x] 1.3 Crockford base32 編解：輸出每 4 字元以 `-` 分隔；輸入忽略分隔、不分大小寫、`I`→`1`／`O`→`0` 自動校正。`normalize()` 去分隔（`-`／空白／`_`）、轉大寫、`I`/`L`→`1`、`O`→`0`、`U`→`V`
- [x] 1.4 容錯碼：8 bit，任何單一字元錯植皆可偵測。以窮舉測試驗證（每個位置 × 每個替代字元）。CRC-8/ATM。實測兩副牌組 × 38 位置 × 31 替代 = 2356 種單字元錯植，**漏掉 0**
- [x] 1.5 `encode_deck(deck) -> str`：輸入不合法時 raise，不產生碼。先跑 `validate_deck`，不合法時 raise `deck_code_deck_invalid` 並帶上全部違規項目
- [x] 1.6 `decode_deck(code, db=None) -> Deck`：五類失敗各自以 `issue(...)` 回報——格式、容錯、版本、卡片、牌組規則。八個 code：`bad_length`／`bad_characters`／`bad_padding`／`check_failed`／`unknown_version`／`unknown_character`／`unknown_skill`／`card_not_found`，外加 `deck_invalid`

## 2. 引擎測試

- [x] 2.1 往返：五副預設牌組、1000 副隨機組的牌，編了再解回得來。五副預設牌組逐一 `parametrize`，另加 1000 副隨機組的牌
- [x] 2.2 同一副牌組編兩次得到相同的碼
- [x] 2.3 只差名字的兩副牌組，碼相同。另加一條：解出來的牌組預設無名，要名字得自己給
- [x] 2.4 含非原生搭檔對頁的牌組也編得出、解得回。以「兩頁右卡對調」造出合法的非原生牌組（實測該牌組有 13 組可行的對調），不是 skip 帶過
- [x] 2.5 大小寫、分隔符、`I`/`O` 誤抄皆不影響解碼。六種抄寫失誤各一條：全小寫、去分隔、空白分隔、前後空白、`0→O`／`1→I`、`1→L`
- [x] 2.6 單字元錯植窮舉：38 個位置 × 31 個替代字元，全數被擋下。五副預設牌組各 38×31 = 1178 種，合計 5890 種，**漏掉 0**。另加一條專釘填充位元——少了那條檢查，最後一個字元的 7 種變形會解出同一副牌而容錯碼攔不住
- [x] 2.7 版本不認得、卡號不存在、效果未實作、牌組不合法——四類各自回報正確的 code。`bad_length`／`bad_characters`／`check_failed`／`unknown_version`／編碼拒絕不合法，另加一條「理由不含散文」
- [x] 2.8 碼長恰為 38 字元（含分隔符時 47）；釘住，格式改了要有人知道。碼長 38（含分隔符 47）、左 88／右 92 都在 7 bit 內、角色 ≤8、能力每側 ≤4——後三條是卡池長大時的警報器

## 3. API

- [x] 3.1 `POST /api/deck-code`：吃完整牌組規格，回短碼；不合法以 400 + 全部違規項目。`POST /api/deck-code`，`DeckSpec` 進、`{code}` 出
- [x] 3.2 `POST /api/deck-code/decode`：吃短碼，回牌組規格（形式與 `deck_spec` 輸入相同）；失敗以 400 + issue code。`POST /api/deck-code/decode`，`{code}` 進、`{deck}`（`_spec_view` 形式）出；`code` 以 `Field(max_length=256)` 先擋超長字串
- [x] 3.3 新 issue code 登錄到 `test_i18n.py` 的守門測試涵蓋範圍內。`_emitted_codes()` 的掃描 pattern 原本不含 `DeckCodeError`——正是它 docstring 警告過的那個洞。補上後立刻抓到 14 個缺文案的 code
- [x] 3.4 API 測試：往返、編碼拒絕不合法、解碼四類失敗、解出的規格直接拿去 `/api/new` 開得了局。8 條：往返、伺服器不命名、解出的規格直接開局、編碼拒絕不合法並列出全部理由、兩類讀不了的碼、抄錯一字被擋下、隨機組的牌交得出去、超長字串 422

## 4. 前端：結算畫面

- [x] 4.1 「複製牌組碼」按鈕，接在現有的 `#save-deck-btn` 之後。`#deck-code-btn`，碼的輸入框 `#deck-code-out` 按下去才出現——平時不佔高度，量過的結算版面不因此改變
- [x] 4.2 不要求先存起來——打完那副的規格已經在手上（`rememberMyDeck`）。走 `myDeckThisMatch`，與存檔鈕同一份規格
- [x] 4.3 複製成功的回饋；`navigator.clipboard` 不可用時退回選取文字。`copyText()`：`navigator.clipboard` 不存在或非 secure context 時退回「把文字選起來」（`user-select: all`），並換一句不同的提示

## 5. 前端：牌組編輯器

- [x] 5.1 「複製這副的碼」與「貼上碼取代這副」兩個入口。`#bd-code`／`#bd-paste` 兩顆，貼碼列 `#bd-codebar` 按下去才出現
- [x] 5.2 編不出碼時複製的入口 `disabled`——不留按了沒反應的死入口（`battle-ui`〈查無卡時不留死入口〉的同一條原則）。接在 `runValidate` 的三條分支上——碼編得出來的條件就是牌組合法，照同一個答案開關，不另外判斷
- [x] 5.3 貼上後換掉 `draft` 的 12 對頁、角色與兩側能力，重繪並重新驗證。解開了才動 `draft`；名字留著（碼裡沒有名字，清空等於替玩家做他沒要求的事）
- [x] 5.4 解碼失敗以當前語言說明理由，且不動到任何既有牌組。`errText` 擴充成認得 `{errors: [...]}` 列表形狀——一副牌可能同時犯好幾條，只說第一條等於叫玩家一條一條試

## 6. 前端：`#deckio` overlay

- [x] 6.1 單副短碼與整批 JSON 並存於同一個 overlay，各自看得出解的是什麼問題。`#io-code` 與 `#io-text` 並存，各自一段 `.sub` 說明解的是什麼問題
- [x] 6.2 貼碼成功後存成新的自訂牌組（識別碼相撞時照既有規則另給新 id）。成功後存成新的自訂牌組並刷新整批 JSON 的內容

## 7. i18n

- [x] 7.1 三語新文案：三處入口的按鈕、提示、成功與失敗回饋。三語各 18 條（result 5、builder 8、deckio 5）
- [x] 7.2 三語新 reason 模板：五類解碼失敗。三語各 14 條解碼失敗的理由
- [x] 7.3 `test_i18n.py` 雙向掃描綠——文案一律寫成字面 `t("key")`，不用三元運算式。`test_i18n.py` + `test_no_prose_in_frontend.py` 44 passed

## 8. 驗收

- [ ] 8.1 三語 × 三手機尺寸目視：三個入口的按鈕不出格、碼的輸入框不撐破版面
- [ ] 8.2 端到端：隨機組一副 → 打完 → 複製碼 → 在編輯器貼上 → 存起來 → 以該副開局
- [ ] 8.3 全套測試綠
