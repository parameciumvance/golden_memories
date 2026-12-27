## Why

這個復刻到現在沒有名字，也沒有標誌。它的標題散在三個地方、三種語言各說各話：`<title>` 是「金色のガッシュベル!! Golden Memories（復刻）」，左上角硬寫著 `Golden Memories`，開始畫面的 h1 在繁中是「金色的回憶 對戰」、英文是「Golden Memories Battle」。玩家看到的名稱因語言而異，而瀏覽器分頁上連一個圖示都沒有。

同時，「復刻 / fan remake」這五個字是全站唯一一處說明這是非官方粉絲專案的地方，而它正好夾在那個即將被取代的標題裡。換掉標題而不補上聲明，這個專案就會變成沒有任何出處與免責說明的樣子。

順帶把對手的稱呼定下來：介面上現在叫它「AI」，但玩家面對的是一個角色，不是一項技術——而且後端那個模組本來就叫 `golden.npc`，介面是唯一還在說「AI」的地方。

## What Changes

- 定名 **Gash Golden Memories Revive**，三語相同，不經文本目錄翻譯。
- 新增字標元件：八芒星徽章 + `GASH` / `GOLDEN MEMORIES` / `REVIVE` 三行。large（開始畫面）與 small（左上角）兩個尺寸。
- 新增徽章 SVG，同一個檔同時當 favicon——`<head>` 目前完全沒有 favicon。
- 自架 Oswald 字型子集（僅 14 個字，約 2.8KB）與其 SIL OFL 授權檔，不向第三方請求。
- 三處標題改由字標承擔：`<title>` 寫死名稱；`.brand` 換成 small 字標；`#start h1` 換成 large 字標。`app.title` 與 `start.title` 退成文字替代（`aria-label`），不再是三種說法。
- **BREAKING**（對文本而言）：`app.remake` 停用——「復刻」移進版權聲明。
- 開始畫面底部新增版權聲明兩段：非官方聲明，以及原作與卡片的權利歸屬。原作標題《金色のガッシュベル!!》在此保留，三語各用該語言的寫法。
- 介面上的對手由「AI」改稱 **NPC**，三語相同。影響 `battle.sideAi`（改名為 `sideNpc`）、`battle.score`、`start.lead`。引擎與 `ai-opponent` 能力不改名——對手仍然由 AI 驅動，改的只是玩家看到的稱呼。

## Capabilities

### New Capabilities

- `site-identity`: 這個復刻叫什麼、長什麼樣子，以及它必須對玩家聲明的出處與免責。涵蓋名稱、字標、徽章與 favicon、字型自架，以及粉絲專案聲明。

### Modified Capabilities

- `localization`: 〈介面文字不寫死在程式裡〉需要一個例外——專有名詞（產品名）三語相同，寫在版面上而不進文本目錄；代價是它 SHALL 另外提供取自文本目錄的文字替代。
- `battle-ui`: 〈回到開始畫面的固定入口〉的入口由「左上角標題」改為左上角字標；另新增對手在介面上的稱呼為 NPC。

## Impact

- `frontend/index.html`：`<head>`（title、favicon）、`.brand`、`#start h1`、開始畫面新增 `<footer>`。
- `frontend/style.css`：`@font-face`、`.wordmark` 及其 large／small 兩組變數、聲明樣式。
- `frontend/app.js`：`sideName()` 改用 `battle.sideNpc`。
- `frontend/i18n/{zh-TW,ja,en}.json`：`app.title`／`start.title` 語意改變，`app.remake` 移除，新增聲明兩段，`battle.sideAi` → `sideNpc`，`battle.score` 與 `start.lead` 改字。
- 新增檔案：`frontend/assets/wordmark.svg`（暫名）、`frontend/fonts/oswald-title.woff2`、`frontend/fonts/OFL-Oswald.txt`。
- 不動引擎、不動 API、不動卡池資料。
