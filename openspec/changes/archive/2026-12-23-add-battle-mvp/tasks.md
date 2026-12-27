## 1. Python 專案骨架（鏡像 ../gash_card_battle）

- [x] 1.1 建立 `pyproject.toml`（name=golden-memories、py>=3.12、deps: fastapi+uvicorn、dev: pytest/pytest-xdist/httpx/pillow；`[tool.setuptools.packages.find] where=["src"]`）與 `src/golden/__init__.py`，以 `pip install -e .[dev]` 成功、`python -c "import golden"` 無誤來驗證
- [x] 1.2 建立 `src/golden/paths.py`（`__file__` 推 repo 根、定位 `frontend/`、`data/`；卡圖目錄取環境變數 `GOLDEN_ASSETS_DIR` 優先、否則退回 `frontend/assets/`）與 `version.py`（`GOLDEN_VERSION` env → `git describe` → `"dev"`），以單元測試斷言路徑解析與版本回退順序來驗證
- [x] 1.3 建立 `.gitignore`（含 `frontend/assets/cards/`、`__pycache__`、`build/`、`.env`、`test-results/`）與 `tests/` 骨架，以 `pytest -q` 可執行（即使 0 test）來驗證

## 2. 卡片模型與資料驗證

- [x] 2.1 定義 `data/cards.json` 卡片 schema（`number,name_ja,color,atk,rarity,exclusive,character,attribute,effect_ja,effect_icon,effects,page_lock,golden,notes`）與 `engine/cards.py` 載入器，以單元測試對樣本卡檢查必填欄位、缺漏回報來驗證
- [x] 2.2 實作 `engine/deck.py` 頁面與牌組模型及組牌驗證（左右同色、連號 +2 旗標、R7/FR 指定頁面、角色歸屬），以單元測試覆蓋「同色接受／紅藍拒絕／指定頁面違規拒絕／他角色專用卡拒絕」來驗證
- [x] 2.3 建立 i18n 文字檔（`data/cards.zh-TW.json` 等，僅顯示用，不作實作依據），以檢查腳本斷言每張卡的 i18n key 齊備來驗證

## 3. 卡片內容轉錄與卡圖資產

- [x] 3.1 從 `卡池LR.jpg` 及第1彈卡圖轉錄至少 20 張真實卡進 `data/cards.json`，以日文效果文為權威、涵蓋攻擊力增減/心之力增減/直接傷害/盾/SET 各型別，以檢查腳本斷言「卡數 ≥ 20 且五種效果型別各至少一張」來驗證
- [x] 3.2 從 Google Drive 參考資料夾下載所納入卡片卡圖，放入本機 `frontend/assets/cards/<卡號>.jpg|webp`（不提交 git），以腳本比對「每張納入卡都有存在的卡圖檔」來驗證
- [x] 3.3 建立至少兩套預設牌組 `data/decks/*.json`，以組牌驗證（任務 2.2）對每套全綠通過、且頁面數足以支撐 10 回合來驗證

## 4. 對戰引擎（Python，唯一規則權威）

- [x] 4.1 實作 `engine/state.py` 對戰狀態與 `engine/engine.py` 初始化（HP 由牌組計算含金色化、心之力、回合數、seeded RNG 決先攻）。引擎純邏輯、不碰 I/O；以單元測試斷言「初始狀態正確」且「同 seed 重跑整場結果完全相同」來驗證
- [x] 4.2 實作回合推進與先攻/後攻交替、每回合開始心之力 +1，以單元測試斷言多回合交替與心之力遞增來驗證
- [x] 4.3 實作效果樹/DSL 解讀器 `engine/effects/`（timing/condition/target/action 各型別、perN、幸運/不幸與 guaranteeLucky），以單元測試逐一覆蓋各 action 型別與「條件不滿足則不發動」來驗證
- [x] 4.4 實作回合結算順序（先效果左→右→後效果→先攻擊→後攻擊→先SET→後SET）與攻擊/直接傷害/盾抵銷/盾回合結束清除，以單元測試用固定頁面重現逐步結算來驗證
- [x] 4.5 實作 SET 延遲結算與覆蓋（條件滿足的回合結束才發動、新 SET 覆蓋舊 SET），以單元測試覆蓋「延遲發動」與「覆蓋」兩情境來驗證
- [x] 4.6 實作勝負判定（HP 歸零即時敗北並中止後續結算、10 回合後比 HP、平手），以單元測試覆蓋三種結束情境來驗證
- [x] 4.7 引擎輸出結構化事件序列與「可選動作 / 提交動作」介面，以單元測試斷言事件對應狀態變化、非法動作被拒來驗證
- [x] 4.8 為每張非香草卡補一個「依日文效果文」的行為測試（驗可觀察結果、涵蓋條件成立/不成立與幸運/不幸分支），以這些測試全通過來驗證

## 5. AI 對手（src/golden/npc/）

- [x] 5.1 實作 `npc/` 每回合從可選回憶以啟發式（可發動有利效果、預期傷害）選一組合法頁面，以單元測試斷言「有可發動有利效果時不純隨機、且必為合法選擇」來驗證
- [x] 5.2 以一支自我對戰腳本（玩家側用簡單策略）連跑多場，斷言每場都跑到明確勝/負/平且不中斷來驗證

## 6. FastAPI 服務（src/golden/api/）

- [x] 6.1 實作 `api/app.py`：建立對局（指定牌組、對手為 npc）、查詢視角快照、提交玩家動作並回傳更新快照與事件；引擎為唯一權威、非法動作回錯誤，以 httpx 針對各端點的整合測試來驗證
- [x] 6.2 實作 `api/views.py` 視角過濾（對手隱藏資訊不出現在回傳），以整合測試斷言回傳快照不含對手未公開資訊來驗證
- [x] 6.3 實作 `/api/meta`（回報 `version` 等）與以 `StaticFiles` 托管 `frontend/` 與卡圖（`GOLDEN_ASSETS_DIR`），以整合測試斷言 `/api/meta` 回報版本、首頁與卡圖路徑可取得來驗證

## 7. 對戰網頁前端（frontend/，由後端托管）

- [x] 7.1 建立 `frontend/{index.html,app.js,style.css}` 與對戰畫面佈局（上對手/下我方：HP、心之力、回合數、先後攻、雙方開啟頁面的卡圖/名稱/攻擊力/效果），以瀏覽器載入一場對局時各資訊正確顯示來驗證
- [x] 7.2 實作玩家選牌操作（每己方回合從可選回憶擇一確認後，呼叫 API 續結算），以手動點擊走一回合確認流程正確來驗證
- [x] 7.3 實作結算回饋（讀 API 事件序列顯示效果發動/傷害/SET 的日誌或數值提示）與首頁版本顯示，以一回合造成傷害時畫面出現對應回饋來驗證
- [x] 7.4 實作單人流程（選牌組 → 對 AI → 勝負結果 → 重新開始），以手動從選牌組玩到結果再重開一局來驗證

## 8. 容器化與 CI/CD（鏡像 gash）

- [x] 8.1 產生 `requirements.lock`（含 hash）並撰寫 `Dockerfile`（python slim 釘 digest、`--require-hashes` 安裝、editable 安裝自身、`ARG/ENV GOLDEN_VERSION`、`CMD uvicorn golden.api.app:app`），以 `docker build` 成功且容器內 `/api/meta` 可回應來驗證
- [x] 8.2 撰寫 `docker-compose.yml`（`app` 單行程 + healthcheck `/api/meta`、`cloudflared` tunnel、`watchtower` 自動更新；卡圖 volume），以 `docker compose config` 通過與本機 `docker compose up` 起得來來驗證
- [x] 8.3 撰寫 `.github/workflows/test.yml`（push/PR 到 main、dev 跑 pytest）與 `deploy.yml`（push `v*` tag → 測試 → build → 推 GHCR `:tag` 與 `:latest`），以 workflow YAML 經 lint/`act` 或 CI 首次綠燈來驗證

## 9. VPS 部署與交付

- [x] 9.1 撰寫 `README.md`（本機開發 `uvicorn golden.api.app:app --reload`、測試指令、VPS 一次性設置：Cloudflare Tunnel token/`.env`、卡圖 volume 放入、必要時 `docker login ghcr.io`；發版=打 `v*` tag、watchtower 自動更新；資料/卡圖來源與版權說明、已知假設指向 design.md），以依 README 步驟可在本機起服務並遊玩來驗證
- [x] 9.2 端到端手動對戰一整場（含 SET、盾、幸運/不幸、直接傷害至少各觸發一次），確認規則表現符合 spec、`/api/meta` 版本正確、無主控台錯誤
  <!-- 以 TestClient 走真實 HTTP 堆疊跑完整場：四機制（direct_damage/luck/set_fired/盾抵銷）在 seed 0 即全數觸發，對局正常結束、非法選頁回 400、/api/meta 版本正確回報；app.js 語法正確且無 console.error/warn 路徑。瀏覽器主控台的實機確認因內建瀏覽器無法開啟本機 localhost 伺服器，建議使用者在自己瀏覽器開 devtools 走一回合確認（流程見 README）。 -->
- [ ] 9.3 與使用者確認 VPS ingress（Cloudflare Tunnel 或既有 Caddy）後，推送首個 `v*` tag 觸發 CI 發佈，確認 VPS 自動更新到該版本且可經公開網址遊玩，並把網址交付使用者

## 10. 角色系統（見 design 決策 11）

- [x] 10.1 建立 `data/characters.json`（賈修/布拉葛/黃雷 基本 HP 150、蒂歐/凱喬美 100）與 `engine/characters.py` 載入器，以單元測試斷言必填欄位、重複 id/角色名回報來驗證
- [x] 10.2 把基本 HP 從卡片移到角色：移除 `RARITY_BASE_HP`，`Deck` 必填 `character`，初始 HP = 角色基本 HP + 每張金色化卡 +4，以單元測試斷言「換角色即換 HP」與「全金色化 12 頁 = 150+96 / 100+96」來驗證
- [x] 10.3 金色化固定啟用（練級要素拿掉）：卡片資料未標 `golden` 時預設為 true，以單元測試斷言預設值與攻擊 +1／HP +4 兩項加成來驗證
- [x] 10.4 組牌加入角色歸屬驗證（星框專用卡只能進所屬角色牌組、圓框通用卡不限、專用卻未標角色視為資料錯誤），以單元測試覆蓋三種情境來驗證
- [x] 10.5 依卡圖頭像框校正卡片資料（`01-091L`/`01-092R`/`01-093L`/`01-094R` 改為圓框通用；補 `01-037L`/`01-038R`=ウォンレイ、`01-073L`/`01-074R`=ティオ；`01-055L`/`01-056R` 由搭檔フォルゴレ改記魔物キャンチョメ），以「每張星框卡的角色都在角色表」的檢查測試來驗證
- [x] 10.6 預設牌組改為每位角色一套（`gash`/`brago`/`wonrei`/`kyanchome`/`tio`，取代 `raikou`/`shugo`），以「每位角色恰有一套合法牌組且 HP 正確」的檢查測試來驗證
- [x] 10.7 API/前端顯示角色（`/api/meta` 牌組帶角色、對戰快照雙方帶角色、牌組選單顯示角色名）與角色譯名表 `_characters`，以端到端跑完一場（布拉葛 246 vs 凱喬美 196）與譯名完備性測試來驗證
- [x] 10.8 轉錄角色特殊能力（參考資料夾 `SKILL/` 18 張圖）至 `docs/skills-ja.md`，以「18 張逐字轉錄齊備、能力系統形狀（魔物側＋搭檔側各一）有截圖佐證」來驗證
- [x] 10.9 實作角色能力框架：`characters.Skill`（含 side／權威原文／effects／unimplemented）、`Deck.skills`（每側恰好一個、須屬於該角色、未實作者拒絕），以組牌驗證四種違規情境的測試來驗證
- [x] 10.10 新增三個能力 timing（`battleStart`／`roundStart`／`onReveal`）與引擎呼叫點（開場一次、回合開始、開牌後卡片效果前；同時點依先後攻順序），以「開場只發動一次」「回合開始每回合發動」「開牌後讀得到本回合頁面」「順序錯會改變結果」的測試來驗證
- [x] 10.11 新增條件 `round`（含 `"final"`＝最終回合）、`pageAttribute`、複合 `all`／`any`，以各自的單元測試與「別的回合不發動」來驗證
- [x] 10.12 新增動作 `pageAtk`（對尚未打出的見開き長期加減攻擊力，scope 手札/山札/兩者、可篩屬性、可指向對手、夾 0）與 `bodyLevel`（肉体強化Lv 0〜5，`perN` 可據以換算），以 scope/屬性/對手/夾 0/整場持續各一個測試來驗證
- [x] 10.13 轉錄 5 位角色共 18 個能力進 `data/characters.json`（含中譯 `_skills` 與新屬性 信愛／斬撃），預設牌組每側各掛一個，以「每個已實作能力一個行為測試」與譯名完備性測試來驗證
- [x] 10.14 API／前端呈現角色能力（牌組選單帶角色與能力、對戰快照雙方帶能力與肉体強化Lv、資訊列顯示能力並可看日文原文、能力發動有獨立回饋），以端到端跑完一場與 `/api/meta` 檢查來驗證
- [x] 10.17 AI 的候選評分改用引擎的 `page_atk_for`（含角色能力對未打出頁面的長期修正），以「加減會進入評估」與「加成足以翻動排序時 AI 跟著改選」兩個測試來驗證
- [x] 10.15 会心（クリティカル）與回避系統：觸發率與倍率原作查不到，改採折衷（使用者 2026-12-19）——機制照做，數值集中在 `data/house-rules.json` 並在檔內明說是本專案自訂；新增動作 `critRate`／`zeroCritRate`／`zeroEvasion`、條件 `prevCritLanded`、第二條 RNG 流 `combat_rng`；以「会心乘在盾之前」「回避讓攻擊完全落空且不計入統計」「歸零壓過加成且與先後攻無關」「戦う覚悟 在下一回合才 ⚡+4 且只看自己的会心」「開啟会心不擾動先後攻與幸運」與自訂規則檔的載入／驗證各一個測試來驗證（三個詮釋決策都做過變異測試）。解封 5 張卡（`01-084R`／`01-108R`／`01-117L`／`01-178R`／`01-128R`）與キャンチョメ「戦う覚悟」，`01-178R` 回到四副預設牌組。見 design 決策 13
- [x] 10.16 SET 的破壞與保護、衛星カウンター、直接傷害威力修正——**範圍判定後拆成兩半**（使用者 2026-12-22 定案「本 change 範圍僅第 1 彈」，見 design 決策 22）：第 1 彈真正要的是 SET 的**破壞**（`01-133L`／`01-145R`／`01-174L` 三張卡），已隨任務 14.5 以動作 `destroySet` 實作，行為測試在 `tests/test_real_cards.py`（條件成立與不成立都測）。**SET 的保護**（`SETは破壊されない`／`SETしたラウンドは発動しない`）、**衛星カウンター**、**直接傷害威力修正** 三項**移出本 change 範圍**：唯一的需求方是帕姆／蘭斯、キッド／ナゾナゾ博士、ゾフィス 的能力，而第 1 彈 180 張只涵蓋ガッシュ／ブラゴ／ウォンレイ／キャンチョメ／ティオ 五位，那些角色的卡在第 2 彈以後；以 `effect_ja` 掃過 180 張，`衛星`／`威力`／`SETしたラウンド` 皆 0 筆。轉錄留在 `docs/skills-ja.md`，等那些角色進卡池時再做

## 11. 效果 DSL 表達力補完（見 design 決策 14）

- [x] 11.1 條件取值收斂成單一入口：`_stat_at(game, idx, stat)` 背後兩張表（`_PLAYER_STATS`／`_GAME_STATS`），拿掉 `eval_cond` 的 `round` 特判，`perN` 的基數改走同一條路，未知 stat 改為 `raise ValueError`，並由兩張表導出 `KNOWN_STATS` 供 `test_content` 擋資料錯字；以「`round` 在條件與 `perN` 都能用」「未知 stat 報錯」的測試來驗證
- [x] 11.2 新增條件 `isFirst`（本回合是否先攻，直接讀 `Game.first`，不往 `PlayerState` 複製）；以「先攻方發動／後攻方不發動」與「SET 結算時 `game.first` 仍是本回合的值」兩個測試來驗證（變異測試：改成看玩家編號 → 4 個測試紅）
- [x] 11.3 新增帶條件的動作包裝 `when`（`{"type":"when","cond":…,"do":[…]}`），與 `scheduleNextRound` 組合出「次のラウンド中 ○屬性見開きの⚡+X」；以「條件對下一回合打出的頁判定」「條件不成立時一個動作都不跑」「不外溢到更後面的回合」「與排程當下那頁的屬性無關」的測試來驗證（變異測試：忽略條件 → 2 個測試紅）
- [x] 11.4 `perN` 新增 `of`（基數取自己或對手，與 `each` 內動作作用於誰各自獨立）與新基數 `goldenCards`（`Deck.golden_cards` 逐張數，不寫死 24）；以「取對手的心之力」「取回合數」「牌組金色化張數」「雙方差額」各一個測試來驗證（變異測試：忽略 `of` → 2 個測試紅；`goldenCards` 寫死 24 → 2 個測試紅）
- [x] 11.5 把 TODO 1.8／1.9／1.12 的 24 張卡寫進 `data/cards.json`（1.8 十張、1.9 十張、1.12 四張），每張一個行為測試；可用卡池 128 → 152 張，未實作 52 → 28 張。1.12 另 6 張的先後攻條件已可表達、但各自仍卡 1.15／1.16／1.19／1.20，`notes` 逐張註明；以逐卡行為測試、五副預設牌組仍合法、及 40 場含新卡的實戰跑完來驗證

## 12. 指定頁面啟用與預設牌組重組（見 design 決策 15）

- [x] 12.1 逐張偵測卡圖上的指定頁面標記（L 卡右下、R 卡左下的亮黃徽章），與卡片 `notes` 裡轉錄的 30 筆交叉核對；偵測多出來的 23 筆逐張看過，全是 SET 效果框的金邊與 `01-015L` 的金框。更正 TODO 原本「只有 14 張 legend 有標記」的結論
- [x] 12.2 把七種標記寫進 `data/cards.json` 的 `page_lock`（R3 2 張、R4 2、R6 15、R7 4、R8 2、R9 2、FR 3），以「每個標記都是引擎認得的、`required_index_for` 有值」的測試來驗證
- [x] 12.3 `validate_deck` 新增一條：一頁的左右卡各帶不同指定頁面即非法（`Page.page_lock` 取左卡優先，不擋的話右卡的限制會被靜默吃掉），以一個 R6+R7 配成一頁的測試來驗證
- [x] 12.4 重組五副預設牌組：每頁都是原生搭檔（連号）、24 張不重複、以本角色專用卡為骨幹、帶標記的頁放在它指定的對頁、自由位置依心之力門檻排序、指定頁面的高門檻要有牌組內的加成補得上；以「每副至少一頁指定頁面且位置正確」「不重複」「全為連号」「門檻不早於抽到回合」「指定頁面開得了」五個測試來驗證（後兩條做過變異測試）
- [x] 12.5 修掉兩個被舊牌組掩蓋的測試缺陷：`守る王の姿` 原本只斷言得了「牌組裡沒有信愛見開き」（新牌組有了，改為斷言恰好命中那幾頁）；`skill_delta` 量到攻擊力被夾 0 時會回報一個像答案的數字（改為直接紅掉，グルービー 的 −10 改用攻 25 的練習牌組量）

## 13. 牌組編輯器（見 design 決策 16）

- [x] 13.1 公開組牌需要的資料：`card_view` 增 `side`／`character`／`page_lock`／`implemented`／`heart_gate`／`heart_gain`，`/api/meta` 增 `characters`（含兩側能力，未實作者標 `implemented: false`）、`deck_pages`、`draw_rounds`、`page_lock_slots`；位置與門檻由引擎算，介面不自己推。以一條檢查這些欄位齊備的 API 測試來驗證
- [x] 13.2 新端點 `GET /api/deck/<name>`（預設牌組的 DeckSpec 格式，供複製）與 `POST /api/deck/validate`（回傳 ok／逐條錯誤／HP）；以「取回來原樣送回驗證仍合法」「指定頁面錯位／頁數不足／卡號不存在各自回報」的測試來驗證
- [x] 13.3 `POST /api/new` 接受 `deck_spec` 取代預設牌組名，伺服器重跑完整 `validate_deck`；以「自訂牌組開得了局且 HP 正確」「含他角色專用卡的規格被 400 擋下」的測試來驗證
- [x] 13.4 引擎新增 `heart_gate`／`heart_gain`（條件裡最高的自身心之力門檻／固定加給自己的心之力下限），`tests/test_content.py` 的組牌測試改用它，不再自己抄一份 cond 走訪
- [x] 13.5 編輯器介面：角色與兩側能力的下拉（未實作的能力列出但停用並說明）、12 格對頁（標示抽到的回合與指定頁面）、選卡面板（預設只列放得進去的、可切換列出全部並逐張說明理由）、心之力門檻提醒（把前面頁的固定加成算進去，只提醒不阻止）、存檔於 localStorage、匯出／匯入。以 headless 瀏覽器實際走一遍驗證：複製預設牌組→改名→存檔→出現在選單→開局成功；五副預設牌組都不跳門檻警告；放錯位置的卡被擋下並說明
- [x] 13.6 `tools/shot.py` 增 `start=0`（不開局，停在開始畫面）以便拍非對戰畫面

## 14. 其餘表達力缺口：解封最後 28 張卡（見 design 決策 17〜19）

- [x] 14.1 排程改以**絕對回合數**為 key（`pending_round: dict[int, list]`），新增 `scheduleRound`（必填 `round`，與 `scheduleNextRound` 共用同一個函式與佇列；後者拒收 `round`）；指定回合＝當下則當場執行、已過去則 emit `schedule_missed`。推翻 TODO 1.7「要讓 `pageAtk` 支援指定回合」的原計畫並記錄理由（決策 17），角色能力不必跟著改
- [x] 14.2 單回合封鎖狀態只做一套：動作 `block`（`what: heal | heartDown | atkDown`）、旗標由 `reset_round_transient` 清、由被封鎖的動作自己檢查；「相手の効果で」以 `_by_opponent` 判定（自己付的代價不算），被擋下的扣減不計入 `atk_cut_by_opponent`
- [x] 14.3 心之力的單回合修正：`heart_round_mod`（`duration: "round"`）與 `heart_round_cap`（新動作 `heartCap`）合流於 `PlayerState.effective_heart`，條件與 `perN` 基數只讀它；顯示面（emit 盤面、API 快照、AI 評估）一併改走同一個讀法
- [x] 14.4 補齊條件讀得到的東西：`shield`、`hasSet`、`roundsSinceSet`（`SetSlot.registered_round`）、`atkDownFromInitial`（`round_initial_atk`，開牌時留底）、`atkCutByOpponent`
- [x] 14.5 新動作：`hp`（`op: half`，明確不是傷害、不經直傷免疫）、`destroySet`、`keepTurnOrder`（旗標在 `Game` 上，`_start_round` 換邊前消耗，只擋一次）；`guaranteeLucky` 的 `scope` 終於真的被讀（`battle`／`round`），不認得的值報錯
- [x] 14.6 動作收得了哪些值集中成引擎常數（`HEART_OPS`／`ATK_OPS`／`HP_OPS`／`DURATIONS`／`LUCKY_SCOPES`／`PAGE_ATK_SCOPES`／`SCHEDULE_PHASES`／`_BLOCKS`），資料檢查直接讀這一份，不在測試裡另抄清單
- [x] 14.7 28 張卡的 `effects` 寫入並改寫 `notes`（三處詮釋寫明：盾讀效果階段當下的值、`01-133L` 與 `01-012R` 的無指名即自分）；`unimplemented` 標記全部拿掉，卡池 152 → 180
- [x] 14.8 `heart_gain` 排除 `duration: "round"`（單回合加成幫不了後面的頁），以測試釘住；五副預設牌組的門檻提醒重測仍全為空
- [x] 14.9 測試：28 張逐卡行為測試（條件成立／不成立都測）、引擎層的先後攻與開牌留底、10 條資料檢查的反例；12 項記憶體內變異測試全部咬住（含一項原本漏掉、補了引擎層測試才咬住的）
- [x] 14.10 實戰煙霧測試：4 副涵蓋 28/28 新卡的牌組 × 80 場 × 2 組 HP 設定，全部跑完、無負值狀態，新事件（`schedule_missed`／`heal_blocked`／`heart_down_blocked`／`set_destroyed`／`turn_order_kept`／`heart_cap`／`hp_scaled`）都在真實對局中出現過
- [x] 14.11 對戰紀錄接上新事件：引擎的 `emit` 是演出的唯一來源，而 `step()` 不認得的 kind 會掉進 `default` **被靜靜吞掉**。補上 9 個新事件的 case，順手補掉会心那一輪留下的同一種洞（`crit_zeroed`／`evasion_zeroed` 從來沒人接）；刻意不演出的 `turn_order_kept` 也寫一個附理由的 case，不靠掉進 default。新增 `tests/test_frontend_events.py` 雙向掃描（引擎發的都有人接、app.js 沒在等沒人發的事件），兩個方向都驗過會紅

## 15. `01-091L` 後半句的詮釋（見 design 決策 20）

- [x] 15.1 使用者拍板「このラウンド中 自分の攻は変化しない」採**全面凍結**讀法（A 快照／B 防護／C 凍結三選一），理由與代價寫進決策 20 與該卡 `notes`
- [x] 15.2 `_BLOCKS` 加第四個對象 `atkChange` → `no_atk_change`；`_act_atk` 在**算出結果之前**擋掉（與 `atkDown` 的「先算再判斷」不同類），emit `atk_change_blocked`，旗標由 `reset_round_transient` 清
- [x] 15.3 `01-091L` 的 `effects` 在複製之後接 `block`（順序決定凍結不擋複製本身）
- [x] 15.4 測試：凍結同時擋下對手的調降與自己的加攻、不波及對手、被擋下的調降不計入 `atk_cut_by_opponent`；引擎層用真實回合釘住「右頁的加攻被凍結吃掉」這個代價，並驗回合結束解凍
- [x] 15.5 對戰紀錄接上 `atk_change_blocked`（`BLOCK_TEXT` 同步），`tests/test_frontend_events.py` 的雙向掃描照樣通過
