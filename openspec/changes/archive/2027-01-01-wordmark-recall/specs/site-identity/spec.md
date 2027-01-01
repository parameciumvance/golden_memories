## MODIFIED Requirements

### Requirement: 名稱三語相同且不經翻譯

這個復刻的名稱 SHALL 是「Gash Golden Memories Recall」，在所有語言下完全相同。名稱 SHALL NOT 由文本目錄產生，SHALL NOT 隨語言切換而改變字形或用詞。

#### Scenario: 切換語言不改變名稱

- **WHEN** 玩家把語言從任一語言切到另一語言
- **THEN** 畫面上與瀏覽器分頁上的名稱 SHALL 維持不變

#### Scenario: 名稱有可讀的文字替代

- **WHEN** 輔助技術讀到字標
- **THEN** SHALL 取得一段當前語言的文字替代，說明這是什麼

### Requirement: 字標由徽章與三行名稱構成

字標 SHALL 由一個徽章與三行名稱（`GASH`／`GOLDEN MEMORIES`／`RECALL`）構成，三行 SHALL 沿同一條中線對齊。字標 SHALL 提供大小兩種尺寸：大尺寸用於開始畫面，小尺寸用於固定在左上角的入口。

三行 SHALL 以同一套字型呈現。自架的字型子集 SHALL 涵蓋名稱用到的每一個字——少一個字，那個字就會掉回系統字體，而字標是一塊東西，一個字形不一致就看得出來。

#### Scenario: 兩種尺寸同源

- **WHEN** 字標以大尺寸或小尺寸呈現
- **THEN** 兩者 SHALL 使用同一個徽章圖檔與同一組名稱文字，SHALL NOT 各自維護一份

#### Scenario: 小尺寸不換行

- **WHEN** 字標以小尺寸呈現在固定高度的頂列中
- **THEN** 三行名稱 SHALL 排成不超過該列高度的形式，SHALL NOT 把頂列撐高

#### Scenario: 字型子集蓋得住名稱的每一個字

- **WHEN** 檢視自架的字型子集
- **THEN** 名稱用到的每一個字 SHALL 在子集的涵蓋範圍內
