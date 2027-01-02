## 1. 讓 `open_app()` 在沒有 `.venv`、沒有無頭 binary 的機器上跑得動

- [x] 1.1 `tools/shot.py`：`APP_PORT, CDP_PORT` 改為每次 `open_app()` 現抓兩個空閒埠（`socket.bind(("127.0.0.1", 0))` 取號後立即關閉），寫進模組層的 current 變數；`another_tab()` 改讀該變數，簽名不動。CLI 路徑照舊可用。
- [x] 1.2 `tools/shot.py:145`：後端啟動用 `sys.executable` 取代 `str(ROOT / ".venv/bin/python")`。
- [x] 1.3 `tools/shot.py:149`：Chrome 參數加 `--headless=new`（兩種 binary 共用同一組參數，不分支）。
- [x] 1.4 更新檔頭「前置」說明：`GOLDEN_CHROME` 可指向一般 Chrome，不再只限 `chrome-headless-shell`。
- [x] 1.5 在開發機上跑全套（`GOLDEN_CHROME_LIBS=...`），確認沒有因此變紅——這三處是 216 條共用路徑。（實際：嚴格模式下 **1026 passed, 1 skipped**，1403 秒；1024 是加上本 change 兩條新測試之前的數字。）
- [x] 1.6 另外以一般 Chrome（若機器上有）或至少以 `--headless=new` 實際驗一次 `python tools/shot.py` 仍能出圖。

## 2. 卡圖替身

- [x] 2.1 產一張 370×535 的純色 JPEG 存成 `tools/stub-card.jpg`（自己畫的，非原作素材），檔案盡量小。
- [x] 2.2 新增 `tools/stub_cards.py`：讀 `data/cards.json` 的卡號，把 `tools/stub-card.jpg` 複製成 `frontend/assets/cards/<number>.jpg`（只用 stdlib；已存在的檔案不覆蓋，開發機上誤跑不會蓋掉真卡圖）。
- [x] 2.3 檔頭寫清楚它存在的理由：沒有卡圖時前端走 `HAS_ART` 為假的另一條路，版面量值不同；替身讓 CI 量到玩家看得到的那個版面。

## 3. 略過就紅

- [x] 3.1 `pyproject.toml` 的 `markers` 加上 `allow_skip`。
- [x] 3.2 `tests/conftest.py`：`GOLDEN_REQUIRE_FULL_ENV` 為真時，以 `pytest_runtest_makereport` 的 hookwrapper 把 skipped 翻成 failed，失敗訊息帶原本的略過理由；帶 `allow_skip` 標記者放行。不改任何既有的 `pytest.skip`／`skipif` 寫法。
- [x] 3.3 以 `GOLDEN_REQUIRE_FULL_ENV=1` 在開發機跑全套，逐條判定跳出來的略過。
- [x] 3.4 替與環境無關的略過補 `@pytest.mark.allow_skip("...")`：`test_deck_import.py` 的三處資料狀態略過、`test_content.py` 的「找不到姊妹專案卡表」兩處。
- [x] 3.5 `test_card_face.py` 等量卡圖的測試逐條確認替身是否足夠；量的是素材內容而非版面者，補 `allow_skip` 並寫明。（實測：以 `GOLDEN_ASSETS_DIR` 指向替身跑**全套**嚴格模式，結果與真卡圖**完全相同**——1026 passed, 1 skipped, 1410 秒。沒有一條測的是素材內容，不需要任何豁免。）
- [x] 3.6 新增 `tests/test_full_environment.py` 的一條測試：宣告為完整時斷言 node 在、卡圖已安裝、`CHROME.exists()`（未宣告時略過，並以 `allow_skip` 宣告該略過）。

## 4. 字型自證

- [x] 4.1 `tests/test_full_environment.py` 加一條瀏覽器測試：把兩串字數相同、視覺差異大的 CJK 字串分別畫進 canvas，取 `getImageData` 比對；完全相同即表示漢字落在 .notdef，斷言失敗並說明是字型沒生效。
- [x] 4.2 確認它在開發機上是綠的（`~/.local/share/fonts` 借了 Windows 字型）。
- [x] 4.3 以 `fc-match` 或暫時換掉 `fontconfig` 設定的方式，實際驗一次「沒有 CJK 字型時這條會紅」——不要只靠推理。

## 5. CI

- [x] 5.1 `.github/workflows/test.yml`：加 `sudo apt-get install -y fonts-noto-cjk` 步驟。
- [x] 5.2 加「產生卡圖替身」步驟（`python tools/stub_cards.py`）。
- [x] 5.3 `pytest` 步驟加 `GOLDEN_CHROME`（指向 runner 預裝的 `google-chrome`）與 `GOLDEN_REQUIRE_FULL_ENV=1`。
- [x] 5.4 `timeout-minutes` 15 → 25。
- [x] 5.5 改掉第 34 行那句現在是錯的註解（「測試不需卡圖與瀏覽器」），寫成現況：全套含瀏覽器測試，卡圖以替身補齊，缺件不略過。
- [x] 5.6 確認 `deploy.yml` 透過 `workflow_call` 照舊沿用這一份，不必另外改。

## 6. 文件

- [x] 6.1 `TODO.md` §4 的「CI 沒有瀏覽器」一條改寫為已處理，數字訂正。
- [x] 6.2 `README` 若有提到「測試不需瀏覽器」，一併訂正。
