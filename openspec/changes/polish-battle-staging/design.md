## Context

見 proposal.md 的 Why。這裡只記下形塑做法的既有狀態：

- **引擎已有基準值**：`PlayerState.round_initial_atk` 在 `_apply_pick` 算完 `page_atk_for`（含金色化與連號）之後寫入，目前只有效果 `atkDownFromInitial` 在讀。它不在 `Game.emit()` 的快照裡。
- **資訊列是整段重繪的**：`renderBars()` 以 `innerHTML` 重建 `#opp-bar` 與 `#you-bar`，`#heart-you`／`#shield-you` 這些元素每次都是新的。任何「在元素上跑一段時間的動畫」都會在下一則事件到來時被換掉。
- **演出是一條 async 序列**：`playEvents()` 逐則 `await step(ev)`，`step` 內以 `d(ms)` 控制節拍，`state.skip` 為真時 `d()` 變成 0。
- **選牌目前就已經會先畫到主畫面**：`pick()` 一開始就 `renderPageSlot("you-page", …)` 並清掉對手的頁，然後才送伺服器。兩步化是把這一行拆成兩個時機，不是新畫一塊。
- **卡片詳情綁在 `contextmenu` 上**：`cardEl()` 每張卡都掛 `oncontextmenu`。觸控裝置上的長按通常就是 `contextmenu`。
- **連線對戰共用演出路徑**：`Online.absorb` → `playEvents`，但**不共用選牌路徑**的後半（`pick()` 在連線時走 `Online.pick` 並提早 return）。

## Goals / Non-Goals

**Goals:**

- 四項演出改動共用既有的「跳過」語意：跳過＝直接到最終盤面。
- 跳號不把規則判定搬到前端，也不讓畫面上的值成為任何邏輯的輸入。
- 兩步選牌在指標與鍵盤上都走得完，且不犧牲既有的卡片詳情入口。

**Non-Goals:**

- 不改任何結算結果、不調整節拍以外的既有演出時長。
- 不處理音效。
- 不為此改動卡片詳情的開啟方式（`contextmenu` 維持現狀，只在預覽的頁面槽上讓位）。

## Decisions

### 決策 1：基準攻擊力由引擎隨快照送出，不在前端記

`Game.emit()` 的盤面加一欄 `base_atks`（`[p.round_initial_atk for p in self.players]`），`views.py` 的 `you`／`opponent` 視角加 `round_initial_atk`。

替代方案「前端記住 `reveal` 那一則的 `atks` 當基準」被否決：那要前端跟著事件順序維護一份狀態，而 `reveal` 並不是基準唯一可能被設定的時機（`round_start` 會歸零、連線重連時根本沒有 `reveal` 可記）。`battle-api`〈引擎為唯一規則權威〉說的就是這件事。

欄位名用 `base_atks` 而非 `initial_atks`：事件裡已有 `atks`，兩者並排時 `base` 讀得出「基準」的意思；`initial` 容易被讀成「開局」而非「本回合開牌時」。

### 決策 2：跳號靠「顯示值」與「盤面值」分離，不靠動畫

`state.board` 繼續只放引擎給的值。另立 `state.display = { atks: [], hearts: [], shields: [] }`，是畫面目前顯示到哪裡。（實作時改名：原本寫的是 `state.shown`，但 `state.board.shown` 已經是「這一側有沒有開著頁」。）

- `renderBars()` 與 `renderAtkTotal()` 的**數字**一律讀 `state.display`；心之力與盾的數字包進 `.statnum`，跳號才改得動單一個數字而不必整段重繪。
- `updateBoard()` 寫完 `state.board` 之後，對這三項各起一個 ticker：每一格把 `state.display` 往目標推 ±1，然後只改那一個數字的 `textContent`（不是整段 `renderBars()`）。合計攻擊力也走這條捷徑——實作時量到，每格重建整顆星芒會讓差 20 格的跳號花掉近 900ms。
- 同一項若已有 ticker 在跑，**不新起一個**，只換掉它的目標值——spec 的〈連續變化不重跳〉就是這條。
- `state.skip` 為真、或開新局時，ticker 直接把 `display` 設成目標並停掉。

為什麼不用 CSS 動畫或 `requestAnimationFrame` 插值：要的是「一格一格」的離散感，不是平滑補間；而且數字必須隨時是整數，CSS 做不到逐格換字。

**整段重繪的問題怎麼解**：`renderBars()` 仍然整段重繪（它還要處理頭像、SET 格、先攻徽章），但它重繪後寫進去的是 `state.display` 的值，所以跳到一半被重繪也只是原地重畫同一個數字，ticker 下一格繼續。這比「讓 `renderBars` 不要重繪」便宜得多，也不必拆解那段 HTML。

### 決策 3：節拍固定總時長，不固定每格時間

每格 `clamp(總時長 / 差值, 下限, 上限)`。差 1 格時就是一次看得見的停頓，差 20 格時每格縮短、總時長不失控。

**間隔一個目標只算一次。** 實作時先寫成「每格照剩餘距離重算」，結果越接近目標每格越慢（剩 1 格時算出來的是上限），差 20 格量到 860ms——預算的近三倍。改為起跑時定速、目標換了才重新定速：這樣「差 1 格的慢速」也不會被帶進後面那段差 40 格的跳號裡。

替代方案「每格固定 40ms」被否決：合計攻擊力一次被改動 30 點並不罕見（大招），那會變成 1.2 秒的跳號卡在 `effect_applied` 的 520ms 節拍裡，演出會明顯脫節。

跳號 **SHALL NOT 阻塞 `step()` 的 `await`**：ticker 自己跑，`step` 照原本的節拍走。下一則事件來時 ticker 換目標續跳（決策 2）。這也是為什麼不把跳號寫成 `await tick(...)`——那會把每一則事件的節拍都拉長。

### 決策 4：著色依**目標值**，不依跳號當下的值

`renderAtkTotal` 比較的是 `state.board.atks[idx]` 與 `state.board.baseAtks[idx]`，不是 `state.shown`。顏色在事件抵達的瞬間就定下來，跳號只是數字在走。

替代方案「跟著 `shown` 比」被否決：數字從 20 跳到 15 的途中會先經過 19、18…，若跟著 `shown` 比，顏色會在跳號開始的那一格才變紅——玩家看到的是「數字先動、顏色後追」，像兩件事。

增減兩色沿用既有的 `--n-up`／`--n-down`（卡面效果文中的 +N／-N 已在用，class 為 `.num-up`／`.num-down`，量自原作卡面的 #4DE03B／#D2151A），不新增變數。

### 決策 5：回合字幕是一則覆蓋層，不佔版面

絕對定位的覆蓋層，置中、`pointer-events: none`、自行淡出。不進入任何固定高度區域的流排，所以〈畫面佈局穩定〉自動成立。

字幕在 `step()` 的 `round_start` 分支開場，`state.skip` 為真時整段跳過（連同它的 `await`）。

最終回合的判定用 `ev.round === state.snapshot?.max_rounds`：`max_rounds` 已在快照裡，不在前端寫死 10。

### 決策 6：兩步選牌是三個狀態，長按只是「確定」的其中一種輸入

```
  idle ──點候選／鍵盤選取──> previewing ──按住達時／Enter──> committed
   ^                            |  |                            |
   |                            |  └─點另一組─> previewing      └─> 送出，進演出
   └────────────────────────────┘    （換預覽內容）
         放開未達時 / Esc
```

- `pick()` 拆成 `preview(pageIndex, page, el)` 與 `commit()`。現有 `pick()` 開頭那兩行 `renderPageSlot` 移到 `preview()`，其餘留在 `commit()`。
- 長按實作在**己方頁面槽**上，用 `pointerdown`／`pointerup`／`pointercancel`／`pointerleave`。用 pointer events 而非 `mousedown` + `touchstart`：後者在觸控裝置上會兩套都觸發，得自己去重。
- 進度回饋用一圈由 CSS transition 驅動的環，`pointerdown` 時加 class、放開時移除。時間常數 600ms 只寫在一處（CSS 變數），JS 的計時讀同一個值，避免兩邊各寫一份而對不上。
- **鍵盤**：候選仍可用方向鍵／Tab 聚焦，Enter／空白鍵＝預覽；焦點在頁面槽時 Enter＝確定。頁面槽在預覽期間 `tabindex="0"` 並在預覽開始時取得焦點，所以鍵盤使用者按兩次 Enter 就完成兩步。Esc＝取消預覽、焦點回到候選。

### 決策 7：預覽期間，己方頁面槽上的長按屬於「確定」，不開卡片詳情

觸控裝置上長按通常觸發 `contextmenu`，與確定手勢撞在一起。做法：預覽期間在己方頁面槽上 `preventDefault` 掉 `contextmenu`。

這不會讓卡片詳情變得不可達：**那同一組卡就在下方的候選列裡**，候選上的卡仍掛著 `contextmenu`。預覽只是把它們放大顯示在主畫面，不是唯一入口。

送出之後頁面槽不再是預覽，`contextmenu` 回復原本行為。

### 決策 8：連線對戰共用預覽，確定之後才分岔

`preview()` 兩種模式完全相同。`commit()` 內部維持現有的分岔（`state.room` 為真走 `Online.pick` 並提早 return）。連線對戰唯一的差別是送出後要等對手，那段文案已經有了。

### 決策 9：教學引導的兩步化

`tut-pick`／`tut-locked` 的判定留在候選上（預覽階段就擋掉不該選的組）。教學的節拍 `tutPickBeats` 目前在 `commit` 之後才跑，維持不變——引導要講的是「選了會怎樣」，而不是預覽。但引導文案中若寫著「點一下選擇」之類的描述，要改成兩步的說法；這一項在實作時以三語教學文案為準逐條檢查。

## Risks / Trade-offs

- **多一步操作** → 每回合要多按住 0.6 秒。這是使用者明確要的（對齊原作），且預覽可改選換來的是反悔餘地；不設「記住我的選擇，下次直接送出」之類的旁路，那會讓兩種操作並存而更難說明。
- **`renderBars()` 仍整段重繪** → 跳號途中若有大量事件連續到達，數字會被重畫多次。因為重畫寫的是 `shown`，結果看起來不變，只是多做了工。若日後成為效能問題，再把資訊列拆成可局部更新的結構（獨立 change）。
- **跳號與既有 `bump` 動畫重疊** → `bump` 是「值變了」的提示，跳號本身已經在表達這件事。差 1 格時兩者等價；差多格時 `bump` 會在第一格就放完。實作時以目視為準決定是否只在跳號結束時 `bump` 一次。
- **長按在桌機滑鼠上不是常見手勢** → 進度環是唯一的教學；若回饋不夠明顯，玩家會以為點擊沒反應。驗收時特別看「第一次玩的人知不知道要按住」，必要時在選牌提示文案裡寫明。
- **觸控裝置上按住可能被瀏覽器讀成捲動** → 頁面槽上設 `touch-action: none`，但要確認它不會讓整個對戰畫面在窄螢幕上捲不動（只設在頁面槽，不設在容器）。
- **教學對局的既有錄製節拍** → 兩步化之後，教學中「選牌」那一拍的時間變長，若有以時間推進的引導步驟會錯位。實作時跑完整場教學對局驗收。

## Open Questions

- 進度環的視覺（環、填色、縮放）要到實作時看畫面才知道哪種在 116px 寬的卡上讀得出來。不影響 spec 與任務拆解。
