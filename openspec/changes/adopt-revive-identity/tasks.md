## 1. 素材：徽章與字型

- [x] 1.1 產生徽章 SVG（透明底、無外框、兩色斜面八芒星、中心挖空配螺旋，星放大 1.18x），放進 `frontend/`，並在檔頭註解記下幾何參數與「線寬 ≤ 圈距/2」這條約束；驗收：以 104／48／32／24／16 五個尺寸渲染，螺旋在 104 與 48 讀得出是漩渦，16 的八芒星剪影仍可辨識
- [x] 1.2 取得 Oswald 子集並放進 `frontend/fonts/oswald-title.woff2`，把取得指令（`css2?family=Oswald:wght@200..700&text=GASH GOLDEN MEMORIES REVIVE`）寫進 `docs/` 或檔案旁的說明；驗收：`file` 認得是 woff2，且 14 個字都在
- [x] 1.3 放入 `frontend/fonts/OFL-Oswald.txt`（SIL OFL 1.1 全文）；驗收：檔案存在且非空

## 2. 字標與三處標題

- [x] 2.1 在 `style.css` 加 `@font-face` 與 `.wordmark` 及 large／small 兩組尺寸變數（large：徽章 104／GASH 76／副標 23；small：徽章 19／GASH 15／副標 11，三段排成一列）——small 的數字是量過頂列之後定的：頂列固定 36px（8＋19＋8＋1），而 `--cw` 的兩個常數（312／307）裡都包著這個高度，撐高頂列會讓寬螢幕重新開始滾動；三行皆為金色，`GASH` 用 `--gold`，另兩行用 `--gold2`；驗收：兩個尺寸在真畫面上渲染正確
- [x] 2.2 `index.html` 的 `<title>` 改為寫死的 `Gash Golden Memories Revive`，並加入指向徽章的 favicon `<link>`；驗收：載入頁面後分頁標題與圖示都正確
- [x] 2.3 `.brand` 內容換成 small 字標，`aria-label` 取自 `app.title`；移除 `<small data-t="app.remake">`；驗收：點擊仍能回開始畫面，且對戰中仍會先出現離開確認（`nav.home` 的 title 與 `brand-confirm` 流程未斷）
- [x] 2.4 `#start h1` 換成 large 字標，`aria-label` 取自 `start.title`；驗收：開始畫面三語都顯示同一個名稱
- [x] 2.5 三語檔的 `app.title` 與 `start.title` 改寫為描述性的文字替代（不再是三種標題說法），並移除 `app.remake`；驗收：`openspec` 無關，`pytest tests/test_i18n.py` 通過且三語鍵集合一致

## 3. 版權聲明

- [x] 3.1 三語檔新增 `start.disclaimerFan` 與 `start.disclaimerRights` 兩段（權利段含原作標題，各語言用該語言寫法；不含聯絡句）；驗收：三語鍵集合一致
- [x] 3.2 開始畫面主要操作之後加入 `<footer>` 呈現這兩段，並加上樣式；驗收：三語渲染後聲明都在選牌組與開始對戰之下，且未推擠到它們

## 4. 對手改稱 NPC

- [x] 4.1 三語檔 `battle.sideAi` 改名為 `battle.sideNpc`、值改為 `NPC`；`battle.score` 與繁中／英的 `start.lead` 把「AI」改為「NPC」；驗收：三語檔中已無玩家可見的「AI」字樣
- [x] 4.2 `app.js` 的 `sideName()` 改用 `battle.sideNpc`；驗收：對戰畫面與結算畫面顯示「NPC」

## 5. 測試

- [x] 5.1 新增 `tests/test_site_identity.py`：名稱在三語下完全相同；字標帶有取自文本目錄的文字替代且該替代隨語言改變；驗收：新測試通過
- [x] 5.2 於同一檔加入素材與來源檢查：`<head>` 宣告了 favicon 且該檔存在；CSS 中字型來源皆為本站路徑、無外部網域；`OFL-Oswald.txt` 存在；驗收：新測試通過
- [x] 5.3 於同一檔加入聲明檢查：三語開始畫面都看得到兩段聲明，且權利段含該語言的原作標題；`app.remake` 已從三語檔移除；驗收：新測試通過
- [x] 5.4 於同一檔加入稱呼檢查：三語的玩家可見文本中沒有「AI」，對戰與結算畫面顯示「NPC」；驗收：新測試通過
- [x] 5.5 確認既有測試仍綠，特別是 `test_trilingual_ui.py`（頂列高度可能因字標改變）與 `test_no_prose_in_frontend.py`（字標是拉丁字母，不應觸發，但要確認）；驗收：`pytest -q` 全綠
- [x] 5.6 以實拍確認四個尺寸與五種底色（topbar／panel／深分頁／淺分頁／純白）的呈現，並確認徽章與合計攻擊力的星形圖示分得開；驗收：截圖比對無誤
