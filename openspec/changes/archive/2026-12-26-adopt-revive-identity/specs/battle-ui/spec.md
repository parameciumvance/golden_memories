## MODIFIED Requirements

### Requirement: 回到開始畫面的固定入口

介面 SHALL 在固定位置提供回到開始畫面的入口（左上角字標）。對戰尚未分出勝負時，離開 SHALL 先取得玩家確認——對局狀態只存在伺服器記憶體中，沒有「繼續上一局」，誤點一下就丟掉整局。不在對戰中時 SHALL 直接回到開始畫面。

#### Scenario: 對戰中離開要先確認

- **WHEN** 對戰尚未結束，玩家點擊字標
- **THEN** 介面 SHALL 先詢問，且在玩家確認之前 SHALL 停留在對戰畫面

#### Scenario: 不在對戰中就直接回去

- **WHEN** 玩家在牌組管理或編輯器中點擊字標
- **THEN** 介面 SHALL 直接回到開始畫面

## ADDED Requirements

### Requirement: 對手在介面上稱為 NPC

玩家在介面上看到的對手 SHALL 稱為「NPC」，三語相同。這只是稱呼——對手的行為仍由 `ai-opponent` 定義，該能力 SHALL NOT 因此更名。

#### Scenario: 對戰中與結算都叫 NPC

- **WHEN** 玩家在對戰畫面或結算畫面看到對手的稱呼
- **THEN** SHALL 顯示「NPC」，SHALL NOT 顯示「AI」

#### Scenario: 切換語言不改變這個稱呼

- **WHEN** 玩家切換語言
- **THEN** 對手的稱呼 SHALL 維持「NPC」
