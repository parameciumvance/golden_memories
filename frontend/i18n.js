"use strict";

/* 介面文字目錄。
 *
 * 為什麼是獨立模組而不是寫在 app.js 裡：`app.js` 一載入就綁 document 上的事件，node 載不動，
 * 而文本查找是這份前端裡最需要被自動掃描的東西——漏一個鍵就是畫面上一片空白，沒有人報錯
 * （見 design 決策 8：這是 14.11「事件被 default 靜靜吞掉」的同型陷阱）。抽成不碰 DOM 的
 * 純模組，`tests/test_i18n.py` 才掃得到。
 *
 * 卡片文字不走這裡。卡名與效果文是遊戲資料的一部分，跟著 data/cards.json 版本控管、
 * 由 pytest 的完備性檢查把關；這裡只管按鈕、提示與對戰紀錄這類呈現層文字（design 決策 3）。
 */

(function (root) {
  const FALLBACK = "zh-TW";

  /* 查找失敗的紀錄。不是除錯殘留——「缺字要吵」是 localization 的明文需求，
     而測試需要一個比「畫面上看起來怪怪的」更可靠的觀測點。 */
  const misses = [];

  const catalogues = Object.create(null);
  let current = null;

  /* 攤平成 "a.b.c" → 字串。目錄寫成巢狀是為了人好讀，查找則一律用點路徑。 */
  function flatten(obj, prefix, out) {
    for (const [k, v] of Object.entries(obj || {})) {
      const key = prefix ? `${prefix}.${k}` : k;
      if (v && typeof v === "object" && !Array.isArray(v)) flatten(v, key, out);
      else out[key] = v;
    }
    return out;
  }

  function setCatalogue(lang, data) {
    catalogues[lang] = flatten(data, "", Object.create(null));
  }

  function setLang(lang) {
    current = lang;
  }

  function lang() {
    return current;
  }

  function languages() {
    return Object.keys(catalogues);
  }

  /* 某語言有沒有這個鍵。給雙向掃描測試用。 */
  function has(key, inLang) {
    const c = catalogues[inLang ?? current];
    return !!c && typeof c[key] === "string";
  }

  /* 某語言的全部鍵。給雙向掃描測試用（找出沒人使用的鍵）。 */
  function keys(inLang) {
    return Object.keys(catalogues[inLang ?? current] || {});
  }

  function missing() {
    return misses.slice();
  }

  function clearMissing() {
    misses.length = 0;
  }

  /* 具名插值。`{round}` → params.round。
   *
   * 插值失敗同樣要吵：一個沒被換掉的 `{round}` 漏到畫面上，和缺鍵是同一類無聲失敗，
   * 所以它也記進 misses，而不是原樣留在字串裡讓人自己發現。 */
  function interpolate(text, params, key, inLang) {
    return text.replace(/\{(\w+)\}/g, (whole, name) => {
      if (params && Object.prototype.hasOwnProperty.call(params, name)) {
        const v = params[name];
        return v === null || v === undefined ? "" : String(v);
      }
      misses.push({ kind: "param", key, lang: inLang, param: name });
      return whole;
    });
  }

  /* 取一段文字。
   *
   * 順序：當前語言 → 回退語言 → 吵。
   *
   * 當前語言缺、回退語言有，就安靜地用回退語言的——那是翻譯進度的落差，玩家看到的是
   * 讀得懂的字而不是鍵名（localization〈缺字時回退且可被偵測〉）。兩邊都缺則是程式錯誤
   * 而非翻譯缺漏：那會回傳帶記號的鍵名並記進 misses，因為此時「安靜」只會讓畫面出現空白，
   * 而空白是這條需求明確禁止的。1.4 的雙向掃描測試負責讓這種情況上不了線。 */
  function t(key, params) {
    const inLang = current;
    const own = catalogues[inLang] && catalogues[inLang][key];
    if (typeof own === "string") return interpolate(own, params, key, inLang);

    misses.push({ kind: "key", key, lang: inLang });
    const back = catalogues[FALLBACK] && catalogues[FALLBACK][key];
    if (typeof back === "string") return interpolate(back, params, key, FALLBACK);

    misses.push({ kind: "key", key, lang: FALLBACK });
    if (typeof console !== "undefined" && console.error) {
      console.error(`[i18n] 查無文本鍵：${key}（${inLang} 與回退 ${FALLBACK} 都沒有）`);
    }
    return `⟦${key}⟧`;
  }


  /* 取一段不是字串的文本——目前只有數值圖示的對應表（`icon.rules`）。
   *
   * 為什麼不走 t()：t() 的回退鏈在這裡是錯的。某個語言沒有對應表，意思是「這個語言還沒
   * 啟用圖示」，那它就該照原樣出純文字（add-stat-icons 決策 8）；退到繁體中文的表去套在
   * 英文句子上，會錯得非常安靜。所以這裡查不到就回 null，不回退、也不記進 misses。 */
  function data(key, inLang) {
    const c = catalogues[inLang ?? current];
    const v = c ? c[key] : undefined;
    return v === undefined || typeof v === "string" ? null : v;
  }

  /* 卡片文字的回退鏈：當前語言 → 日文原值 → 最後手段（通常是卡號）。
   *
   * `field` 是伺服器給的「語言 → 文字」對照（見 api/views.py 的 `_langs`），日文**不在裡面**
   * ——它是權威資料本身，以 `ja` 參數另外傳進來。所以當前語言是日文時，查對照必然落空而
   * 自然退到 `ja`，這不是巧合而是設計（design 決策 1、2）。
   *
   * 退到日文不只是「有東西顯示」，是退到最可信的那一份：卡圖上印的就是日文。
   * 這裡刻意不記進 misses——某語言還沒翻完某張卡是進度問題，不是錯誤，
   * 卡片文字的完備性由 pytest 那邊逐張檢查（card-content〈英文文本完備〉）。 */
  function text(field, ja, last) {
    const own = field && current ? field[current] : null;
    return own || ja || last || "";
  }

  root.I18n = {
    FALLBACK, setCatalogue, setLang, lang, languages,
    has, keys, missing, clearMissing, t, text, data,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);

if (typeof module !== "undefined" && module.exports) {
  module.exports = globalThis.I18n;   // 讓 tests/test_i18n.py 在 node 下載得動
}
