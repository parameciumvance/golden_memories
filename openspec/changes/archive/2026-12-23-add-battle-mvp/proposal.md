## Why

手遊《金色のガッシュベル!! Golden Memories》於 2020-03-31 停服，對戰內容已無法遊玩，但參考資料夾中保有完整的規則教學圖與十彈卡片圖。本變更要把這套對戰規則復刻成可在瀏覽器直接遊玩的網頁遊戲，先交付一個「能完整跑完一場對 AI 對戰」的可玩垂直切片，作為日後擴充完整卡池的基礎。規則引擎以 **Python** 實作、架構與維運**對齊姊妹專案 `../gash_card_battle`** 並部署到使用者自有 VPS。

## What Changes

- 新增一套**資料驅動的卡片模型**：卡（回憶）、頁面（左右兩張、顏色須一致）、牌組、稀有度、屬性、以及引擎解讀的效果樹/DSL；權威來源為日文效果文；含金色化加成。
- 新增 **Python 對戰引擎**（唯一規則權威）：10 回合制、心之力、先攻/後攻交替、攻擊傷害/直接傷害/盾、SET 效果延遲結算、幸運/不幸、勝負判定，依規則教學圖實作、seeded RNG 可重放。
- 新增一套**真實起始卡池**：從第1彈轉錄約 20–40 張卡（含可見的 Legend/R 卡與基礎卡），關聯真實卡圖（經 volume 提供），組成雙方可用的預設牌組。
- 新增**單人 AI 對手**（伺服器端 `npc/`）：能合法選頁、使用效果並跑完整場對戰。
- 新增 **FastAPI 後端服務**：薄殼轉發指令給引擎、回傳視角過濾後的對局快照與事件、托管靜態前端、提供 `/api/meta` 版本資訊。
- 新增**對戰網頁介面**（靜態前端，由後端托管）：重現對戰畫面（雙方 HP／心之力／先後攻／回合數、頁面開牌、效果結算提示），支援選牌組 → 對 AI → 顯示勝負。
- 新增**部署與更版機制**：Docker 映像檔經 CI 推上 GHCR，VPS 以 docker-compose（單一 uvicorn + Cloudflare Tunnel + Watchtower）運行；打 `v*` tag 即自動測試、建置、推送、自動更新，對齊 `../gash_card_battle`。
- 規則有不確定處（牌組/手牌構成、連號 +2 的精確條件）以合理假設實作並記錄於 design.md，保持引擎可調整。

## Capabilities

### New Capabilities
- `card-model`: 卡片／頁面／牌組的資料結構與驗證規則（L/R 顏色一致、指定頁面、稀有度、屬性），效果樹/DSL 語意（條件、數值運算、作用對象、時機）、權威日文效果文與金色化加成。
- `battle-engine`: 一場對戰的規則流程與狀態機——回合推進、心之力、先攻/後攻、效果結算順序、攻擊/直接傷害與盾、SET 延遲結算、幸運/不幸、勝負與平手判定。
- `card-content`: 首版納入的真實起始卡清單（卡號、數值、效果、屬性、稀有度、卡圖資產來源）與據此組成的兩套預設牌組。
- `ai-opponent`: 單人模式下 AI 對手的決策行為（合法選頁與可玩完整場）。
- `battle-ui`: 瀏覽器對戰介面與單人遊戲流程（牌組選擇、對戰畫面、效果/傷害回饋、勝負結算、重新開始）。
- `battle-api`: FastAPI 後端服務契約——建立/操作對局、以引擎為唯一權威結算、回傳視角過濾快照與事件、托管靜態前端、`/api/meta` 版本資訊。
- `deployment`: 服務的部署與更版可觀察契約——容器化、單行程運行、版本回報對應部署 tag、卡圖經掛載 volume 提供、推送 tag 後線上版本自動更新。

### Modified Capabilities
<!-- 無既有 capability；此為全新專案。 -->

## Impact

- 全新專案，工作目錄 `golden_memories` 目前為空；本變更建立 Python 後端、靜態前端、資料與部署設定。
- 技術：Python 3.12+、FastAPI + uvicorn（引擎為唯一規則權威）；靜態 HTML/CSS/JS 前端由後端托管；卡片與效果以 JSON 資料驅動（權威日文效果文）；佈局與維運鏡像 `../gash_card_battle`（`src/golden/{engine,npc,api}`、`paths.py`、`version.py`、`Dockerfile`、`docker-compose.yml`、`.github/workflows/{test,deploy}.yml`）。
- 部署：Docker → GHCR → VPS（docker-compose：單一 uvicorn 行程 + Cloudflare Tunnel + Watchtower）；更版=推 `v*` tag 自動化，CI 不連入 VPS。
- 資產：從 Google Drive 參考資料夾下載首版所需卡圖，經掛載 volume 於 VPS 提供；卡圖不提交 git、不進映像檔（`frontend/assets/cards/` 列入 `.gitignore`）。
- 對局狀態存於單一行程記憶體（MUST 單一 uvicorn 行程）；無帳號、無資料庫、無線上 PvP；金色化養成、抽卡、任務、戰績等 meta 系統不在首版範圍。
