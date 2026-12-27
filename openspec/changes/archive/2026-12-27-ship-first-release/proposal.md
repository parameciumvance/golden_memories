## Why

這個遊戲還沒有一個別人打得開的網址。引擎、180 張卡、三語介面、教學對局、規則頁都已完成並在本機驗證，部署的**程式面**也早在 `add-battle-mvp` 就寫好並驗證過（Dockerfile、compose、`deploy.yml`、`test.yml`、README 的 VPS runbook，commit `4e92344`）——`add-battle-mvp` 唯一沒做完就歸檔的，是那一串一次性 ops。2026-12-13 起的「先不部署」約束已於 2026-12-27 由使用者解除（理由：引擎已經打磨一輪）。

**為什麼是現在，而不是等連線對戰做完一起上**：對局狀態存在單一行程記憶體，每次部署重啟 `app` 容器就會讓進行中的對局消失（README「已知限制」已載明，姊妹專案的 compose 註解也記著同一件事）。watchtower 每 300 秒 poll 一次 registry。第一次部署必然要來回調整網域、通道、卡圖 volume、CI 權限，那段期間會重啟很多次——**現在踩，壞掉的是某個人的單人局，他按重整就好；等有了連線對戰才第一次部署，壞掉的是兩個人打到一半、而且在等彼此的對局。**

## What Changes

- **對局不再永久佔住記憶體。** `src/golden/api/app.py` 的 `_matches` 目前只加不減：`/api/new` 每被呼叫一次就留下一個 `Game`，從來不清。本機開發無所謂（開幾局就關掉行程），掛在公開網址上就是記憶體隨訪客數單調成長。本變更為對局加上生存期：閒置超過期限的對局會被移除，之後以該 `match_id` 取用一律是既有的 `match_not_found`。
- **執行一次性 ops**：建立 GitHub repo 與 remote、把 `add-battle-mvp` 併進 `dev` 再併進 `main`（`main` 目前還停在最初的 scaffold commit，落後 163 個 commit）、推第一個 `v*` tag 觸發 CI、Cloudflare Tunnel 與 VPS 設置、把卡圖灌進 volume。步驟已寫在 README「VPS 部署」，本變更照著做並記錄實際結果。
- **上線後驗證契約**：`/api/meta` 的 `version` 等於所推的 tag、`assets_installed` 為真、健康檢查通過、公開網址可完整打完一局。

不在本變更範圍：連線對戰（房號、牌桌、WebSocket、token 即身分）。那是下一個 change，本變更是它的前置。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `battle-api`：新增〈對局的生存期〉需求。現行 spec 只說建立與推進對局，沒有說一局在伺服器上活多久；「永遠」是現行實作的預設，而那個預設在公開部署下不成立。

`deployment` 不列入：容器化單行程、版本回報對應 tag、卡圖經 volume、推 tag 自動更新四條需求在 `add-battle-mvp` 歸檔時就已併入主 spec，本變更是去**執行**它們，不改變它們。

## Impact

- **程式**：`src/golden/api/app.py`（`_matches` 的結構與取用路徑）、`tests/test_api.py`（生存期的契約測試）。前端不動——逐出後的行為是既有的 404 `match_not_found`，前端已經會處理。
- **不動**：引擎、卡片資料、前端、i18n。
- **既有設定檔**：`docker-compose.yml` 的 image 名稱 `ghcr.io/parameciumvance/golden_memories` 需與實際建立的 repo 命名空間一致。
- **外部系統（一次性）**：GitHub repo 與 GHCR package、Cloudflare Zero Trust 通道與 Public Hostname、VPS 上的 Docker 與 `/opt/golden-memories`。這些不在版本庫內，成敗記在 tasks。
- **風險**：卡圖是版權素材且不進版本庫（`.gitignore` 已排除 `frontend/assets/cards/`），repo 要公開或私有、公開網址要不要讓人隨意散布，是上線前要定的。
