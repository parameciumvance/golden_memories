## Context

見 proposal.md —— Why。這裡只記實作要面對的現狀。

瀏覽器測試全部走 `tools/shot.py` 的 `open_app()`：它自己起一個 uvicorn、自己起一個
Chrome、用 CDP 連上去量版面。測試本身不重寫啟動流程（這是刻意的，見該函式的 docstring），
所以「讓 CI 跑得動瀏覽器測試」幾乎等於「讓 `open_app()` 在 CI 跑得動」。

量到的現狀：

| 事實 | 值 |
|---|---|
| `shot.py:49` | `APP_PORT, CDP_PORT = 8311, 9311`（模組層常數，`another_tab()` 也讀它） |
| `shot.py:145` | 後端以 `str(ROOT / ".venv/bin/python")` 啟動 |
| `shot.py:149` | Chrome 參數裡**沒有** `--headless` |
| 卡圖 | 180 張，全部 **370×535**；`.gitignore` 排除 `frontend/assets/cards/` |
| 卡圖 URL | `views.py:155` 寫死 `/assets/cards/{number}.jpg` |
| 有無卡圖的版面 | 不同：`.art.hasimg` 另有 `max-height`，`.artimg{width:100%}` 的高度取自圖的原寸比例 |
| CI | `ubuntu-latest`、`timeout-minutes: 15`、`pytest -n auto --dist loadfile` |
| 環境缺件造成的略過 | 遍佈 22 個檔，形式有 `skipif(not CHROME.exists())`、`except BrowserUnavailable: skip`、`skipif(which("node") is None)`、`skip("卡圖未安裝")` |

還有一類略過**與環境無關**，不該被這次的機制波及：
`test_deck_import.py` 的「目前所有能力都已實作」、`test_content.py` 的「找不到姊妹專案卡表」。
前者是資料狀態，後者是刻意不要求 CI 有姊妹 repo。

## Goals / Non-Goals

**Goals:**

- CI 實際執行那 216 條瀏覽器測試，且量到的版面與開發機相同。
- 環境缺件造成的略過在 CI 會紅；新長出來的環境相依預設也會紅。
- 不新增 Python 相依（`requirements-dev.lock` 是 `--require-hashes`，多一個套件就多一輪 hash 維護）。

**Non-Goals:**

- 不改任何前端／引擎行為，不調整任何既有斷言的期望值。測試若因此變紅，那是它本來就在量的東西在 CI 與開發機不一致，要修的是環境而不是斷言。
- 不把卡圖放進 repo 或映像檔（`design 決策 6` 的既有決定不動）。
- 不追求「CI 與開發機像素相同」——只要**版面量值**相同。字型版本不同會讓像素不同，這是可接受的。

## Decisions

### 1. 埠改為開機時現抓，而不是隨 worker 編號推算

`-n auto --dist loadfile` 會同時跑 22 個檔，固定的 8311/9311 必然撞。

選現抓（`socket.bind(("127.0.0.1", 0))` 取號、立刻關掉、拿去啟動）而不是 `8311 + worker_index`：
後者要先認得 `PYTEST_XDIST_WORKER`，而 `shot.py` 是 CLI 工具、不該認得 pytest；而且推算出來的
埠一樣可能撞上機器上別的東西——開發機上就有兩個 uvicorn 長期在跑（8000、8002）。現抓有
「抓到與實際啟動之間有空窗」的競態，但視窗是毫秒等級且兩端都在本機，比固定埠安全得多。

`another_tab()` 讀的是模組層 `CDP_PORT`。改法是 `open_app()` 把這一輪的兩個埠寫進一個模組層
的 current 變數，`another_tab()` 讀它——不動它的簽名（測試在用）。一個行程同時只有一個
`open_app()`，xdist 的 worker 也是一個行程跑一條測試，所以這不是共享狀態的坑。

### 2. 後端用 `sys.executable` 起，不要寫死 `.venv`

CI 沒有 `.venv`（`pip install` 直接裝進 runner 的 Python）。`sys.executable` 在開發機上就是
`.venv/bin/python`，行為不變；在 CI 上是 runner 的直譯器。比「找不到 `.venv` 就退回 `python3`」
簡單，也不會在開發機上意外退回系統 Python。

### 3. 一律加 `--headless=new`，瀏覽器用 runner 預裝的 Chrome

本機能跑只因為 binary 是 `chrome-headless-shell`——那支無論如何都是無頭的，所以少這個參數
看不出來。換成一般 Chrome 就會要開視窗，在沒有 X 的 runner 上直接死。

`ubuntu-latest` 預裝 `google-chrome-stable`，所以 CI 只要 `GOLDEN_CHROME=$(which google-chrome)`，
不必 `pip install playwright`（那會動到 `--require-hashes` 的 lock 檔）也不必 apt 裝 chromium
（24.04 的 `chromium` 套件是 snap 包裝，在 runner 上常出事）。

`chrome-headless-shell` 收到 `--headless=new` 會忽略它，所以不分支判斷、兩邊都加同一組參數
——分支判斷等於「開發機跑的是另一組參數」，那正是這個 change 要消滅的東西。

### 4. 卡圖在 CI 用「替身」，而不是讓 CI 量沒有卡圖的版面

沒有卡圖時前端走另一條路（`HAS_ART` 為假、`.art` 不加 `hasimg`），插圖區高度與其下效果框的
高度都不同。CI 若照這樣量，216 條是跑了，量的卻是一個玩家看不到的版面。

替身＝一張我們自己畫的 370×535 純色 JPEG，複製成 180 個卡號檔名。因為 `.artimg` 是
`width:100%`、高度由原寸比例決定，只要尺寸對，版面量值與真卡圖**完全相同**。

不用 PIL 即時產生（CI 的 lock 檔裡沒有 PIL，而為了替身去加一個相依不划算），改成 repo 裡
放一張 `tools/stub-card.jpg`（幾 KB，自己畫的，沒有版權問題），CI 用一支工具把它複製 180 份。
複製是 stdlib，誰都跑得動。

`.gitignore` 排除的是 `frontend/assets/cards/`，替身的來源檔放在 `tools/` 下，不受影響。

### 5. 「略過就紅」預設全面開啟，例外要寫在測試旁邊

做法：`GOLDEN_REQUIRE_FULL_ENV=1` 時，conftest 把**任何** skipped 的報告翻成 failed，
並把原本的略過理由放進失敗訊息。不改任何一處既有的 `pytest.skip`／`skipif` 寫法——
要改 130 處的專案，下一個人就會忘記改第 131 處。

例外用 `@pytest.mark.allow_skip("<為什麼這條的略過是對的>")` 宣告，宣告在測試自己身上。
選這個而不是「conftest 裡列一份允許略過的 nodeid 清單」：清單離測試很遠，改名就失效，
而且讀測試的人看不到自己正被豁免。

預設是拒絕（沒宣告就紅），所以下一種環境相依長出來時，CI 第一次就會說話——這正是
〈環境缺件時測試不靜默通過〉要的。

開發機不設這個變數，略過照樣只是略過。

### 6. 字型要自證，而且證據是像素

缺 CJK 字型最麻煩的地方是**不會紅**：頁面照樣渲染、測試照樣跑完，只是每個漢字都變成
同一個 .notdef 方框，於是量到另一套換行與高度。

自證方法：把兩串視覺差異很大、**字數相同**的 CJK 字串分別畫進 canvas，取像素比對。
字型在，兩張圖必然不同；字型不在，兩串都是同一個方框重複 N 次，兩張圖**逐像素相同**。
不量寬度（兩串等寬是常態）、不讀 `document.fonts`（回報的是「有沒有載到」而不是「漢字有沒有字形」）。

CI 用 `sudo apt-get install -y fonts-noto-cjk` 補字型（runner 有免密碼 sudo）。
Dockerfile 不動——生產環境不跑測試，而線上的字型由前端自帶的子集字型處理。

### 7. 一個 job，不拆

拆成「快測」與「瀏覽器測」兩個 job 能早十幾秒看到引擎測試的結果，代價是 deploy 的
`needs:` 要列兩個、失敗要看兩個地方。以現在的規模（全套在 4 個 worker 上約 6～8 分鐘）
不值得。

`timeout-minutes` 從 15 提到 25：瀏覽器測試在開發機上序列跑是 23 分鐘，`-n auto --dist loadfile`
之後最長的檔（`test_battle_staging.py`，33 條）決定牆鐘時間，估 4～6 分鐘。15 分鐘大概夠，
但超時在發版路徑上是一個假的紅燈，留足餘裕比準確估計重要。

## Risks / Trade-offs

- **替身卡圖讓某條「量卡圖內容」的測試變紅** → 真有的話，該測試量的是原作素材而不是版面，
  給它 `allow_skip` 並在理由裡寫明；`test_card_face.py` 那 11 條要逐條確認後再下結論。
- **現抓埠的競態** → 取號到啟動之間若被別人搶走，`wait_http` 會判定「後端沒起來」而丟
  `BrowserUnavailable`，在 CI 是紅的。重試一次即可，但先不做：若真的偶發再加，不要為了
  想像中的機率先寫重試。
- **CI 上 216 條各自起一次 Chrome＋uvicorn** → 這是既有設計（每條測試一個乾淨的後端），
  不在這次改。若 CI 時間變成問題，再談共用。
- **`allow_skip` 被當成萬用擋紅符** → 它要求寫理由，且理由會在程式碼審視時被看到；
  這靠的是習慣不是機制，接受。
- **runner 預裝的 Chrome 版本會自己升** → 版本跳動可能讓某次渲染有微小差異。量的是版面
  不是像素，容忍度夠；真的炸了再釘版本（那時才需要 playwright）。

## Migration Plan

1. 先改 `shot.py` 三處（埠、直譯器、`--headless=new`），在開發機上跑全套確認 **1024 passed**
   不變——這三處是 216 條共用的路徑，改壞會全部一起紅。
2. 再加 conftest 的「略過就紅」與字型自證測試，在開發機上用
   `GOLDEN_REQUIRE_FULL_ENV=1` 跑一次，把跳出來的略過逐條判定（補 `allow_skip` 或視為真缺口）。
3. 最後動 `.github/workflows/test.yml`。CI 第一次一定會出事（字型、卡圖、埠總有一個沒想到），
   所以放在最後：前兩步的結果在開發機上就驗得完。

回退：三步都是獨立的 commit，workflow 那一步單獨 revert 就回到現況（綠燈但只跑 79%）。
