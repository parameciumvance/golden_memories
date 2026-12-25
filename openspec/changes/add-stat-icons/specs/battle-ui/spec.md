## ADDED Requirements

### Requirement: 數值以圖示呈現

HP、心之力、攻擊力、盾與 SET 在卡片效果文與資訊列上 SHALL 以圖示呈現，而非以該數值的
名稱文字呈現（原作即如此：卡面效果文印的是圖示，資訊列亦然）。

圖示 SHALL 隨介面一併提供，SHALL NOT 取自卡圖——卡圖是另行提供的素材，未安裝時效果文
仍 SHALL 完整可讀。

哪些位置是圖示，SHALL 以卡面印刷為準。日文原文忠於卡面印刷（見 `card-content`），因此
同一張卡在三種語言下的圖示位置與數量 SHALL 相同。

#### Scenario: 效果文裡的數值以圖示呈現

- **WHEN** 玩家查看任一張效果文提到這五個數值的卡
- **THEN** 該數值 SHALL 以其圖示呈現，SHALL NOT 同時出現該數值的名稱文字

#### Scenario: 三種語言的圖示位置相同

- **WHEN** 同一張卡分別以繁體中文、日文、英文呈現
- **THEN** 三者效果文中的圖示種類與數量 SHALL 完全相同

#### Scenario: 不是數值的同形詞不被當成數值

- **WHEN** 效果文提到的是一個**包含**數值名稱的其他詞（如「会心率」「攻撃ダメージ」
  「先攻」「攻擊傷害」，或英文中作為動詞的 set）
- **THEN** 該詞 SHALL 原樣呈現為文字，SHALL NOT 被替換成圖示

#### Scenario: SET 在兩種位置的呈現不同

- **WHEN** 效果文以 SET 起頭宣告這是一張 SET 卡
- **THEN** SHALL 同時呈現 SET 圖示與 SET 字樣（卡面即如此）
- **AND WHEN** 效果文把 SET 當成一個東西來指涉（如「破壞對手的 SET」）
- **THEN** SHALL 只呈現 SET 圖示，SHALL NOT 呈現 SET 字樣

#### Scenario: 沒有卡圖時圖示仍在

- **WHEN** 執行環境未安裝卡圖
- **THEN** 效果文與資訊列的圖示 SHALL 照常呈現

#### Scenario: 圖示不改變任何固定高度區域

- **WHEN** 任一畫面在任一語言下呈現含圖示的文字
- **THEN** 各固定高度區域的高度 SHALL 與不含圖示時相同（見〈畫面佈局穩定〉），
  SHALL NOT 因圖示的尺寸或行高而被撐開

#### Scenario: 資訊列的盾與同列其他數值一致

- **WHEN** 玩家查看任一方的資訊列
- **THEN** 盾 SHALL 以圖示加數值呈現，與同列的 HP 與心之力採同一種呈現方式

### Requirement: 圖示可被辨識出代表什麼

每個數值圖示 SHALL 可被查出它代表哪個數值，而該說明 SHALL 以當前語言呈現。
圖示 SHALL NOT 是只有看得懂的人才看得懂的裝飾。

#### Scenario: 指向圖示可知其意

- **WHEN** 玩家把指標停在任一數值圖示上
- **THEN** SHALL 顯示該數值在當前語言的名稱

#### Scenario: 不以視覺呈現時仍讀得到

- **WHEN** 以不呈現圖形的方式讀取該段文字（如朗讀）
- **THEN** 圖示的位置 SHALL 讀出該數值在當前語言的名稱，SHALL NOT 讀成空白
