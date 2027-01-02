# 金色のガッシュベル!! Golden Memories（復刻）

已停服手機遊戲《金色のガッシュベル!! Golden Memories》(Bandai Namco, 2019–2020) 的網頁復刻版：
以 Python 重寫其卡牌對戰規則，單人對 AI 遊玩。規則引擎為唯一權威、純函式、對局可重播。
架構鏡像姊妹專案 `../gash_card_battle`。

- **規格與設計**：`openspec/changes/add-battle-mvp/`。對戰規則、效果 DSL、HP／心之力等數值假設、
  以及逐卡效果的判讀與簡化紀錄，都在該資料夾的 `design.md`、`specs/`。遇到規則疑問以該處與各卡
  `data/cards.json` 的 `effect_ja`（日文效果文，唯一權威）為準。

## 本機開發

需要 Python 3.12+（正式映像檔用 3.14）。建議用 [`uv`](https://docs.astral.sh/uv/) 建虛擬環境：

```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"

# 啟動服務（前端由後端一併托管）
uvicorn golden.api.app:app --reload
# 瀏覽器開 http://127.0.0.1:8000/ ，選牌組後對 AI 開打
```

卡圖（`frontend/assets/cards/<卡號>.jpg`）含版權素材、不提交 git，本機需自行放入；沒有卡圖時
前端會以卡名與數值的文字卡面替代，規則與對戰不受影響。`/api/meta` 的 `assets_installed` 回報是否已放入。

卡圖須**對齊**後才放入：介面會以固定比例在卡圖上取角色頭像、覆蓋卡面印的攻擊力，
而人工裁的截圖縮放與位置都不一致。把原始裁切放進 `frontend/assets/cards-raw/`，再跑

```bash
# 整理過的原檔（見下）：邊距已知，直接回推卡框（給的是 L 頁的，R 頁自動左右對調）
python tools/align_cards.py --margins 0.0054,0.020,0.0246,0.110
# 沒裁過的新截圖：偵測卡框
python tools/align_cards.py
python tools/align_cards.py --check out.png # 先驗：偵測框疊在原圖上，外加 180 張的平均圖
```

`--check` 的平均圖是驗收標準：邊框、角落星框、名稱橫幅若保持銳利就是對齊了，糊掉代表沒有。

`cards-raw/` 的來源是雲端同步夾裡各彈的「第 N 彈回憶」資料夾，檔名即卡號（`01-001L.jpg`）。
那批原檔已於 2026-12-20 就地整理過，所以匯入就是單純複製，沒有改名規則要記：

- 檔名去掉尾端的稀有度後綴（` LR`／` SR`／` L`）——稀有度本來就在 `data/cards.json`。
- 圖裁成「卡框 ＋ 等比例外框」：以卡框高為單位，上 0.020、下 0.110，左右則是 **L 頁
  0.0054／0.0246、R 頁對調**。下緣與左右的值都是量出來的（見下），原檔邊不夠的補黑。
  解析度保留原生，各彈不同（第 1 彈卡框約 536px、第 4 彈以後約 690px）。

下緣 0.110：卡號與稀有度的字底落在卡框下方 0.103〜0.109，十彈一致。

左右為什麼不對稱：卡號是遊戲 UI 畫在螢幕上的，不屬於卡面。見開き左右頁的卡框是鏡像
擺放，卡號卻一律在各半邊的右下，所以卡號相對卡框的位置天生 L≠R——實測差 0.0192 卡框高
（約 10px），跨彈一致（第 1〜4 彈 0.0193／0.0206／0.0212／0.0203）。總寬固定時，卡號離
右緣的距離只由右邊距決定，而右邊距同時決定卡框位置，**卡框與卡號只能擇一對齊**。
2026-12-20 選的是卡號（翻頁時會跳的是它），把差額平分進左右邊距：L/R 的系統性偏差
10.3px → 0.3px，總寬不變，代價是卡框在圖中改成 L/R 各偏一邊約 5px。

因此卡框位置是**算得出來的**，匯入時給 `--margins` 就不必再偵測。這不只是省事：偵測有
±2px 的脾氣，而且對已經裁過的圖答案會變，實測 180 張裡有 64 張會位移到看得出來。
兩種來源也無法靠長寬比自動分辨（原始截圖的 0.6331、0.6406 就落在整理後的區間內），
所以只能由呼叫端明講。改用回推之後平均圖反而更銳利（邊緣能量 9.62 → 10.10）。

因為左右邊距是鏡像的，`--margins` 必須知道頁別，靠的是檔名尾碼——原檔現在**每張都帶 L/R**。
第 5 彈以後本來沒有（如 `05-013.jpg`），2026-12-20 補上了：先用卡框本身判（卡框左右鏡像，
取各張對齊後變異最小的三分之一像素當遮罩、比對 L/R 平均模板），拿第 1〜4 彈 362 張有尾碼的
做 5-fold 交叉驗證全對，再把那 240 張卡面印的卡號排成對照表逐張看過，無一不符。

頁別**不能用卡號奇偶推**：第 1 彈 180 張裡就有 24 張不符（真值來自檔名），`05-023R`／
`05-024L`／`05-029R`／`07-041R` 也都是反的。新截圖若沒有頁別尾碼，要嘛看卡面印的卡號，
要嘛照上面的卡框模板判，別用奇偶。

不在整理範圍、複製時要排除的：帶 `+` 的變體、`Screenshot_*`，以及檔名帶「見開き」的
——那是兩張併成一張的跨頁圖，不是單卡。第 10 彈有三個（`10-005L-006R 見開き.jpg`、異畫的
`10-005L-006R 見開き+.jpg`，以及在兩種畫之間輪播的 `10-005L-006R 見開き.gif`），刻意取成
這個名字，讓它們排在 `10-005L.jpg`／`10-006R.jpg` 旁邊。
那兩張單卡本來是 `Screenshot_*`，其實就是這組見開き拆開的，已改名並一併整理。

## 改版面時先截圖

對戰畫面是疊出來的——合計攻擊力的星芒疊在見開き交界、卡面自己的攻擊力疊在卡圖角落、
卡圖本身又裁過。這些會不會互相蓋掉，只有看畫面才知道，所以動版面前後都該拍一張：

```bash
python tools/shot.py out.png                 # 1440x1000，自動開局打 1 回合
python tools/shot.py out.png w=430 h=932     # 手機直式（最接近原作的畫面比例）
python tools/shot.py out.png 'probe=JSON.stringify(...)'   # 順便量：求值結果會印出來
python tools/shot.py out.png start=0 'before=...'          # 不開局：拍開始畫面／牌組編輯器
python tools/shot.py out.png lang=en          # 指定介面語言（預設照瀏覽器／繁中）
```

光看截圖容易看走眼（插圖區到底切在卡圖的幾分之幾，用眼睛是量不出來的），所以牽涉到
比例的改動要用 `probe=` 把 `getBoundingClientRect` 問出來對數字，而且要跨幾個視窗尺寸
各問一次——卡片下半的高度在字級封頂後就不再長大，同一條規則在不同寬度下的結果並不相同。

需要一份 headless Chrome 與三個系統函式庫，兩者都**不必 root**，取得方式寫在
`tools/shot.py` 的開頭。版面要像什麼樣子，依據是原作實機截圖（`教學2`／`教學3`），
規格記在 `openspec .../specs/battle-ui/spec.md` 的「版面編排比照原作對戰畫面」。

## 牌組

預設牌組在 `data/decks/*.json`，每位角色一套，12 對頁、24 張不重複、每頁都是原生搭檔
（連号 `nL`+`(n+1)R`）。組成原則與為什麼這樣排（心之力門檻 vs 抽到的回合）寫在
`openspec .../design.md` 的決策 15，各有測試釘住。

玩家也能自己組：開始畫面的「以這副為底編輯」／「新建牌組」。自訂牌組存在瀏覽器的
localStorage（本專案沒有帳號系統），開局時整副隨請求送給後端再驗一次——規則權威在引擎，
前端的即時檢查只是回饋。要換裝置就用編輯器裡的「匯出／匯入」。見決策 16。

## 介面語言

介面與卡片內容有**繁體中文、日文、英文**三種。切換鈕在頂列——頂列在四個畫面都在，所以
一個入口就到得了每一個；選擇記在 localStorage 的 `golden.lang.v1`。切語言不重新載入、
也不中斷對局：換的只是呈現，不是對局（有測試釘住「同種子同選牌序列，三種語言打出來
完全相同的一場」）。

文本分兩層，都是純資料：

- **介面文字**：`frontend/i18n/<語言>.json`，一鍵一句。`frontend/index.html` 用
  `data-t`（以及 `data-t-title`／`data-t-ph`／`data-t-aria`）標哪個元素放哪個鍵。
  帶數值的句子一律是「模板 + 具名插值」（`{who}`／`{atk}`），語序由各語言的模板自己決定。
- **卡片內容**：`data/cards.<語言>.json`，卡名與效果文，外加角色名、能力名、屬性名三張
  共用對照表（底線開頭的保留鍵）。**沒有 `cards.ja.json`**：日文不是譯文而是權威資料
  本身（`data/cards.json` 的 `name_ja`／`effect_ja`／`text_ja`）。查無譯文時回退到日文原值。
- **數值圖示的對應表**：`frontend/i18n/<語言>.json` 的 `icon` 區塊。效果文裡的 HP、心之力、
  攻擊力、盾與 SET 照原作畫成圖示，而「哪一段寫法算哪個數值」各語言不同（心／心之力／
  heart power），所以那是文本不是程式。同一區塊也放每個圖示的可讀名稱（滑鼠提示與朗讀用）。
  同一區塊另有兩張上色表：`icon.delta` 管帶正負號的增減數字（`+N` 綠、`-N` 紅），
  `icon.keyword` 管詞本身（「金色回憶」綠、屬性名水藍）——都是照原作卡面量的。
  格式、排除清單與上色規則的理由都寫在該區塊的 `_note` 裡。

規則層不送成句：引擎與 API 回報的是 `{code, values}` 這種結構化理由，句子在前端才組出來。
這條是刻意的，否則日英介面要嘛看到中文、要嘛什麼都看不到。

**新增第四種語言只需要新增文本，不必改程式**（有測試釘住這件事）：

1. 複製 `frontend/i18n/zh-TW.json` 成 `frontend/i18n/<語言>.json` 逐鍵翻譯，其中 `lang.name`
   寫該語言自己的語言名（英文選單裡該寫 English 而不是「英文」）。可用語言是掃這個資料夾
   得出的，放進去就會出現在切換鈕上。
2. 複製 `data/cards.zh-TW.json` 成 `data/cards.<語言>.json` 逐卡翻譯。同樣是掃出來的。
   還沒翻完時在檔案頂層留 `"_incomplete": true`：測試會放行還沒填的欄位，但仍然要求檔案
   形狀與 `cards.zh-TW.json` 一致（卡號不得多也不得少），而旗子過期沒拿掉也會紅。
3. 第 1 步那份文本裡的 `icon.rules`、`icon.delta`、`icon.keyword` 要改成**該語言自己的
   寫法**，`icon.name` 也一樣。其中 `icon.keyword` 的屬性名要與第 2 步那份卡片資料的
   `_attributes` 用同一個譯法（測試會對帳）。
   沒改也不會壞：對應表對不上就一個圖示都不出，那個語言照原樣顯示純文字——
   這是刻意的退路，可以一種語言一種語言地開。改好了圖示就自己出現，不必動程式。
   `tests/test_stat_icons.py` 會逐張卡比對三種語言的圖示種類與數量是否相同（現況
   每種語言各 314 個圖示、120 綠 32 紅的數字、5 處綠詞 23 處水藍詞），
   並且挑出表裡不會生效的規則。

`data/cards.en.json` 另外帶兩張對照表：`_coined` 是查不到出處、由本專案另訂的譯名
（各附「為什麼查無」），`_sourced_as` 是查得到但日文寫法不同的（附對方的寫法）。
`tests/test_content.py` 拿 193 個專有名詞逐一對帳，漏列或謊報都會紅。

五個數值圖示是本專案自己畫的 SVG（`frontend/icons.js`），**不是從卡圖裁的**：卡圖是另行
提供的素材，執行環境可以根本沒裝，裁出來的圖示會跟著消失，效果文就變成一排空洞。形狀與
顏色照原作卡面逐一量過，量法、取樣卡號與色值見 `docs/icons-ja.md`。

## 測試

```bash
pytest -q                      # 全套（引擎規則、逐卡效果、AI、API 整合、介面版面）
pytest -q -m "not slow"        # 跳過會開瀏覽器的那些（約 20 秒 vs 23 分鐘）
pytest -n auto --dist loadfile # 多行程平行（CI 用法）
```

引擎為純函式、對局以固定 seed 可完整重播，所以規則那一半不需卡圖也不開瀏覽器。
但**約五分之一的測試要開瀏覽器**（22 個檔）：版面不變式（各區域固定高度、對頁保留到
下次選牌、候選補空位不往前遞補）只有在真的瀏覽器裡量 `offsetHeight` 與 DOM 才看得見，
用眼睛看截圖是看不出「某一塊多包了一行」的。那些掛 `slow` 標記，缺 headless Chrome 時
自動略過（取得方式見 `tools/shot.py` 開頭）。

開發機上略過是方便，在 CI 上不是：**略過是綠的**，所以「CI 沒有瀏覽器」這件事曾經從
58 條長到 216 條都沒人發現。現在 CI 會跑全套——指向 runner 預裝的 Chrome、裝
`fonts-noto-cjk`、用 `tools/stub_cards.py` 鋪卡圖替身（同尺寸的純色圖；有沒有卡圖是兩種
版面），並帶 `GOLDEN_REQUIRE_FULL_ENV=1`：在那個變數下，任何因環境缺件而來的略過都算
失敗（見 `tests/conftest.py`）。與環境無關的略過要在測試上標
`@pytest.mark.allow_skip("理由")`。

## 角色與牌組

角色在 `data/characters.json`：每位角色有**基本 HP**（賈修／布拉葛／黃雷 150、蒂歐／凱喬美 100）。
卡片本身沒有基本 HP；一副牌組的初始 HP = 角色基本 HP + 每張金色化卡 +4（本復刻拿掉練級要素，
所有卡固定金色化 → 24 張全金 = +96，故 246 / 196）。

每位角色還有**能力**（魔物側與搭檔側各一組清單），一副牌組各掛一個，於對戰開始時／每回合開始時／
開牌後發動。能力與卡片效果共用同一套效果 DSL，日文原文為權威，逐字轉錄見 `docs/skills-ja.md`。

預設牌組在 `data/decks/*.json`，每套指定一位角色（`character`）、兩個能力（`skills`）＋ 12 個
「頁面」(見開き，左右兩張同色回憶)。組牌規則（選定角色後只能用該角色的星框專用卡＋圓框通用卡、
能力每側至多一個且須屬於該角色、左右同色、連號 +2、指定頁面 R3〜R9／FR）由
`src/golden/engine/deck.py` 驗證。新增牌組照既有檔案格式即可，卡號需存在於 `data/cards.json`。

## 資料與版權

- `data/cards.json`：依第 1 彈卡圖與 `卡池LR.jpg` 轉錄的真實卡，日文效果文 `effect_ja` 為權威；
  `data/cards.zh-TW.json` 與 `data/cards.en.json` 僅供顯示，不作實作依據（見上節）。
  轉錄時的簡化與判讀都記在 `openspec .../design.md`。
  第 1 彈 **180 張的效果全部實作完畢**（2026-12-20）；卡面寫「効果なし」的卡與「還沒實作」
  是兩回事，由 `cards.NO_EFFECT_JA` 區分，`Card.implemented` 兩種未實作都認得。
- **`data/house-rules.json`：唯一一處「編出來的數字」**。原作的会心（クリティカル）率、
  会心倍率與回避率停服後查不到（教學圖全部查過都沒有），而第 1 彈有 5 張卡與一個角色能力
  依賴它們。折衷做法是機制照做、數字集中在這一個檔並在檔內明說是自訂的；要調整只改這裡，
  引擎不內建預設值，`/api/meta` 會帶 `invented: true` 把這件事講給介面聽。
  見 `openspec .../design.md` 決策 13。其餘所有數值都有卡面或教學圖當權威來源。
- 卡圖與卡片文字為原作著作權素材，僅供此復刻的對戰呈現；散布範圍請自行斟酌，映像檔與 repo 都不含卡圖。

## VPS 部署（長期常駐）

push 一般 commit 只跑測試；打版號 tag 才建置映像檔並推上 GHCR。**CI 只負責 build + push image，
不會也不需要連進 VPS**——VPS 上的 watchtower 容器定期檢查 GHCR 有無新版、自動拉取重啟。
**本專案的 `docker-compose.yml` 裡沒有 watchtower**：它與姊妹專案 `../gash_card_battle` 跑在同一台 VPS，
那邊已經有一個在跑，而 watchtower 以 label 而非 compose 專案篩選容器，同一台機器上跑兩個會互相搶著更新與清理。
我們的兩個服務帶著 `com.centurylinklabs.watchtower.enable=true`，由既有的那一個接管。
部署到一台還沒有 watchtower 的機器時，照 `../gash_card_battle/docker-compose.yml` 補一份進來。
對外連線走 **Cloudflare Tunnel**：VPS 上的 `cloudflared` 主動建立 outbound 連線，不需開放任何 inbound 埠。

**已知限制**：對局狀態存在單一行程記憶體，服務 MUST 只跑單一 uvicorn 行程（不可多 worker／多 replica）；
每次部署重啟 `app` 容器，當下進行中的對局都會消失——這也是用「打 tag」而非「每次 push」觸發建置的原因。
連線對戰的房間與牌桌同樣存在那個行程裡，所以換版前請先確認 `GET /api/online` 回報 0（見〈發布新版本〉）。
`cloudflared` 重啟不影響對局。

### 一次性設置

1. **(VPS) 安裝 Docker**（含 compose plugin）：
   ```bash
   curl -fsSL https://get.docker.com | sh
   mkdir -p /opt/golden-memories
   ```

2. **(Cloudflare) 建立通道**：Zero Trust → Networks → Tunnels → Create a tunnel，類型 **Cloudflared**，
   名稱自訂（如 `golden-memories`）。安裝頁面會顯示含 token 的指令，**只複製 token**（`eyJ` 開頭那串）；
   不用照它在 VPS 安裝，連接器由 compose 的 `cloudflared` 容器執行。新增 Public Hostname：
   Subdomain（如 `golden`）、你的 Domain、Service Type `HTTP`、URL `app:8000`。

3. **(VPS) 寫入通道 token**（不留 shell history、`.env` 僅自己可讀）：
   ```bash
   cd /opt/golden-memories
   (umask 077; read -rsp 'Tunnel token: ' t; echo; printf 'TUNNEL_TOKEN=%s\n' "$t" > .env)
   ```
   沒有 `.env` 時 `docker compose` 會直接報錯，提示缺少 `TUNNEL_TOKEN`。

4. **(本機) 把 `docker-compose.yml` 傳到 VPS**（VPS 不需要整份原始碼，服務本體從 GHCR 拉映像檔）：
   ```bash
   scp docker-compose.yml youruser@your-vps-ip:/opt/golden-memories/
   ```
   這是手動複製的快照，之後改了 `docker-compose.yml` 要重新 `scp` 並在 **(VPS)** `docker compose up -d` 套用。
   `docker-compose.yml` 裡 `app` 的 image 名稱預設 `ghcr.io/parameciumvance/golden_memories`，
   若你的 GHCR 命名空間不同請先改那一行。

5. **確認 GHCR 映像檔可被拉取**：本 repo 為 public，首次建置後到
   `https://github.com/<你的帳號>?tab=packages` 把 package 也設為 public，VPS 就不需要登入 GHCR。
   （若改為 private，拉取的是那台機器上既有的 watchtower，要在**它的** compose 裡掛
   `${HOME}/.docker/config.json`，並在 VPS 上先 `docker login ghcr.io`。）

6. **(VPS) 啟動服務**：
   ```bash
   cd /opt/golden-memories
   docker compose up -d
   docker compose logs -f cloudflared   # 出現 Registered tunnel connection 即通道已連上
   ```
   Cloudflare 後台通道狀態變 HEALTHY 後即可開你設定的公開網址。之後既有的 watchtower 會自動更新到新版本——
   第一次部署完要確認這件事真的發生：`docker logs <那個 watchtower 容器>` 應該列得到本專案的 image 名稱。
   沒接管的話新版本永遠不會上線，而且**不會有任何錯誤訊息**。

7. **(VPS) 放入卡圖**（映像檔不含卡圖，需手動灌進 `card-assets` volume）：
   ```bash
   # 本機：把卡圖送到 VPS
   scp -r frontend/assets/cards youruser@your-vps-ip:/tmp/golden-cards
   # VPS：複製進執行中的 app 容器掛載的 volume
   cd /opt/golden-memories
   docker compose cp /tmp/golden-cards/. app:/app/assets/cards/
   docker compose restart app     # 可選；服務會即時讀到新檔，重啟只為確保 assets_installed 回報更新
   ```
   以 `curl https://<你的網址>/api/meta` 的 `assets_installed` 確認已放入。卡圖含版權素材，請自行斟酌散布範圍。

### 發布新版本

開發在 `dev` 分支（每個 change 從 `dev` 開 feature 分支，做完併回 `dev`）；`main` 只放已發布版本。
定版時在 `dev` 跑全套測試，併入 `main`、打 tag：

**推 tag 前先看一眼 `curl https://<你的網址>/api/online`。** 換版會重啟 `app`，而進行中的房間
存在那個行程的記憶體裡——回報的人數不是 0，就表示現在有人正在對打，而他們會在畫面上
看到連線中斷、重連之後房間已經不在了。等它回到 0 再推。

```bash
git switch main && git merge --no-ff dev
git tag v0.1.0
git switch dev && git merge --ff-only main
git push --atomic origin main dev v0.1.0
```

推 tag 後 GitHub Actions 先跑全套測試，通過才建置映像檔、推上 GHCR `:tag` 與 `:latest`，並建立 GitHub Release；
測試失敗則不建置、線上維持原版本。tag 名稱即版本號，CI 以 build arg `GOLDEN_VERSION` 帶進映像檔，
`/api/meta` 的 `version` 回報它——部署後查該欄位即可確認新版是否上線。VPS 上的 watchtower 最慢約 5 分鐘內
自動更新；想立刻生效可在 **(VPS)** `docker compose pull && docker compose up -d`。

### 相依與 CI 的安全設定

- **token 權限**：`test.yml` 宣告 `contents: read`；`deploy.yml` 預設 `permissions: {}`，只有建置 job 有
  `contents: write`、`packages: write`。
- **action**：一律以 commit SHA 引用，後面註解版本號。
- **Python 相依**：`requirements.lock`（映像檔）與 `requirements-dev.lock`（CI）由 `pyproject.toml` 產生、帶 hash，
  安裝時 `--require-hashes`。改了相依後重新產生（需 `pip install pip-tools`）：
  ```bash
  pip-compile --generate-hashes --strip-extras --allow-unsafe --all-build-deps -o requirements.lock pyproject.toml
  pip-compile --generate-hashes --strip-extras --allow-unsafe --all-build-deps --extra dev -o requirements-dev.lock pyproject.toml
  ```
- **映像檔**：`Dockerfile` 基底映像檔釘 digest；`cloudflared` 維持 `:latest` 由 watchtower 自動更新。
  （watchtower 本身不在本專案的 compose 裡，它的版本釘選在姊妹專案那一份。）升級由 **Dependabot**
  （`.github/dependabot.yml`）每週開 PR 到 `dev`，看過再合併。
