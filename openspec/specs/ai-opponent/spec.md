# ai-opponent Specification

## Purpose

定義單人模式下 AI 對手的可觀察行為，使玩家能獨自跑完一場合法、不中斷的對戰。

## Requirements

### Requirement: AI 合法選頁

每回合 AI SHALL 從其可選回憶中選定一組合法頁面開牌，且 SHALL 在合理時間內完成，不得卡住對戰流程。

#### Scenario: AI 每回合完成選牌

- **WHEN** 輪到 AI 於某回合選擇回憶
- **THEN** AI SHALL 選出一組合法頁面並開牌，使回合得以繼續結算

### Requirement: AI 可玩完整場

AI SHALL 能依引擎規則參與全部結算（效果使用、攻擊、SET），使一場對戰能自然進行到 HP 歸零或第 10 回合結束。

#### Scenario: 對 AI 跑完整場

- **WHEN** 玩家與 AI 進行一場對戰
- **THEN** 對戰 SHALL 能在不需人為介入 AI 的情況下進行到明確的勝／負／平結果

### Requirement: AI 依引擎的實際數值決策

AI 評估候選回憶時所用的攻擊力 SHALL 是引擎在該頁被打出時實際採用的值，含角色能力對尚未打出頁面的長期加減。AI MUST NOT 另行以頁面的基礎攻擊力代替，以免其盤面認知與引擎不一致。

#### Scenario: 長期加減會進入 AI 的評估

- **WHEN** 某方的候選頁面受角色能力影響而使其打出時的攻擊力與基礎攻擊力不同
- **THEN** AI 的評估 SHALL 反映該差額

#### Scenario: 加成足以改變選擇時 AI 跟著改

- **WHEN** 一個原本最弱的候選頁面因加成而成為實際攻擊力最高者
- **THEN** AI SHALL 改選該頁

### Requirement: 非隨機的基本決策

AI 選牌 SHALL 不是純隨機：在可選項中 SHALL 依簡單啟發式（如本回合預期傷害、心之力門檻是否滿足）做出傾向性選擇，提供基本挑戰性。

#### Scenario: AI 偏好可發動效果的頁面

- **WHEN** AI 有多個合法頁面可選，其中之一的效果在當前心之力下可發動且有正面收益
- **THEN** AI SHALL 傾向選擇能發動有利效果的頁面，而非一律隨機
