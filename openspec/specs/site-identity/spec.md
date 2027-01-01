# site-identity Specification

## Purpose

定義這個復刻對外呈現的身分：它叫什麼名字、那個名字長什麼樣子、在哪裡出現，以及它必須對玩家聲明的出處與免責。身分不隨語言改變，聲明則必須隨語言改變。

## Requirements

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

### Requirement: 徽章同時作為瀏覽器圖示

徽章 SHALL 同時作為瀏覽器分頁圖示。徽章 SHALL 以透明底呈現，使其落在任何底色上都只顯示圖形本身。

#### Scenario: 分頁上認得出來

- **WHEN** 分頁圖示在淺色或深色的分頁列上以 16 像素呈現
- **THEN** 徽章的外形 SHALL 仍可辨識，SHALL NOT 糊成一團色塊

#### Scenario: 不與既有圖示混淆

- **WHEN** 徽章與介面中既有的星形圖示（合計攻擊力）同時出現
- **THEN** 兩者 SHALL 可被分辨為不同的東西

### Requirement: 字標字型自架且附授權

字標所用的字型 SHALL 由本站自行提供，SHALL NOT 在玩家開啟頁面時向第三方請求。字型檔 SHALL 僅包含字標實際用到的字。其授權條款 SHALL 隨字型檔一起散佈。

#### Scenario: 開啟頁面不外連

- **WHEN** 玩家開啟任一畫面
- **THEN** 頁面 SHALL NOT 為取得字型而向本站以外的網域發出請求

#### Scenario: 字型缺失時仍讀得出名稱

- **WHEN** 字型檔因故無法載入
- **THEN** 名稱 SHALL 仍以替代字型顯示出可讀的文字

### Requirement: 開始畫面聲明這是非官方粉絲專案

開始畫面 SHALL 載明這是非官方粉絲專案、與原作者及 BANDAI 無關且未經授權、免費且不涉商業行為，並 SHALL 載明原作與卡片的權利歸屬，其中 SHALL 包含原作標題。聲明 SHALL 取自文本目錄，隨語言切換。

#### Scenario: 三種語言都看得到聲明

- **WHEN** 玩家以任一語言開啟開始畫面
- **THEN** SHALL 看到該語言的非官方聲明與權利歸屬

#### Scenario: 聲明不喧賓奪主

- **WHEN** 開始畫面呈現
- **THEN** 聲明 SHALL 位於主要操作之後，SHALL NOT 遮蔽或推擠選牌組與開始對戰的入口
