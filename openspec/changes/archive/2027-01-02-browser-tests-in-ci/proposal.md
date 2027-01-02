## Why

`deployment`〈推送標籤後自動更新〉說的是「推送版本標籤**且全套測試通過**」才建置。
CI 跑的不是全套。

量出來的數字：把瀏覽器拿掉跑一次，**808 passed、217 skipped**。全套 1025 條，CI 實際
守住 **79%**，**216 條**從來沒有在發版的路徑上跑過。跑不到的包括
`test_battle_staging.py`（33 條，演出與跳過）、`test_online_ui.py`（16 條，整條連線對戰
介面流程）、`test_phone_layout.py`（10 條，直式手機三條不變式）。

`TODO.md` 原本記的是「58 skipped」——那是 v0.1.x 量的，當時這專案幾乎只有引擎。差了快
四倍，而這個差距是**自己長出來的**：`.github/workflows/test.yml` 第 34 行的註解還寫著
「引擎為純函式、對局可重播，測試不需卡圖與瀏覽器」，寫的時候是真的。

**真正的病根不是少了一個瀏覽器，是少了會叫的東西。** 這些測試用 `pytest.mark.skipif`
在環境缺件時略過，而**略過是綠的**。缺口從 58 長到 216，期間每一次 CI 都是綠燈，沒有
任何一次提醒過誰。只補裝瀏覽器，下一次有人加一種新的環境相依（字型、某個 codec、
某個外部工具）時，同樣的事會無聲地再發生一次。

## What Changes

- CI 的測試環境備妥瀏覽器與其相依（含 **CJK 字型**），讓那 216 條真的跑。
- 訂出規則：**在宣告為完整的測試環境裡，因環境缺件而略過 SHALL 使該次測試失敗。**
  這條才是防止缺口再長出來的東西；裝瀏覽器只是讓它現在就能通過。
- 修掉四個讓「裝個 Chrome 就好」不成立的東西（量到的，見 `design.md`）：
  - `tools/shot.py` 寫死 `APP_PORT, CDP_PORT = 8311, 9311`，而 CI 跑
    `pytest -n auto --dist loadfile`——22 個瀏覽器測試檔會同時跑、互搶同一組埠。
  - `open_app()` 用 `ROOT/.venv/bin/python` 起後端，CI 是 setup-python ＋
    `pip install -e .`，沒有那個目錄。
  - 啟動參數裡**沒有** `--headless`。本機能跑純粹因為那個 binary 是
    `chrome-headless-shell`；GitHub runner 上的 `google-chrome` 是完整瀏覽器，沒有
    顯示器就起不來。
  - 沒有 CJK 字型時整頁是方框。這一條最危險：測試**不會紅**，它會量到另一個版面，
    而 `test_effect_text_wrap`、`test_phone_layout` 量的正是文字撐出來的高度。
- 訂出規則：測試環境 SHALL 能自證字型真的在，而不是假設它在。
- 訂正 `test.yml` 那行已經不成立的註解。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `deployment`：〈推送標籤後自動更新〉的「全套測試通過」補明涵蓋範圍；
  新增〈環境缺件時測試不靜默通過〉與〈介面測試在無人值守環境量到的版面與開發機相同〉。

## Impact

- `.github/workflows/test.yml`：備瀏覽器與字型的步驟、一個「不得有環境性略過」的旗標、
  第 34 行的註解。跑的時間會從 22 秒變成數分鐘——`timeout-minutes: 15` 要重新評估。
- `tools/shot.py`：埠改為不固定、起後端改用當前直譯器、補 `--headless`。
  這三處是所有瀏覽器測試的共用路徑，**改壞了會讓 216 條一起紅**，所以本機要先全綠。
- `tests/`：一條字型自證的測試。
- 不動：任何測試的斷言內容、引擎、前端。這次改的是「測試在哪裡跑」，不是「測什麼」。
