## RENAMED Requirements

- FROM: `### Requirement: 中文文本獨立於遊戲資料`
- TO: `### Requirement: 文本獨立於遊戲資料`

## MODIFIED Requirements

### Requirement: 文本獨立於遊戲資料

每一種非日文語言的文本 SHALL 存於該語言專屬的獨立檔（繁體中文為 `data/cards.zh-TW.json`、
英文為 `data/cards.en.json`），以卡號為 key，含該語言的卡名與效果全文；屬性、角色、能力等
跨卡共用的對應表 SHALL 放在底線開頭的保留鍵。各語言檔 SHALL 採相同形狀，使新增一種語言
不需改變讀取方式。

日文 SHALL NOT 有這樣的檔案：日文文本就是 `data/cards.json` 的 `name_ja`／`effect_ja` 與
`data/characters.json` 的 `text_ja`，為它另寫譯文檔 SHALL 被視為資料重複。

修改任一語言的文本檔 MUST NOT 改變 `data/cards.json` 的數值與效果 DSL，亦 MUST NOT 改變
任何對局結果。

#### Scenario: 校對翻譯不動邏輯

- **WHEN** 修改任一語言的卡名或效果文
- **THEN** 對局數值與結果 SHALL 完全不變，僅介面顯示文字更新

#### Scenario: 各語言檔形狀一致

- **WHEN** 比較繁體中文與英文的文本檔
- **THEN** 兩者 SHALL 以相同的鍵結構組織（卡號為 key、共用表置於底線鍵），使讀取方式一致

### Requirement: 效果文為日文原文的直譯

每一種語言的效果文 SHALL 是該卡 `effect_ja` 的直譯。翻譯 MUST NOT 依引擎實作改寫，
MUST NOT 加入日文沒有的條件、對象或結果，也 MUST NOT 省略日文有的條件與措辭。某卡的實作為
近似或尚未完整時，該差異 SHALL 記錄於該卡 `notes` 與 design，而非藉改寫譯文掩蓋。

一種語言的譯文 SHALL NOT 以另一種語言的譯文為依據——兩者皆 SHALL 直接譯自 `effect_ja`，
避免轉譯造成的偏移累積。

#### Scenario: 實作未完成不改寫譯文

- **WHEN** 某卡效果有一部分尚未實作
- **THEN** 其各語言效果文 SHALL 仍完整呈現日文原文的全部內容，實作差異 SHALL 另行記錄

#### Scenario: 不以譯文轉譯譯文

- **WHEN** 撰寫某卡的英文效果文
- **THEN** 其依據 SHALL 是該卡的 `effect_ja`，SHALL NOT 是該卡的中譯文

### Requirement: 譯名一致

在同一種語言內，同一個日文卡名 SHALL 只對應一種譯名。咒語（戰術）名與角色名 SHALL 沿用
姊妹專案 `../gash_card_battle` 同語言的既有譯名；該專案該語言沒有的名字才另訂。卡片的
`name_ja` SHALL 忠於該卡卡圖的印刷寫法，MUST NOT 為了與其他專案一致而改寫。

某個名字在某語言查無既有譯名時 SHALL NOT 以音譯充數而不加標示；該名字的來源與依據
SHALL 可被追溯。

#### Scenario: 一個日文名只有一種中譯

- **WHEN** 兩張卡的 `name_ja` 相同
- **THEN** 在同一種語言下其譯名 SHALL 相同

#### Scenario: 日文原名以卡圖為準

- **WHEN** 某名稱在姊妹專案寫作漢字、而本作卡圖印的是片假名
- **THEN** `name_ja` SHALL 依卡圖採片假名，各語言譯名則 SHALL 仍與姊妹專案一致

#### Scenario: 查無既有譯名時可追溯

- **WHEN** 某角色或咒語名在姊妹專案的該語言卡表中查無
- **THEN** 新訂的譯名 SHALL 連同其依據一併記錄，SHALL NOT 以未標示的音譯呈現為已查證

### Requirement: 角色譯名完備

角色表中的角色名、其搭檔名，以及卡片所標示的角色名，SHALL 在**每一種語言**的角色譯名表中
有明確對應；該表 SHALL 與屬性譯名表同置於該語言文本檔的保留鍵。對外呈現角色 SHALL 使用
當前語言的譯名；日文介面則 SHALL 使用角色表的日文原值。

每個角色能力 SHALL 於每一種非日文語言另有譯名與譯文，置於該語言文本檔的能力保留鍵；
譯文 SHALL 是日文原文的直譯，MUST NOT 依實作改寫，亦 MUST NOT 作為實作依據。

#### Scenario: 角色名都有中譯

- **WHEN** 介面需要以任一語言顯示任一角色或其搭檔
- **THEN** SHALL 有對應的該語言譯名可用，未列入譯名表 SHALL 被檢查出來

#### Scenario: 能力都有中譯

- **WHEN** 介面需要以任一語言顯示任一角色能力
- **THEN** SHALL 有對應的該語言能力名與效果文可用，未列入者 SHALL 被檢查出來

#### Scenario: 日文介面用原值不用譯名

- **WHEN** 玩家以日文介面查看任一角色
- **THEN** 呈現的 SHALL 是角色表的日文原值，SHALL NOT 是任何語言的譯名

### Requirement: 屬性譯名完備

卡池用到的每個日文屬性 SHALL 在**每一種非日文語言**的屬性譯名表中有明確對應，即使譯名與
日文字形相同也 SHALL 列出；對外呈現 SHALL 使用當前語言的譯名而非日文原值，使日文字形
不致出現在非日文介面。

#### Scenario: 日文字形不漏到介面

- **WHEN** 某卡屬性的日文字形與當前語言不同
- **THEN** 對外呈現 SHALL 為當前語言的字形（繁體中文介面將「格闘」呈現為「格鬥」；
  英文介面呈現為該屬性的英文名）

#### Scenario: 新屬性須先判斷

- **WHEN** 卡池新增一個尚未列入譯名表的屬性
- **THEN** 系統 SHALL 判定為資料不完備並回報，且 SHALL 指出是哪一種語言缺少該屬性

## ADDED Requirements

### Requirement: 英文文本完備

`data/cards.en.json` SHALL 涵蓋卡池中每一張卡的英文卡名與英文效果全文，以及角色、能力、
屬性的英文對照表。任一項缺漏 SHALL 被自動檢查判定為資料不完備。

英文角色名 SHALL 優先採用既有來源：`docs/skills-ja.md` 的三語對照表與姊妹專案
`../gash_card_battle` 的 `cards.en.json`；兩者皆無者才另訂，並 SHALL 標明是另訂的。

#### Scenario: 每張卡都有英文

- **WHEN** 檢查英文文本檔
- **THEN** 卡池中每一張卡 SHALL 有英文卡名與英文效果文，缺漏 SHALL 被逐張指出

#### Scenario: 英文角色名有來源

- **WHEN** 英文文本檔列出某角色名
- **THEN** 該名字 SHALL 來自既有來源，或 SHALL 被明確標示為本專案另訂
