## 決策 1：改的是名稱，不只是字標的第三行

`site-identity`〈名稱三語相同且不經翻譯〉把名稱定義為字標那三行字。所以「字標改 RECALL」與「產品改名」是同一件事，不是兩件可以分開做的事。

把它當成只改字標會留下一組對不起來的東西：分頁標題還寫 Revive、三語的 `aria-label` 還讀 Revive、而畫面上印的是 RECALL。輔助技術讀到的名稱與看得到的名稱不同，正是那條〈名稱有可讀的文字替代〉要避免的情況。

動到的地方（實測掃過，共 6 個檔）：

```
frontend/index.html          <title> 1 處、字標 2 處（頂列小尺寸、開始畫面大尺寸）
frontend/i18n/*.json         app.title 與 start.title，三語共 6 處
frontend/style.css           1 處註解
frontend/fonts/README.md     取得指令與字集說明
frontend/fonts/oswald-title.woff2   重取
tests/test_site_identity.py  NAME 常數
```

網域 `golden-memories.zatchholic.com` 不在其中——那是部署位址，不是名稱。

## 決策 2：字型子集必須重取，不能沿用

現在的子集對應 `GASH GOLDEN MEMORIES REVIVE`，字母是 `A D E G H I L M N O R S V`。

`RECALL` 需要 `R E C A L L`——**`C` 不在裡面**。沿用的後果不是「看不到」而是更難發現的那種：`C` 會掉回系統字體，字標其餘 13 個字是 Oswald、那一個字不是，粗細與字寬都差一截。字標是一塊東西，一個字形不一致就看得出來，但不會有任何測試或錯誤訊息告訴你。

新子集實測取回的 `unicode-range`：

```
U+20, U+41, U+43-45, U+47-49, U+4c-4f, U+52-53
= 空白 A C D E G H I L M N O R S   （14 個字，V 不再需要）
```

取得走 `frontend/fonts/README.md` 裡既有的那道指令——它本來就是為了「名稱若改字」而寫的。

## 決策 3：加一條測試，釘住「子集蓋得住名稱」

這次是靠人工比對字母才發現缺 `C`。下次改名的人不會比對——所以把它變成測試：從 woff2 的 `unicode-range`／`cmap` 取出涵蓋範圍，確認名稱的每一個字都在內。

這條測試的價值不在今天（今天已經知道答案了），在於它讓「改名」這件事從「記得要重取字型」變成「忘了就會紅」。

## 範圍外

- **徽章不動**：八芒星與名稱無關。
- **網域不動**。
- **`golden_memories` 這個專案目錄名不動**：那是程式碼的位置，不是對玩家呈現的名稱，改它會動到每一條路徑而換不到任何東西。
