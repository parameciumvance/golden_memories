# 日文介面用語的出處

`frontend/i18n/ja.json` 裡每個用語是哪裡來的。寫這份的理由是 add-trilingual-ui
design 決策 5：日文介面要用原作自己的說法，而不是把繁體中文回譯成日文。

**先講結論：原作的對戰畫面幾乎沒有文字。** `R1`、`先`、`後`、`SET`、`長押しで決定`
就差不多是全部了，其餘資訊都靠圖示（♥＝HP、💎＝心の力、⚡＝攻撃力、🛡＝盾）。
所以本作介面大部分的句子**不可能**有原作佐證——它們是本作自己要說的話。
這份表把「查得到的」和「自己編的」分開，免得日後有人把後者當成考據結果。

## 佐證來源

| 代號 | 是什麼 |
| --- | --- |
| 卡表 | `data/cards.json` 的 `effect_ja`，第 1 彈 180 張卡的逐字轉錄。本專案最可靠的日文來源 |
| 教學1／1+／2／3 | 原作實機截圖，中文解說疊在日文畫面上。日文的部分是原作畫面本身 |
| tutorial | `190912 tutorial*.jpg`，原作首頁／CPUマッチ／Tips 的實機截圖，整頁日文 |
| skill+ | `190906 skill+.jpg`，原作對戰畫面的實機截圖 |

截圖都在雲端的原作資料夾裡，不隨專案走（見 README 的素材說明）。

## 有佐證的用語

| 日文 | 本作用在哪 | 佐證 |
| --- | --- | --- |
| `ラウンド` | `battle.roundHead`、`builder.drawnInRound`、紀錄各行 | 卡表 71 張（「次のラウンド中」）；教學1 |
| `見開き` | `builder.pageNth`、`decks.pageCount`、`common.pages` 一系 | 卡表 23 張（「重力見開きを使用すると発動」）；教學1+ 明列為一個名詞 |
| `攻撃ダメージ` | `log.attack`、`log.attackShield` | 卡表 18 張；教學1+ 定義為「被盾抵銷後實際受到的傷害」 |
| `直接ダメージ` | `log.directDamage`、`log.directImmune` | 卡表 50 張；教學1+ 定義為「不會受到盾減少的傷害」 |
| `幸運` / `不運` | `log.lucky`／`log.unlucky`、`toast.lucky`／`toast.unlucky` | 卡表 19 ／ 15 張；教學1+ 的圖示對照表。**不是「不幸」**——卡表裡 0 張 |
| `常に幸運` | `log.luckForced` | 卡表 `01-055L`：「このバトル中 常に幸運状態になる」 |
| `盾` | `battle.shield`、`log.attackShield` | 卡表 30 張；教學1+ |
| `会心率` / `回避率` | `log.critZeroed`／`log.evasionZeroed`、`toast.crit`、`float.evade` | 卡表 `01-084R`／`01-108R`／`01-117L`／`01-128R`／`01-178R`；`この攻撃は回避されない`（skill+） |
| `先攻` / `後攻` | `battle.firstTitle`／`battle.secondTitle` | 卡表 11 ／ 3 張；教學2 的中文解說也是解這兩個字 |
| `先` / `後` | `battle.firstTag`／`battle.secondTag` | 教學2、教學3、skill+ 的資訊列徽章，原樣就是這一個字 |
| `SET` | `battle.setEmpty` 一系、`toast.set`、`log.setRegistered` | 教學2、教學3 的卡面與場上凹槽 |
| `発動` | `toast.*`、`log.setFired` 等 | 卡表 23 張；教學1+／教學3 |
| `デッキ` | `builder.namePlaceholder`、`decks.*`、`deckio.*` | tutorial（下排的「デッキ」分頁）；教學 Tips 的「貸出デッキ」 |
| `スキル` | `builder.mamodoSkill`／`partnerSkill`、`log.skill`、`toast.skill` 等 | tutorial+++：關卡畫面上「デッキ」旁邊那顆按鈕就寫 `スキル`。**不是「能力」** |
| `バトル` | `start.lead`、`battle.matchOver` | 卡表 `01-055L`：「このバトル中」 |
| `勝利` | `result.win` | tutorial+：首頁的戰績欄「勝利 257」 |
| `ダメージ` | 紀錄各行 | 卡表；tutorial+ 的戰績欄「ダメージ 64809」 |
| `相手` | `battle.oppSetHeld` 等 | 卡表大量使用 |
| `HP` | `common.hp`、`result.score` | 教學1+ 的圖示對照表直接寫 HP |
| `山札` | （目前沒用到） | 卡表 3 張；教學1+。對戰畫面刻意不顯示剩餘數，見 `battle-ui` spec |

## 沒有佐證、本作自訂的

這些原作畫面上沒有，或原作根本不說這件事。列在這裡是為了日後要改時知道改動的是誰的決定。

| 日文 | 本作用在哪 | 為什麼這樣寫 |
| --- | --- | --- |
| `心の力` | `battle.heart`（心之力圖示的 tooltip） | 原作只畫 💎 圖示，從不寫出名字；卡表轉錄時寫成單字 `心`。這裡展開成一個讀得出來的詞，繁中的「心之力」也是同一個決定 |
| `パートナー` | `side.partner`、`builder.partnerSkill` | 原作把魔物＋人類這一組叫 `ペア`，但沒有單指人類那一方的詞 |
| `魔物` | `side.mamodo` | 原作日文畫面沒出現；是原著用語，日中共用 |
| `連番+2` | `battle.combo`、`builder.comboBonus` | 卡表 0 張、截圖 0 處。教學1 的中文解說叫「連號」，日文形是推的 |
| `敗北…` | `result.lose` | 教學2 的中文解說寫「敗北」，但那是解說者的字，不是畫面上的字 |
| `{n}見開き目` | `builder.pageNth` | `見開き` 有佐證，數序的講法是自訂 |
| 其餘整句 | `start.lead`、`decks.lead`、`deckio.lead`、`picker.noMatch`、各種提示與錯誤理由 | 原作沒有對應的句子。本作多出來的畫面（牌組管理、匯出入、組牌檢查）本來就不在原作裡 |

## 不翻的

`SET`、`HP`、`R7`／`FR` 這類指定頁面標記、卡號（`01-035L`）、稀有度（`SR`／`LEGEND`）
三種語言都原樣呈現——它們在原作畫面上就是這個樣子（教學1、教學2）。
