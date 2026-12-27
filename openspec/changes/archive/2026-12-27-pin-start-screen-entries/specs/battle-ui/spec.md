## ADDED Requirements

### Requirement: 開始畫面的入口分主次兩列

開始畫面的按鈕 SHALL 分成兩列：第一列是**現在就開打**的入口，第二列是**打之前的準備與學習**
（牌組相關的入口、教學對局、規則說明）。這個形狀 SHALL NOT 隨語言改變——按鈕的字長隨語言變，
全部平鋪成一列時會在某些語言下折行、在另一些語言下不折，開始畫面的高度就跟著語言碰運氣
（見〈畫面佈局穩定〉）。

教學對局與規則說明的入口 SHALL 相鄰：兩者同屬「我還不會，先學一下」，而牌組那幾顆屬於
「我已經會了，來調整」。

任一列 SHALL NOT 在寬視窗下折行，也 SHALL NOT 溢出容器。窄視窗下列內折行 SHALL 可接受，
溢出 SHALL NOT。

#### Scenario: 三種語言都是同一個形狀

- **WHEN** 玩家在寬視窗下以任一語言開啟開始畫面
- **THEN** 按鈕 SHALL 分成兩列，每列各自不折行也不溢出，且兩列的成員 SHALL 與其他語言相同

#### Scenario: 學習的兩個入口相鄰

- **WHEN** 玩家在開始畫面尋找教學或規則
- **THEN** 這兩個入口 SHALL 相鄰，SHALL NOT 被牌組相關的入口隔開

#### Scenario: 窄視窗折行但不溢出

- **WHEN** 玩家在窄視窗下開啟開始畫面
- **THEN** 列內 SHALL 可折行，但 SHALL NOT 溢出容器

## MODIFIED Requirements

### Requirement: 對手在介面上稱為 NPC

**單人對戰時**，玩家在介面上看到的對手 SHALL 稱為「NPC」，三語相同。這只是稱呼——對手的行為仍由 `ai-opponent` 定義，該能力 SHALL NOT 因此更名。

開始畫面上開啟對戰的入口 SHALL 同樣說得出對手是誰：單人與連線的入口並排時，兩者的措辭
SHALL 讓玩家看得出這是一組「跟誰打」的選擇。單人那個入口 SHALL 使用與對戰畫面相同的
「NPC」一詞，SHALL NOT 只說「開始」而不提對手。

**連線對戰時**對手是另一個人，SHALL NOT 稱為「NPC」：有暱稱時 SHALL 顯示其暱稱，沒有暱稱時 SHALL 顯示三語各自的預設稱呼（意為「對手」）。暱稱為玩家自填，介面 SHALL 以純文字呈現，SHALL NOT 使其中的內容影響版面或被當成標記解讀。

#### Scenario: 對戰中與結算都叫 NPC

- **WHEN** 玩家在單人對戰的對戰畫面或結算畫面看到對手的稱呼
- **THEN** SHALL 顯示「NPC」，SHALL NOT 顯示「AI」

#### Scenario: 開始畫面的兩個入口看得出差別

- **WHEN** 玩家在開始畫面看到單人與連線兩個開打的入口
- **THEN** 單人那個 SHALL 以「NPC」稱呼對手，SHALL NOT 只說「開始」；兩者的措辭 SHALL 彼此對應

#### Scenario: 切換語言不改變這個稱呼

- **WHEN** 玩家在單人對戰中切換語言
- **THEN** 對手的稱呼 SHALL 維持「NPC」

#### Scenario: 連線對戰顯示對手暱稱

- **WHEN** 連線對戰的對手設了暱稱
- **THEN** 對戰畫面與結算畫面 SHALL 以該暱稱稱呼對手，SHALL NOT 顯示「NPC」

#### Scenario: 對手沒設暱稱

- **WHEN** 連線對戰的對手沒有設暱稱
- **THEN** SHALL 顯示當前語言的預設稱呼，SHALL NOT 顯示「NPC」
