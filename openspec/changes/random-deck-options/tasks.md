# 任務

測試指令：`source .venv/bin/activate; GOLDEN_CHROME_LIBS=/tmp/chromelibs/root/usr/lib/x86_64-linux-gnu python -m pytest -q`

## 1. 重複卡先補洞（獨立於隨機牌組，先做完先綠）

- [x] 1.1 `issues` 新增 `deck_duplicate_card`（具名值：`number`、`pages`——該卡出現的對頁序號清單）；驗收：`as_dict()` 帶得出卡號與對頁清單，不含任何語言的散文。`issues.issue()` 是自由工廠、沒有登錄表，所以「新增 code」等於在 `validate_deck` 用它；真正的守門人是 `test_i18n.py::test_every_reason_the_server_can_report_has_a_template`。值定為 `number`／`count`／`pages`（去重後排序）——同一對頁左右填同一張卡時 `pages` 只有一個值，少了 `count` 就說不清楚
- [x] 1.2 `validate_deck` 加重複卡檢查，同一對頁左右相同也算；驗收：先寫紅——12 對頁全填 `01-091L + 01-092R` 的牌組現在回傳 0 個錯誤，加檢查後回傳 1 條。先紅過：加檢查前那副牌組回傳 0 個錯誤
- [x] 1.3 三語文案：`deck_duplicate_card` 的呈現句；驗收：`test_i18n.py` 綠，三語各自講得出是哪張卡、哪幾對頁。陣列值（`pages`）由 `reasonText` 以既有的 `common.listSep` 接成一串——分隔符是語言的事，伺服器只給種類與值
- [x] 1.4 既有五副預設牌組回歸；驗收：`validate_deck` 對五副皆回傳空清單。由 `test_content.py` 既有的預設牌組驗證涵蓋，五副皆綠
- [x] 1.5 編輯器即時檢查會吃到這條（走的是同一個 `/api/deck/validate`）；驗收：編輯器中把同一張卡放進兩對頁，即時顯示該理由。編輯器問的就是 `/api/deck/validate`，不是另一套本機判斷，所以這條免費跟上；`test_api.py` 另加一條同時驗 validate 與 /api/new

## 2. 生成器（引擎，純函數）

- [x] 2.1 `deck.py` 新增「列出原生搭檔」的輔助：回傳全部 78 組，各自帶所屬角色（通用為 None）與指定頁面標記；驗收：總數 78、通用 33、五位角色各 9。`native_pairs()` 與 `page_is_buildable()`／`pair_owner()` 都放在 `deck.py`。**實測修正驗收數字**：78 組沒錯，但其中 **5 組左右不同色**（`01-101L`、`01-133L`、`01-138L`、`01-149L`、`01-155L` 開頭的那五組），永遠過不了 `page_color_mismatch`——五組全是通用的，所以能用的通用組是 **28** 而不是 33
- [x] 2.2 `generate_deck(character, rng)`：依 design 決策 3 取專用組（帶標記必進、無標記浮動，總數 6～9，不足 6 時有多少用多少），其餘以通用組補足，通用組的標記不得與已佔的標記衝突；驗收：單元測試斷言 12 對頁、全原生搭檔、24 張不重複、專用數在 6～9、帶標記的專用組全在。`deckgen.py`。政策常數寫成 `MIN_EXCLUSIVE = 6` 與 `MIN_GENERIC = 3` 兩個下限而不是一個範圍
- [x] 2.3 槽位配置：帶標記的頁放進 `required_index_for` 指定的槽，其餘自由洗進剩下的槽；驗收：生成 500 副，`validate_deck` 全數回傳空清單。500 副 × `validate_deck` 全數回傳空清單；測試裡改成五位角色各 60 副
- [x] 2.4 角色與兩側能力隨機：角色五選一，能力各自從該角色**已實作**的能力中取；驗收：生成 500 副，五位角色都出現過，且每副兩側各一個能力。500 副中五位角色的出現次數 95~105，分布平均
- [x] 2.5 吃 seed、不碰全域亂數：`generate_deck` 接受 `random.Random` 或 seed；驗收：同一個 seed 連呼叫兩次，角色、能力與 12 對頁完全相同；且呼叫前後 `random.getstate()` 不變。`_rng_of()` 吃 `Random` 或種子；另有測試斷言呼叫前後 `random.getstate()` 不變
- [x] 2.6 邊界：人為構造一個「可用專用組少於 6」的卡池，生成仍成功且不擲例外；驗收：專用取滿可用數，其餘通用補足。另外釘住一個更尖的邊界：剩下的兩組專用**共用同一個標記**時只算得上一組——這正是五位角色都停在 8 而不是 9 的原因

## 3. API

- [x] 3.1 `NewMatch` 的牌組欄位新增隨機來源（兩種：抽一副／組一副），雙方皆可用；驗收：schema 接受三種形式（名字／規格／隨機來源）且互斥。`RandomDeck{kind, decks, specs}`，`NewMatch` 加 `random_deck`／`opponent_random`；互斥由 `model_validator` 擋（422）
- [x] 3.2 「抽一副」吃前端送來的候選（預設以名字、自訂以完整規格），伺服器排除不合法的之後抽；驗收：候選中混入不合法的牌組，抽中的一定是合法的那些之一。`_random_deck()` 先把載不起來的候選跳過，再以 `validate_deck` 濾一遍，最後**排序後才抽**——送進來的順序不保證穩定，不排序的話同一份候選＋同一個種子會抽到不同副
- [x] 3.3 候選為空或全部不合法時以 400 拒絕，理由語言無關；驗收：兩種情形各有可辨識的 `code`，回應不含散文。`no_deck_to_pick_from`（值：`offered`），三語已補
- [x] 3.4 「組一副」完全由伺服器產生，請求不帶任何卡號；驗收：只送來源即可建立對局。只送 `{"kind": "build"}` 即可開局
- [x] 3.5 隨機來的牌組照樣跑 `validate_deck`；驗收：以 monkeypatch 讓生成器吐出一副不合法的牌組，API 回 400 而非建立對局。monkeypatch 讓 `generate_deck` 吐出 5 頁的牌組 → 400 `deck_illegal`
- [x] 3.6 `/api/new` 回應帶回請求方實際使用的完整牌組規格；對手那副維持既有的視角過濾；驗收：回應含己方規格，且不含對手的卡號。回應新增 `your_deck`；另有測試斷言回應的鍵只有 `match_id`／`snapshot`／`your_deck`，且己方卡號不出現在對手快照裡
- [x] 3.7 生成用的 seed 取自該局的 seed；驗收：同一個 match seed 重建兩次，己方牌組規格相同。`random.Random(f"deck:{seed}")`——組牌與對局分兩條流，組牌不消耗對局那條的狀態。**連線那三個入口刻意不吃客戶端種子**（spec〈建立房間〉），另有測試釘住

## 4. 前端：兩個來源

- [x] 4.1 `fillDeckSelects` 在清單頂端加兩個選項（`random:pick` / `random:build`）；你那側兩個都有，NPC 那側兩個都有；驗收：四個入口（單人、建房、加入、入座）的選單都看得到。`RANDOM_SOURCES` 表排在選單最前面。文案寫成字面呼叫而不是 `t(cond ? a : b)`——雙向掃描只認 `t("字面值")`，動態拼的鍵會被報成廢棄文案
- [x] 4.2 NPC 那側預設停在「隨機組一副」，取代現行的 `selectedIndex = 1`；驗收：初次進入開始畫面，NPC 選中的是它。**踩到一個真缺陷**：選單重畫後 `value` 會自動停在第一個選項（也就是「隨機挑一副」），那是真值，舊的 `if (!value)` 判斷不出「剛才選的那副已經不在了」。改成先清空再塞回去。你這側仍預設第一副預設牌組
- [x] 4.3 `deckBody` 認得隨機來源：`random:pick` 要帶候選清單（預設名字＋自訂規格），`random:build` 什麼都不帶；驗收：四個入口共用同一條，單元測試逐個入口斷言請求 body。**第二個真缺陷**：`matchBody` 對手那側沒走 `deckBody`，直接把 `random:build` 當牌組名送出去。補 `opponentBody()`——判斷只有一處，只是改欄位名。另外線上那三個入口走的是 `enterRoom`，`your_deck` 從那裡一併收
- [x] 4.4 「隨機挑一副」的候選排除不合法的自訂牌組（前端先濾一次，伺服器仍會再濾）；驗收：櫃子裡有不合法的自訂牌組時，它不在送出的候選中。`deckStatus` 存的是 Promise，同步讀不到，所以另記一份 `settledDeckStatus`；還沒問到答案的一律照送，讓伺服器去濾
- [x] 4.5 三語文案：兩個選項的名稱（zh-TW「隨機挑一副」／「隨機組一副」，ja「おまかせ（既成）」／「おまかせ（その場で構築）」，en「Random: an existing deck」／「Random: built on the spot」）；驗收：`test_i18n.py` 與 `test_no_prose_in_frontend.py` 綠。五個鍵：`deck.randomPick`／`randomBuild`／`randomPickWhy`／`randomBuildWhy`／`undecided`

## 5. 前端：未定狀態

- [x] 5.1 `syncDeckFaces` 在隨機來源時畫「？」而非某位角色的頭像；驗收：三語 × 三尺寸下該處不顯示任何角色名或 HP 數字。兩個虛線圓圈寫「?」，尺寸與真頭像完全相同；編輯鈕同時停用（隨機沒有哪一副可以當底）
- [x] 5.2 未定狀態不改變牌組那一列的高度與位置；驗收：在隨機來源與具體牌組之間切換，該列的 `getBoundingClientRect()` 完全相同。三語各量一次，在隨機與具體牌組之間來回切換，那一列的 `width/height/top/left` 四個值完全相同
- [x] 5.3 開局後資訊列照常顯示抽到的角色與 HP；驗收：以隨機來源開局，對戰畫面的頭像與 HP 與其他來源無異。開局後 `#battle` 裡 `.undecided` 為 0，四個頭像都有名字

## 6. 前端：打完存得下來

- [x] 6.1 結果畫面新增「存成我的牌組」，以該局己方的完整規格建立一副自訂牌組；驗收：按下後它出現在牌組一覽與牌組選擇中。`#save-deck-btn`。`rememberMyDeck()` 在四個入口各記一次；伺服器端另把 `your_deck` 加進建房／加入／入座三個回應——沒有它，線上用隨機牌組打完就找不回來了
- [x] 6.2 不限隨機來源——任何來源打完都能存；對手那副不提供；驗收：以預設牌組打完也存得下來，且畫面上沒有存對手牌組的入口。以預設牌組打完也給存；對手那副沒有入口
- [x] 6.3 存下來的是一副獨立的自訂牌組：可編輯、可複製、可刪除、隨既有匯出一起帶走；驗收：存完進編輯器改一個字再存，來源牌組不受影響。存下來的就是一副普通的自訂牌組，`deck-management` 既有的一覽／編輯／複製／刪除／匯出全部照舊
- [x] 6.4 連按兩次不會存出兩副一樣的；驗收：第二次按下時該按鈕已停用或明確指出已存過。連按兩次只存下一副；按鈕留著但停用並改字（消失會讓那排按鈕的寬度變動）
- [x] 6.5 三語文案（按鈕、存好之後的回饋、預設牌組名）；驗收：`test_i18n.py` 綠。`result.saveDeck`／`result.deckSaved`／`deck.savedName`

## 7. 驗收

- [x] 7.1 生成 2000 副跑 `validate_deck`，全數合法；統計專用組數量的分布落在 6～8（今天的卡池上限），五位角色都出現過。`test_deckgen.py::test_two_thousand_generated_decks_are_all_legal_and_varied`：2000 副全合法、專用組分布恰為 {6, 7, 8} 且每檔都 >300、五位角色每位 >250、2000 副無一重複。另加一條專門釘住「通用組永遠 ≥3」
- [x] 7.2 連開十局「隨機組一副」，十局的牌組規格不全相同；驗收：至少出現兩種不同的角色。`test_api.py::test_ten_matches_in_a_row_do_not_all_use_the_same_deck`：不指定 seed 連開十局，十副皆不同、至少兩種角色
- [x] 7.3 線上對戰四個入口各走一次隨機來源；驗收：建房、加入、入座、單人都開得了局。由 `test_online.py::test_all_three_online_entrances_take_a_random_source`（建房／加入／入座）與 `test_random_deck_ui.py::test_the_request_body_says_which_random_source_it_is`（四個入口共用的 `deckBody`／`opponentBody`）兩條涵蓋
- [x] 7.4 三語 × 三手機尺寸目視：開始畫面的「？」狀態、結果畫面的新按鈕都不出格；驗收：`test_phone_layout.py` 的橫向測試仍綠。九組（430×932／390×844／360×740 × zh-TW／ja／en）兩個畫面各量一次，`over` 為 `縱向/橫向` 溢出像素：

  ```
  430x932 zh-TW  開始 over=0/0    ?=2 ｜ 結果 over=0/0 鈕=[112,39] 切字=False
  430x932 ja     開始 over=0/0    ?=2 ｜ 結果 over=0/0 鈕=[138,39] 切字=False
  430x932 en     開始 over=0/0    ?=2 ｜ 結果 over=0/0 鈕=[141,37] 切字=False
  390x844 zh-TW  開始 over=0/0    ?=2 ｜ 結果 over=0/0 鈕=[112,39] 切字=False
  390x844 ja     開始 over=26/0   ?=2 ｜ 結果 over=0/0 鈕=[138,39] 切字=False
  390x844 en     開始 over=33/0   ?=2 ｜ 結果 over=0/0 鈕=[141,37] 切字=False
  360x740 zh-TW  開始 over=105/0  ?=2 ｜ 結果 over=0/0 鈕=[112,39] 切字=False
  360x740 ja     開始 over=123/0  ?=2 ｜ 結果 over=0/0 鈕=[138,39] 切字=False
  360x740 en     開始 over=184/0  ?=2 ｜ 結果 over=0/0 鈕=[141,37] 切字=False
  ```

  橫向溢出九組全為 0；兩個「？」頭像都在；存檔按鈕 112–141 × 37–39，三語都沒被切。
- [x] 7.4a 開始畫面在矮螢幕上的縱向溢出**是既有行為，與本次改動無關**。同尺寸同語言量了基準線，比較「選預設牌組」與「選隨機來源」：

  ```
  390x844 zh-TW  預設 over=  0 note高=20 列高=134 ｜ 隨機 over=  0 note高=20 列高=134
  390x844 ja     預設 over= 26 note高=20 列高=134 ｜ 隨機 over= 26 note高=20 列高=134
  390x844 en     預設 over= 33 note高=20 列高=130 ｜ 隨機 over= 33 note高=20 列高=130
  360x740 zh-TW  預設 over=105 note高=20 列高=134 ｜ 隨機 over=105 note高=20 列高=134
  360x740 ja     預設 over=123 note高=20 列高=134 ｜ 隨機 over=123 note高=20 列高=134
  360x740 en     預設 over=184 note高=20 列高=130 ｜ 隨機 over=184 note高=20 列高=130
  ```

  兩欄數字完全相同，`note` 高度固定 20px、列高固定 134／130——`.deck-note` 本來就是 `white-space: nowrap` 單行截斷，說明再長也不會把畫面撐高。繁中是最短的文案卻溢出 105px，可見與字串長度無關，是開始畫面本身在矮螢幕上就放不下。`fit-battle-on-phone` 要求的是**對戰畫面**不捲動，開始畫面的縱向捲動不在任何 spec 的要求範圍內。據實記錄，本 change 不修。
- [x] 7.5 全套測試綠。`916 passed, 1 skipped`（1133 秒），0 failed
