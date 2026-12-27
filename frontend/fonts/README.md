# 字標用的 Oswald 子集

`oswald-title.woff2` 只含字標實際用到的 14 個字（空白 A D E G H I L M N O R S V），
約 2.8KB。自架是為了讓玩家開頁面時不必向第三方請求字型。

名稱若改字，子集要重取（現在的字集對應 `GASH GOLDEN MEMORIES REVIVE`）：

```sh
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
curl -sS -A "$UA" -G "https://fonts.googleapis.com/css2" \
  --data-urlencode "family=Oswald:wght@200..700" \
  --data-urlencode "text=GASH GOLDEN MEMORIES REVIVE" -o oswald.css
# 回傳的 CSS 裡那個 src: url(...) 就是子集檔，抓下來覆蓋 oswald-title.woff2
curl -sS -A "$UA" -o oswald-title.woff2 "$(sed -n 's/.*src: url(\([^)]*\)).*/\1/p' oswald.css)"
```

這是一次性的取得動作，不是執行期相依。

Oswald 以 SIL Open Font License 1.1 授權，散佈時必須附上授權全文，見 `OFL-Oswald.txt`。
