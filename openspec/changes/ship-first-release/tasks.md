## 1. 對局的生存期

- [x] 1.1 `src/golden/api/app.py`：把 `_matches` 的值改成帶「最後存取時間」的項目，`_get()` 取用時以 `time.monotonic()` 更新該筆時間戳；驗證既有 `tests/test_api.py` 全數通過（行為不變，只是多記一個時間）
- [x] 1.2 加入生存期常數：讀 `GOLDEN_MATCH_TTL_SECONDS`，預設 3600；驗證以環境變數覆寫後取到的值正確（單元測試）
- [x] 1.3 `/api/new` 在建立新對局**之前**掃除已過期的項目；驗證：建立一局、把它的時間戳往前撥超過期限、再建立一局後，舊的 `match_id` 已不在表中
- [x] 1.4 契約測試三條，一一對應 delta spec 的 scenario：閒置超過期限後以該 `match_id` 出手回 `match_not_found`；持續在期限內出手的對局即使歷時超過期限仍可用；已過期的 `match_id` 與從未存在過的 `match_id` 得到相同回應。驗證：三條測試綠
- [x] 1.5 全套測試綠：`source .venv/bin/activate; GOLDEN_CHROME_LIBS=/tmp/chromelibs/root/usr/lib/x86_64-linux-gnu python -m pytest -q`

## 2. compose 與文件對齊「同一台 VPS」

- [x] 2.1 `docker-compose.yml` 移除整個 `watchtower` 服務區塊，保留 `app` 與 `cloudflared`（兩者的 `com.centurylinklabs.watchtower.enable=true` label 必須留著——姊妹案的 watchtower 靠它認人）；在檔頭註解寫明更新交給同一台機器上既有的 watchtower。驗證：`docker compose config` 可解析，輸出中沒有 watchtower 服務、兩個服務都帶著該 label
- [x] 2.2 README「VPS 部署」章節改寫以符合實況：共用既有 watchtower（不再在本專案起一個）、公開 package 不需 `docker login`、移除 `config.json` 掛載的說明。驗證：章節內容與 `docker-compose.yml` 逐項對得上，沒有殘留指向已刪除服務的步驟

## 3. 版本庫與發布

- [ ] 3.1 （需使用者確認後才執行）建立公開 GitHub repo 並設 `origin`。驗證：`git remote -v` 指向該 repo
- [ ] 3.2 `add-battle-mvp` 併入 `dev`、`dev` 併入 `main`（`main` 目前落後 163 個 commit）。驗證：`git log --oneline main..dev` 為空，`main` 的 HEAD 即最新 commit
- [ ] 3.3 （需使用者確認後才執行）推送 `main` 與 `dev`。驗證：GitHub 上兩個分支存在，`Test` workflow 在 push 後跑完且為綠
- [ ] 3.4 定第一個版本號並打 tag 推送。驗證：`Deploy` workflow 綠（先跑完整測試才建置）、GHCR 上出現 `:<tag>` 與 `:latest` 兩個 image、GitHub Release 已建立
- [ ] 3.5 把 GHCR package 設為 public。驗證：在未登入 GHCR 的環境 `docker pull ghcr.io/<namespace>/golden_memories:latest` 成功

## 4. VPS 一次性設置

- [ ] 4.1 Cloudflare Zero Trust 建立新通道（與姊妹案的通道各自獨立）並新增 Public Hostname，Service 指向 `http://app:8000`。驗證：取得 `eyJ` 開頭的 token，後台可見該通道
- [ ] 4.2 VPS 上建立 `/opt/golden-memories`，以 `umask 077` 寫入 `.env` 的 `TUNNEL_TOKEN`，`scp` 本機的 `docker-compose.yml` 過去。驗證：在該目錄 `docker compose config` 無錯（缺 token 時會直接失敗，所以這一步同時驗了 token 有寫進去）
- [ ] 4.3 `docker compose up -d` 啟動。驗證：`docker compose logs cloudflared` 出現 Registered tunnel connection、Cloudflare 後台通道狀態 HEALTHY、`docker compose ps` 顯示 `app` 為 healthy
- [ ] 4.4 確認姊妹案既有的 watchtower 真的接管了這兩個新容器。驗證：該 watchtower 的 log 列出 golden 的 image 名稱（這是決策 4 唯一的驗收點——沒接管的話新版本不會自動上線，而且不會有任何錯誤訊息）
- [ ] 4.5 把卡圖灌進 `card-assets` volume（`scp` 到 VPS 後 `docker compose cp` 進容器）。驗證：`curl https://<網址>/api/meta` 的 `assets_installed` 為真

## 5. 上線驗收

- [ ] 5.1 `/api/meta` 的 `version` 等於所推的 tag。驗證：`curl https://<網址>/api/meta`
- [ ] 5.2 從外網（非本機網路）開公開網址完整打完一局，另外各看一眼三種語言的介面與教學對局。驗證：對局可打到結束、卡圖有顯示、三語無缺字
- [ ] 5.3 實地試一次自動更新：推一個新 tag，不碰 VPS，等待 watchtower 的 poll 週期後確認 `/api/meta` 的 `version` 已變。驗證：版本自動變更，全程沒有登入過 VPS
- [ ] 5.4 更新 `TODO.md` §4：記下實際網址、第一個版本號、以及「共用姊妹案 watchtower」這個與 README 原描述不同的決定。驗證：§4 不再把部署列為擱置
