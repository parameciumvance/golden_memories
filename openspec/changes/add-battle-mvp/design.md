## Context

全新空專案（見 proposal.md — Why / Impact）。規則來自參考資料夾的教學圖，卡片以逐張卡圖形式存在、無結構化資料。首版目標是「對 AI 跑完一整場合法對戰」的垂直切片。

使用者要求**規則引擎用 Python**，並**參考姊妹專案 `../gash_card_battle` 的作法、部署到自己的 VPS**。本設計因此鏡像該專案的架構與維運慣例：FastAPI 後端（引擎為唯一規則權威）+ 由後端托管的靜態前端 + Docker → GHCR → VPS（docker-compose：單一 uvicorn 行程 + Cloudflare Tunnel + Watchtower 自動更新）。規則教學圖留有不確定處（牌組/手牌構成、連號加成、供選回憶補充），於此做技術決策並記錄假設。

## Goals / Non-Goals

**Goals:**
- 規則引擎為**純 Python**，是唯一規則權威，跑在伺服器端。
- 架構與維運**對齊 `../gash_card_battle`**：專案佈局、資料/效果紀律、Docker/compose、Cloudflare Tunnel、Watchtower、CI、版本與路徑解析。
- 卡片與效果資料驅動（JSON + 效果樹/DSL），新增卡只改資料與效果登記，不改引擎核心。
- 引擎與 API/前端分離，引擎可純邏輯測試、可重放（seeded RNG）。
- 以合理假設補齊教學圖未明之處，集中記錄、易於日後校正。

**Non-Goals（設計層面邊界）:**
- 首版不做帳號、雲端儲存、排行榜、線上 PvP（架構保留日後擴充空間）。
- 不做抽卡/金色化養成/任務/戰績等 meta 系統（金色化僅作為卡片數值加成存在於資料層）。
- 不追求十彈完整卡池；僅轉錄首版所需的一小套。
- 不追求像素級還原原作動畫；以清楚的結算回饋為準。

## Decisions

### 決策 1：Python（FastAPI）後端 + 後端托管靜態前端；引擎為唯一規則權威

規則引擎以純 Python 實作並在伺服器執行；FastAPI 做薄殼，負責對局生命週期、指令轉發、視角化快照；前端為靜態 HTML/CSS/JS，由同一個 FastAPI 以 `StaticFiles` 托管，對外只有**一個服務、一個網址**。

- **為什麼**：使用者要用熟悉的 Python 寫規則、且要部署到自有 VPS；單一部署單位最省維運。引擎留在 Python 後端，日後要線上 PvP 時同一份引擎原地變成伺服器權威，不需換語言。
- **替代方案**：(a) Pyodide 讓 Python 跑在瀏覽器 — 使用者不熟、執行時 6–10MB、除錯麻煩，捨棄；(b) 引擎寫 JS/Node — 違反「用 Python」要求，捨棄；(c) 前後端各自部署 — 多一個部署面，無收益，捨棄。
- **對齊 gash**：鏡像 `gash.api.app`（FastAPI 薄殼、引擎唯一權威、輸出經視角過濾）的角色分工。

### 決策 2：專案佈局鏡像 `../gash_card_battle`

```
pyproject.toml            # name=golden-memories, py>=3.12, fastapi+uvicorn；dev: pytest/playwright…
requirements.lock         # 由 pyproject 產生、含 hash，Docker --require-hashes 安裝
src/golden/
  paths.py                # __file__ 往上推 repo 根，定位 frontend/ data/；卡圖目錄取 GOLDEN_ASSETS_DIR
  version.py              # GOLDEN_VERSION(env) → git describe → "dev"
  engine/                 # state.py, engine.py(new_game/submit), cards.py, deck.py, effects/(tree,registry,primitives,cards/)
  npc/                    # AI：候選、評估、決策（對齊 gash 的 npc/）
  api/                    # app.py(FastAPI), views.py(視角過濾), meta/runtime
frontend/                 # index.html, app.js, style.css, assets/(cards 由 volume 掛入，不進 git)
data/                     # cards.json(+ i18n), decks/
tests/                    # 引擎單元測試 + （日後）瀏覽器測試
Dockerfile, docker-compose.yml, .github/workflows/{test,deploy}.yml
```

- **為什麼**：與姊妹專案同構，使用者維護心智負擔最低、可直接套用其已驗證的維運與 CI。
- **引擎確定性約束**：引擎為純邏輯、不碰 I/O，所有隨機（先攻、幸運/不幸）經可注入的 seeded RNG，同輸入+seed 必得同結果（可重放、可測試、日後可做伺服器權威重放）。

### 決策 3：效果以效果樹/DSL 實作，權威來源為日文效果文（沿用 gash 紀律）

- **權威來源 = 日文效果文** `effect_ja`（+ `effect_icon`）。中譯/英譯只供閱讀，不可作為實作依據。效果語意無法 1:1 對應引擎時，取「最接近且可結算」的詮釋，**詮釋寫進本 design 並告知使用者**，不可只寫在程式碼註解、不可悄悄簡化。
- 效果結構（DSL / 效果樹節點）：`{ timing, condition, target, action }`。
  - `timing`：`onUse` | `onAttack` | `onRoundEnd` | `set`。
  - `condition`：如 `{ stat:"heart", op:">=", value:10 }`、`{ cmp:"hp_self_gt_opp" }`；不滿足則不發動。
  - `target`：`self` | `opponent` | `both`。
  - `action`：`{ type:"heart", delta:+2 }`、`{ type:"atk", op:"mul|half|add", value }`、`{ type:"directDamage", value }`、`{ type:"shield", value }`、`{ type:"guaranteeLucky" }`、`{ type:"perN", stat, n, each:{…}[, diff:true] }`（`diff` = 以雙方該 stat 的差額而非自己的值換算，對應「お互いの♡の差1につき」）。
  - `set` 另帶 `setCondition`（滿足的回合結束才發動，覆蓋舊 SET）。
  - 幸運/不幸：`{ type:"luck", lucky:{…}, unlucky:{…} }`，受 `guaranteeLucky` 影響。
- **測試紀律**：每張非香草卡至少一個「依日文效果文」寫的行為測試，驗證可觀察結果（HP/心之力/盾/SET/事件），涵蓋條件成立/不成立、幸運/不幸兩分支、非法選擇被拒。

### 決策 4：卡片資料 schema（鏡像 gash 欄位，加 Golden Memories 專屬欄位）

`data/cards.json` 為卡物件陣列，每物件：`number`(如 `01-002R`)、`name_ja`、`color`(red/blue，由尾碼 L/R 衍生)、`atk`(基礎攻擊力)、`rarity`(legend/sr/r/c)、`exclusive`(星框 bool)、`character`(所屬角色日文名；`exclusive` 時決定牌組歸屬)、`attribute`(雷/重力/格鬥/守護/…/none)、`effect_ja`、`effect_icon`、`effects`(效果樹)、`page_lock`(R7/FR/null)、`golden`(bool，省略視為 true，見決策 11)、`notes`。角色另存 `data/characters.json`；i18n 文字另存（`cards.zh-TW.json` 等）供閱讀。

### 決策 5：牌組與供選回憶模型（補足教學未明處）

教學圖顯示「牌組由頁面組成、最多 10 回合、每回合從手上 3 組回憶選 1 組、部分卡 R7/FR 指定頁面」。本版規則（使用者 2026-12-13 確認）：
- **牌組 = 固定 12 對頁的有序序列**（不洗牌，依序抽）。一般式 `DECK_PAGES = CANDIDATES_PER_ROUND + MAX_ROUNDS - 1 = 3 + 10 - 1 = 12`。
- **每回合供選 = 手上 3 對頁擇一**：開局手上為前 3 對頁（第 1、2、3 對頁）；每回合打出 1 頁後，依牌組順序補入下一對頁，故 10 回合開始時手上恆為 3 對頁。引擎實作為「取剩餘 pool 前 3」（`legal_picks`），補牌即隱含其中。
- 無合法頁可選的極端情況（如全被指定頁面鎖死）仍以 0 攻擊空頁進行（不當機）。
- **基本 HP** 屬於角色而非卡片，見決策 11（2026-12-18 修正；原本以稀有度當代理，已移除）。
- 以上與連號 +2 的精確判定、精確抽取規則，均資料化並集中於此，待更多原作資料再校正。

### 決策 6：卡圖資產走 volume，不進 git/映像檔（鏡像 gash）

卡圖放在 `GOLDEN_ASSETS_DIR` 指向的目錄（VPS 以 docker volume 掛載到 `/app/assets`），其下 `cards/<卡號>.webp|jpg`；`frontend/assets/cards/` 列入 `.gitignore`，不提交、不打進映像檔。本機開發時放到 `frontend/assets/cards/`，`paths.py` 的 `resolve_assets` 以 env 優先、否則退回 repo 目錄。

- **為什麼**：與 gash 一致；避免映像檔膨脹與把版權卡圖散佈進公開 registry；卡圖更新不需重建映像檔。

### 決策 7：對局狀態為單行程記憶體，單一 uvicorn（鏡像 gash）

一場對戰 = 伺服器記憶體中的一個對局（一位玩家 + 一個 NPC 座位，對齊 gash 的 room + NpcSeat）。玩家送指令 → 引擎結算 → 回傳**視角過濾**後的快照與事件；AI 由伺服器端 `npc/` 決策。

- **MUST 單一 uvicorn 行程**（不可多 worker/replica），因為狀態在行程記憶體。
- **取捨**：Watchtower 重啟映像檔會清空進行中對局；單人短局可接受（與 gash 相同取捨）。隱藏資訊（未抽頁、AI 手）留在伺服器端，不外洩給 client。
- **替代方案**：無狀態 API（client 持整場狀態）— 重啟免疫、更簡單，但會把隱藏資訊暴露在 client，且偏離 gash 作法，捨棄；日後若要可再評估。

### 決策 8：部署與更版——Docker → GHCR → VPS（watchtower），對齊 gash

- **映像檔**：`python:3.x-slim`（釘 digest），依 `requirements.lock --require-hashes` 安裝、editable 安裝自身（`paths.py` 靠 `__file__` 定位），`CMD uvicorn golden.api.app:app`。版本號由 CI 以 tag 名經 `GOLDEN_VERSION` build-arg 傳入，`/api/meta` 回報、首頁顯示。
- **CI**：`test.yml`（push/PR 到 main、dev 跑測試）；`deploy.yml`（push `v*` tag → 先跑全套測試 → 建置並推 `ghcr.io/<owner>/golden_memories:<tag>` 與 `:latest` → 建 GitHub Release）。CI 只推映像檔，**不連進 VPS**。
- **VPS**：`docker-compose` 三服務——`app`（單 uvicorn；healthcheck `/api/meta`）、`cloudflared`（Cloudflare Tunnel，outbound，無需開 inbound 埠）、`watchtower`（定期 poll GHCR，有新 `:latest` 自動 pull+重啟）。卡圖 volume 一次性手動放入。
- **更版流程（回答「怎麼發佈服務/更版」）**：日常在 WSL 寫 Python、跑 pytest；要發版就在 `main` 打 `v*` tag 並推送 → CI 自動測試+建置+推 GHCR → VPS watchtower 自動拉取重啟。**無需 SSH、無需手動上 VPS**。卡池/牌組是 JSON 資料，新增卡=改資料再發版，走同一管線。

### 決策 9：前端演出由「事件 + 盤面快照」驅動，畫面佈局以穩定為第一原則

前端不重算規則，而是把伺服器回傳的有序事件逐則「演出」。為此 `Game.emit` 讓**每一則事件都帶完整盤面快照**（HP/心/盾/攻/SET），前端只要照著套用即可逐步重現，不需自行推導中間狀態（純加法，不改規則）。`/api/meta` 一併回傳**全卡目錄**，前端才能渲染任何卡號（含對手已開牌的頁面）；卡目錄是公開遊戲資料，不含牌組歸屬，故不違反視角過濾。

畫面穩定性（反覆實測後確立的規則）：

- **區域高度固定**：選牌區、記錄區、對頁槽、跳過鈕一律佔固定高度，狀態切換（選牌↔演出）不得改變版面高度，否則血條與回合標題會位移。記錄區在寬螢幕必須 `flex-basis: 0`，用 `auto` 會被累積訊息撐高而推開整欄。
- **對頁保留到下次選牌**：引擎進下一回合時會清掉 `current_page`，但畫面上的對頁 SHALL 留到玩家選下一組才清空換新，讓玩家有時間看結算結果。
- **候選補空位**：伺服器回傳「剩餘牌組的前 3 頁」，前端以槽位對應維持卡片位置——被選走的那格才補新卡，另外兩格不移動。
- **卡面比例**：外框由單一變數 `--cw` 推導（高 = 1.45×寬，近實卡 300:420）；內部則「名稱列／效果三行／卡號列」固定、插圖吸收剩餘空間，確保任何尺寸下效果都看得到三行。
- **寬螢幕雙欄**：≥960px 時選牌區與記錄區移到右側欄，對戰場置左，使整場收進一屏不需捲動。

### 決策 10：指定頁面是組牌期的位置規則，執行期不管（2026-12-18）

原本有兩套互相矛盾的指定頁面判定：`deck._lock_ok_at` 要求 `R{n}` 頁放在牌組第 `n` 對頁，`engine._lock_allows` 則要求它在第 `n` 回合才可選。

關鍵在 `R{n}` 的語意：**「只能在第 n 回合抽到」**（使用者 2026-12-18 拍板）。而決策 5 的抽牌模型是**不洗牌、依序抽**，所以「第幾回合抽到哪一對頁」完全由位置決定、與玩家怎麼選無關——開局手上是前 `CANDIDATES_PER_ROUND`（3）對頁，之後每回合補 1 頁：

| 對頁（1-based） | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 抽到的回合 | 1 | 1 | 1 | 2 | 3 | 4 | 5 | 6 | **7** | 8 | 9 | 10 |

所以 `R7` 等於「必須放第 9 對頁」，`R6` 等於第 8 對頁，`FR`（第 10 回合）等於第 12 對頁——與舊文件寫的「FR=放最後一頁」一致。一般式：`index = n + CANDIDATES_PER_ROUND - 2`。舊的 `_lock_ok_at` 用的是 `index = n - 1`，少算了開局 3 張手牌的偏移量，所以位置算錯了兩格；`R1`/`R2` 這類落在開局手牌裡的標記位置不唯一，但卡池中沒有這種卡。

決議：

- **指定頁面是組牌期的規則**，在 `validate_deck` 驗證位置，錯了就回報「該頁須放在第 N 對頁」。
- **執行期不再過濾候選**：牌組合法時該頁本來就在第 n 回合進手牌，引擎不需要另外攔。`_lock_allows` 與候選提權一併移除，`legal_picks` 回歸單純的「剩餘前 3 頁」。
- 「同一指定回合至多一頁」不必另外檢查：同一回合只對應一個位置，第二頁必然被位置規則擋下。

`page_lock` 資料面仍維持全 `null`（機制關閉），原因見 Resolved 的卡池限制。

### 決策 11：角色是牌組的歸屬單位，基本 HP 屬於角色（2026-12-18）

使用者指出的原作規則：**卡牌沒有基本 HP，角色才有**；賈修（ガッシュ）／布拉葛（ブラゴ）／黃雷（ウォンレイ）= 150，蒂歐（ティオ）／凱喬美（キャンチョメ）= 100。組牌要先選一個角色，**只能用該角色的限定牌和通用牌**。另因本復刻拿掉練級要素，**所有卡固定啟用金色化**。

落地：

- 新增 `data/characters.json` 與 `engine/characters.py`。角色欄位：`id`（ascii 代號，牌組檔與 API 以此指涉）、`name_ja`（卡片 `character` 欄位即存此值）、`base_hp`、`partner_ja`（書之持有者，純顯示）、`skill`（特殊能力，**尚未轉錄，一律 null**）。
- `Deck` 多一個必填的 `character`；`data/decks/*.json` 多一個 `character` 欄位，缺了就是牌組資料錯誤（不預設代入）。
- **初始 HP = 角色基本 HP + 每張金色化卡 +4**。這個公式能解釋教學畫面的兩個數字：`182 = 150 + 4×8`、`222 = 150 + 4×18`（即牌組中金色化卡數分別為 8 與 18）。全金色化的 12 頁（24 張）牌組 → 150 + 96 = **246**／100 + 96 = **196**。卡片端的稀有度基本 HP（舊 `RARITY_BASE_HP`，legend 10 / sr 9 / r 8 / c 7）整個移除。
- 組牌驗證多一條：星框（`exclusive`）卡只能進它所屬角色的牌組；圓框通用卡不限，**即使卡面畫著某角色**（如 `01-091L`「ヨポポの踊り」）。標 `exclusive` 卻沒寫 `character` 視為資料錯誤。
- 卡面「星框＝角色專用／圓框＝通用」是這條規則的唯一判準。本次逐張比對 20 張卡圖頭像框，修正了資料與卡面不符之處：`01-091L`／`01-092R`／`01-093L`／`01-094R` 其實是**圓框通用**（原本誤標 `exclusive: true`）。
- 同時依卡面頭像補齊／更正所屬角色：`01-037L`+`01-038R`（ゴウ・バウレン，頭像為リィエン與ウォンレイ）→ ウォンレイ；`01-073L`+`01-074R`（マ・セシルド，頭像為ココ與ティオ）→ ティオ；`01-055L`+`01-056R` 原記為搭檔フォルゴレ → 改記魔物 **キャンチョメ**（與 `01-001L`=清麿／`01-002R`=ガッシュ 同樣記魔物的慣例一致）。
- 預設牌組改為**每位角色一套**（`gash`/`brago`/`wonrei`/`kyanchome`/`tio`），取代原本混用多角色專用卡的 `raikou`/`shugo`（那兩套在新規則下不合法）。

未決：**角色特殊能力尚未實作**。18 張參考圖已轉錄於 `docs/skills-ja.md`，但實作需要 8 項引擎尚無的機制，且能力系統是「每副牌組掛魔物側＋搭檔側各一個」而非一角色一能力，故 `skill` 暫維持 `null`、引擎不施加任何角色能力。見 Open Questions 與 TODO.md。

## Risks / Trade-offs

- [效果詮釋偏離原作] → 權威取日文效果文，詮釋集中寫 design 並告知、不悄悄簡化；單張卡校正不動引擎核心。
- [牌組/供選規則為假設] → 構成規則資料化且集中，替換成本低；spec 只要求「可選一組、可跑完整場」，不綁死構成細節。
- [重啟清空進行中對局] → 單人短局可接受（同 gash）；日後要免疫可改無狀態或持久化 session。
- [單行程限制] → MUST 單 uvicorn；文件與 compose 明載，避免誤設多 worker 造成狀態分裂。
- [卡圖版權] → 粉絲向非商業；卡圖只經 volume 於 VPS 放入、不提交 git、不進公開映像檔。
- [平衡性] → 首版以「可玩、規則正確」為先，不保證競技平衡。

## Migration Plan

全新專案，無既有資料需遷移。VPS 一次性設置（compose、Cloudflare Tunnel token、卡圖 volume、必要時 `docker login ghcr.io`）後，之後更版皆由「打 tag → CI → watchtower」自動完成。日後要線上 PvP：同一份 Python 引擎原地變伺服器權威、擴成多房間（參考 gash 的 rooms/WebSocket），無語言移植；要帳號/戰績時才引入 DB 與其 migration。

## Open Questions

- **角色特殊能力的實作**：18 張參考圖已逐字轉錄於 `docs/skills-ja.md`（2026-12-18；Drive 的 `download_file_content` 會把圖算繪出來，可直接讀——先前判定「讀不到」是誤用了只做文字抽取的 `read_file_content`）。素材到手後的待決事項變成三件：(a) 能力系統是「牌組掛兩個能力、魔物側與搭檔側各一」，`Character.skill` 單一欄位的設計要改成兩份清單；(b) 這批能力需要 8 項引擎尚無的機制（肉体強化Lv、会心、對手札/山札未打出頁面的屬性加值、新屬性 信愛／斬撃、SET 的破壞與保護、衛星カウンター、ファイナルラウンド作用域、直接傷害威力修正）；(c) 6 組角色頭像待指認。在這些拍板前 `skill` 維持 `null`。
- **金色化在新 HP 模型下的確切算式**待原作畫面再確認：目前採「角色基本 HP + 4×金色化卡數」，依據是教學畫面的 182／222 都能整除吻合（見決策 11）。若原作其實是「金色化只加攻擊、HP 固定等於角色基本 HP」，改動僅是 `Deck.base_hp` 一行。

## Resolved

- **回合限定卡＝大招，強度不視為平衡問題**（使用者 2026-12-18 定調）：帶 `R6`／`R7` 標記的卡一副牌只放得下一張、整場只打得出一次，強是設計本意。實作上照卡面原文忠實呈現即可，不為「看起來太強」做削弱；平衡性只在使用者明確要求時才調。

  相應地，**任何平衡量測都要標明 `page_lock` 是開是關**。目前全關，等於大招可以每回合重複打：NPC 對打 120 場實測，打出的頁面有 85% 含 R6/R7 卡、`01-073L` 平均每場打出 2.7 次。這種數字反映的是機制沒開，不能當成卡片過強的證據。

- **`R6` / `R7` = 只能在第 n 回合抽到 → 組牌時的位置限定**（使用者 2026-12-18 拍板）：卡圖右下角那個金色標記是指定回合。因為不洗牌、依序抽，「第 n 回合抽到」等價於「放在固定的那一對頁」，所以這是**組牌規則**而不是執行期規則：`R6` → 第 8 對頁、`R7` → 第 9 對頁、`FR` → 第 12 對頁。落地見決策 10。

  卡圖普查（14 張 legend，非 legend 卡一張都沒有標記）：`R7` = `01-001L`、`01-002R`；`R6` = `01-019L`、`01-020R`、`01-037L`、`01-038R`、`01-055L`、`01-073L`、`01-074R`、`01-094R`；無標記 = `01-056R`、`01-091L`、`01-092R`、`01-093L`。

  **但資料面暫不啟用**：一副 12 頁牌組只有一個 R6 位（第 8 對頁）與一個 R7 位（第 9 對頁），其餘 10 頁必須不含任何帶標記的卡。現行 20 張卡池裡，未標記卡只有 4 張 L（`01-091L`/`01-093L`/`01-140L` 藍、`01-179L` 紅）與 6 張 R，顏色配對後**只組得出 8 種無標記頁**（攻擊力 0–25，多數 ≤10）。啟用後兩套牌組的 10 個自由位置都只能從這同 8 種挑，等於兩副牌長得幾乎一樣、而且 10 張帶標記的 legend 只用得到 2 張。因此 `page_lock` 維持全 `null`（機制關閉），等卡池擴充後再啟用——卡池是前置條件，不是這條規則的問題。

- **卡號尾碼 L/R = 左右頁位置限定**（使用者 2026-12-15 指出）：`L` 卡只能放左頁、`R` 卡只能放右頁，不可對調，也不可用同側兩張組成一頁。卡號未宣告 L/R 者視為資料錯誤。

- **連號 +2 僅限原生搭檔**（使用者 2026-12-15 拍板，收斂原 Open Question）：加成只給「同彈、左為 `n` 的 L 卡、右為 `n+1` 的 R 卡」。卡池中每張 L 卡本就與緊接的下一號 R 卡成對（001L+002R、019L+020R…），加成即是給這組搭檔的獎勵，故判定**有方向性**——`093L+092R`、`179L+178R` 這類數字相鄰但方向相反的組合不再算連號（現有卡池中僅此 2 種組合受影響，兩套牌組皆未使用）。連号旗標由引擎隨 `reveal` 事件下發，前端不自行判定。

- **每回合 3 組回憶的抽取/補充規則**（使用者 2026-12-13 確認）：牌組固定 12 對頁、不洗牌依序抽，開局手上為前 3 對頁，每回合打出 1 頁即依序補 1 頁，10 回合全程維持 3 候選（見決策 5）。

- VPS 對外 ingress：**採 Cloudflare Tunnel**（使用者 2026-12-13 確認），沿用 gash 的 `cloudflared` compose 服務與 outbound 通道，VPS 不開 inbound 埠；具體網域/通道 token 於發佈前設定。
