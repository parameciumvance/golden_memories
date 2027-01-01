## Why

字標第三行的 `REVIVE` 要改成 `RECALL`。使用者已拍板，理由是「再現／再湧出」那層意思用 `RECALL` 說得更準——這是一款把停服手遊的記憶叫回來的復刻，`recall` 同時是「召回」與「記起」，和 `GOLDEN MEMORIES` 接得上；`revive` 則偏向「讓死的活過來」，與「記憶」這條主軸隔了一層。

## What Changes

- 字標第三行 `REVIVE` → `RECALL`。
- **產品名隨之改為「Gash Golden Memories Recall」**。名稱與字標不是兩件事：`site-identity`〈名稱三語相同且不經翻譯〉定義名稱就是字標那三行字，改了字標等於改了名稱。動到的地方包含分頁標題、三語的字標替代文字、以及測試裡那個 `NAME` 常數。
- 重取字型子集。現在的 `oswald-title.woff2` 對應 `GASH GOLDEN MEMORIES REVIVE`，**不含 `C`**；改字後 `RECALL` 的 `C` 會掉回系統字體，三行字型不一致。新子集 14 個字（空白 A C D E G H I L M N O R S），`V` 不再需要。
- `frontend/fonts/README.md` 的取得指令與字集說明跟著改——那份說明就是給下一次改名的人看的。

## Capabilities

### Modified Capabilities
- `site-identity`: 名稱與字標第三行的字面值改變。

## Impact

- `frontend/index.html`：`<title>` 與兩處字標（小尺寸在頂列、大尺寸在開始畫面）。
- `frontend/i18n/{zh-TW,ja,en}.json`：`app.title` 與 `start.title` 兩個字標替代文字。
- `frontend/fonts/oswald-title.woff2`：重取的子集；`frontend/fonts/README.md`：取得指令。
- `frontend/style.css`：一處提到 `REVIVE` 的註解。
- `tests/test_site_identity.py`：`NAME` 常數。
- 網域 `golden-memories.zatchholic.com` 不動——那是部署位址，不是名稱。
