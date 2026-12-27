# Design: ship-first-release

## Context

動機見 `proposal.md` 的 Why。這裡只記影響做法的現狀：

- 對局存在 `src/golden/api/app.py` 的模組級 `_matches: dict`，`/api/new` 寫入、`_get()` 讀取，**沒有任何移除路徑**。
- 服務依 `deployment`〈容器化單行程服務〉MUST 單一 uvicorn 行程，所以沒有「別的行程」可以分擔記憶體，也沒有跨行程的共享儲存可以外移。
- 容器、CI、compose、README runbook 都已寫好並驗證過；`main` 停在最初的 scaffold commit，落後 `add-battle-mvp` 163 個 commit。
- **部署目的地是姊妹專案 `../gash_card_battle` 正在跑的那一台 VPS**（使用者 2026-12-27 確認），該處已有一組 `app` + `cloudflared` + `watchtower` 在運行。
- **GitHub repo 與 GHCR package 公開**（使用者 2026-12-27 確認）。

## Goals / Non-Goals

**Goals**
- 對局佔用的記憶體有上界，且上界不隨累積訪客數成長。
- 第一次部署的每一個外部步驟都留下可核對的結果（版本、卡圖、健康檢查）。
- 兩套服務共存於一台 VPS 而不互相干擾。

**Non-Goals**
- 限流、帳號、對局持久化（重啟仍會讓對局消失，這是既有且已載明的限制）。
- 連線對戰的任何部分。
- 多行程／多副本——那與〈容器化單行程服務〉直接衝突。

## Decisions

### 決策 1：逐出用「建立時順手掃」，不開背景任務

每次 `/api/new` 建立對局**之前**，先掃過 `_matches` 移除已過期的項目。

**為什麼不是 asyncio 背景任務**：背景任務要管生命週期（啟動、關閉、例外後重啟），在測試裡要麼得真的等、要麼得攔截排程，而它買到的唯一好處是「沒有流量時也會釋放記憶體」。但記憶體**只在建立對局時成長**，所以在建立時收就夠：佔用的上界是「生存期內建立的對局數」，與服務閒置多久無關。閒置服務仍握著上一批對局，這是這個選擇唯一的代價，而那一批本來就在上界之內。

**為什麼不是每次存取都掃**：`/api/pick` 在對局進行中會被頻繁呼叫，每次掃全表是沒有必要的 O(n)。存取時只更新自己那一筆的時間戳。

### 決策 2：生存期自「最後一次存取」起算，預設 1 小時，可由環境變數調整

`GOLDEN_MATCH_TTL_SECONDS`，預設 3600。

**為什麼是閒置而非年齡**：一局 10 回合，教學對局更慢，玩家中途離開再回來是正常的。以建立時間起算會把還在打的對局砍掉——那是比記憶體更糟的失敗模式。spec 的〈還在打的對局不被移除〉釘的就是這件事。

**為什麼 1 小時**：遠長於任何合理的「中途離開一下」，又短到讓佔用上界只與一小時內的訪客數有關。做成環境變數是為了測試能把它調到極小，不必在測試裡等待真實時間。

**時間來源**：`time.monotonic()`。系統時鐘回捲（NTP 校正、容器時間跳動）會讓以 wall clock 計算的閒置時間變成負數或爆增，monotonic 不會。

### 決策 3：不設對局總量上限

TTL 已經把佔用綁在「建立速率 × TTL」。再加一個總量上限，意味著尖峰時某個**正在打**的真人對局會被踢掉——用一個更糟的失敗模式去換一個更緊的界。若將來真的遇到濫用，該做的是限流（擋在建立之前），不是驅逐已經在玩的人。

### 決策 4：共用姊妹案的 watchtower，不再開第二個

我們的 `docker-compose.yml` 移除整個 `watchtower` 區塊，保留 `app` 與 `cloudflared`。

**為什麼**：watchtower 以 **label** 篩選要管理的容器（`WATCHTOWER_LABEL_ENABLE=true`），不是以 compose 專案篩選，而它掛載的是整台機器的 Docker socket。同一台 VPS 上跑兩個 watchtower，兩邊都會看到對方的容器、都會去拉、都會 `WATCHTOWER_CLEANUP=true` 去清 image——重複的工作與互相搶著重啟。姊妹案那一個已經在跑，我們的 `app` 與 `cloudflared` 只要帶著同一個 label 就會被它接管。

**代價**：我們的更新節奏綁在姊妹案那組 watchtower 的設定上（目前 `WATCHTOWER_POLL_INTERVAL=300`）。這是可接受的——兩邊本來就希望同一個節奏。

**為什麼 `cloudflared` 仍然各留一份**：通道連接器要能以容器網路名稱解析到 `app:8000`。姊妹案的 cloudflared 在它自己的 compose 網路裡，`app` 這個名字在那裡指的是它自己的服務。要讓它轉送到我們這邊，得跨網路接線並改掉兩邊都在用的服務名。各自一條通道、各自一個 token，兩套互不知道對方存在，簡單得多。

### 決策 5：公開 repo、公開 GHCR package

照 README「一次性設置」第 5 步的公開路徑：首次建置後把 package 設為 public，VPS **不需要** `docker login`，compose 裡 watchtower 那行 `config.json` 掛載維持註解（而且決策 4 已經把整個 watchtower 區塊拿掉）。

卡圖已由 `.gitignore` 排除（`frontend/assets/cards/` 與 `frontend/assets/cards-raw/`，`git ls-files` 確認 0 筆），不會隨公開 repo 散布。`data/` 裡的日文卡名與效果文轉錄會公開——使用者 2026-12-27 知情並決定公開。

## Risks / Trade-offs

- **部署重啟會殺掉進行中的對局** → 這正是先部署、後做連線對戰的理由（見 proposal）。上線初期必然頻繁重啟，那段時間最多只影響單人局，玩家重整即可重開。長期緩解是既有的：只有推 `v*` tag 才建置，一般 push 不碰生產。
- **兩套服務共用一台 VPS 的記憶體與 CPU** → 兩者都是單行程、對局存記憶體，TTL 讓我們這邊有上界。若日後吃緊，先看 `/api/online` 之類的實測再談，不預先優化。
- **姊妹案的 watchtower 現在也管我們的容器** → 它本來就有整台機器的 root 權限（掛載 Docker socket），這不是新增的風險面，但它一旦停掉，我們這邊也不會自動更新了。驗收時要確認我們的容器真的被它接管（看它的 log 有沒有列到我們的 image）。
- **卡圖是手動灌進 volume 的** → 忘了就沒有圖。`deployment`〈卡圖經掛載 volume 提供〉已保證服務照樣啟動，`/api/meta` 的 `assets_installed` 是可核對的檢查點，列進 tasks。
- **公開 repo 會把 180 張卡的日文原文轉錄放上網** → 使用者已知情決定。卡圖本身不散布。

## Migration Plan

沒有既有線上版本，所以沒有資料遷移；「遷移」在這裡是第一次上線的順序：

1. 先把程式面的事做完並讓測試全綠（對局生存期）。
2. `add-battle-mvp` → `dev` → `main`，建立 GitHub repo 與 remote，推分支。
3. 推第一個 `v*` tag，確認 CI 測試綠、image 上了 GHCR、Release 建立。把 package 設為 public。
4. VPS：Cloudflare 建通道與 Public Hostname、寫 `.env`、`scp` compose（已移除 watchtower）、`docker compose up -d`。
5. 灌卡圖，以 `/api/meta` 的 `assets_installed` 核對。
6. 從外網完整打完一局（含教學對局與三種語言各看一眼）。

**回退**：把 VPS 上 compose 的 `app` image 從 `:latest` 改成前一個 `:vX.Y.Z` 並 `docker compose up -d`。釘住版本 tag 後 watchtower 不會再把它換掉（它追的是同一個 tag 有沒有新 digest，而版本 tag 不會移動）。確認無誤後再改回 `:latest`。

## Open Questions

- ~~公開網址用哪個子網域~~ 已定：`golden-memories.zatchholic.com`（姊妹案是 `card-battle.zatchholic.com`）。網址沒有寫死在任何檔案裡——前端與 API 同源，通道的對應只存在 Cloudflare 後台，所以改子網域不需要動程式。
- ~~第一個版本號~~ 已定：`v0.1.0`。tag 名稱即 `/api/meta` 回報的版本。
