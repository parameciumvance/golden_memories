"use strict";

/* 五個數值圖示：HP、心之力、攻擊力、盾、SET。
 *
 * 為什麼自己畫 SVG 而不從卡圖裁：卡圖是版權素材，不進 git 也不進映像檔，執行環境可以
 * 根本沒裝（/api/meta 的 assets_installed 會是 false）。裁出來的圖示與卡圖同命，沒裝
 * 的機器上效果文就會變成一排空洞。自己畫則三語共用、永遠在、縮放不糊。
 * 形狀與顏色的卡面依據、量法與驗算見 docs/icons-ja.md。
 *
 * 產出一律是 DOM 節點（createElementNS），不是 HTML 字串：卡片文字目前一路到
 * textContent，完全不可能變成標記，這個性質要保住（add-stat-icons 決策 6）。
 */

(function (root) {
const NS = "http://www.w3.org/2000/svg";

/* 一顆心。HP 就是它，心之力是它加一圈光芒——卡面上這兩個數值都是心，
 * 靠顏色（粉紅／水藍）與有沒有光芒分辨（docs/icons-ja.md）。 */
const HEART = "M12 21.2C12 21.2 2.8 15.1 2.8 9.2 2.8 6.1 5.2 3.8 8 3.8c1.9 0 3.3 1 4 2.3"
            + " .7-1.3 2.1-2.3 4-2.3 2.8 0 5.2 2.3 5.2 5.4 0 5.9-9.2 12-9.2 12z";

/* 每個圖示是一到數個 [d, 顏色類, 選用的 transform]。顏色指到 CSS 變數，只定義在
 * style.css 一處。24×24 的 viewBox；畫輪廓不描邊——9px 下再加一圈近黑描邊只會糊成
 * 一團（描邊的量測值記在 docs/icons-ja.md 備用）。 */
const SHAPES = {
  hp: [[HEART, "hp"]],

  // 心之力：12 道尖芒（外 11.6／內 8.1），心縮到 0.74 坐在中間，芒才像從心上長出來
  heart: [
    ["M12.0 0.4 L14.1 4.2 L17.8 2.0 L17.7 6.3 L22.0 6.2 L19.8 9.9 L23.6 12.0"
     + " L19.8 14.1 L22.0 17.8 L17.7 17.7 L17.8 22.0 L14.1 19.8 L12.0 23.6"
     + " L9.9 19.8 L6.2 22.0 L6.3 17.7 L2.0 17.8 L4.2 14.1 L0.4 12.0 L4.2 9.9"
     + " L2.0 6.2 L6.3 6.3 L6.2 2.0 L9.9 4.2Z", "heartRay"],
    [HEART, "heart", "translate(12 12) scale(.74) translate(-12 -12)"]],

  /* 黃閃電。形狀是一般的 zap 沿一條傾斜主軸重畫，不是把直的那個轉過來——直接轉會讓
   * 兩條臂變成橫的，看起來是一條 Z 字緞帶而不是閃電。
   * 主軸離水平 74 度：卡面上那一道躺得更斜（約 45 度），但行內排版上斜的閃電橫向
   * 吃掉太多寬度，也比較不像閃電，所以立起來一點。 */
  atk: [["M15.9 0.9 L5.6 12.6 L11.4 14.2 L8.1 23.1 L18.4 11.4 L12.6 9.8Z", "atk"]],

  // 綠盾：平頂、圓肩、直邊收成圓尖底
  shield: [["M4.8 3h14.4c.9 0 1.6.7 1.6 1.6v7.1c0 5.2-4 8.8-8.8 10.3C7.2 20.5 3.2 16.9"
          + " 3.2 11.7V4.6C3.2 3.7 3.9 3 4.8 3z", "shield"]],

  /* 金色的手，向左伸出食指與中指：兩指併攏平放在左，拳頭在右，下緣那三個圓凸是收起來的
   * 無名指、小指與拇指。畫成三塊不相連的形狀，指縫靠背景透出來——9px 下描一條細線是
   * 看不見的。那三個凸起是拳形讀得出來的關鍵：少了它，剪影會像一個插頭。 */
  set: [
    ["M1.2 6.2h11.4v2.6H1.2a1.3 1.3 0 0 1 0-2.6z", "set"],
    ["M2 10h10.6v2.6H2A1.3 1.3 0 0 1 2 10z", "set"],
    ["M12 4.6h3.6c4 0 6.6 2.7 6.6 6.5v2.3c0 4-2.8 6.8-6.8 6.8-1.3 0-2.3-.7-2.7-1.7"
     + "-.5 1-1.5 1.7-2.7 1.7-1.7 0-3-1.3-3-3 0-1 .4-1.8 1.1-2.4-1-.5-1.7-1.5-1.7-2.6"
     + " 0-1 .5-1.9 1.2-2.4-1-.5-1.6-1.5-1.6-2.6 0-1.7 1.3-3 3-3z", "set"]],
};

/* 把一行效果文切成「文字」與「圖示」交錯的片段。純資料進、純資料出，不碰 DOM——
 * 呈現層負責把片段變成節點（app.js 的 effectNodes）。抽成這樣是為了測得到：哪個詞算哪個
 * 圖示是整個改動裡唯一會出錯而且不會有人發現的部分，它必須能在 node 下逐張卡掃過。
 *
 * rules 是該語言文本裡的那張表（frontend/i18n/*.json 的 icon.rules），格式見該處的
 * _note：[樣式, 圖示代號, "keep"?]，由上往下試、先中者勝，圖示代號空字串＝原樣留著當文字。
 * rules 為空或 null＝這個語言還沒啟用圖示，整行原樣回傳（add-stat-icons 決策 8）。
 *
 * marks 是上色表，由文本的 icon.delta 與 icon.keyword 兩張表接起來（接的人是 app.js）：
 * [樣式, 記號]，記號就是樣式名稱（MARKS 列出畫得出來的那幾個）。卡面上 +N 是綠的、-N 是
 * 紅的（含正負號，不含後面的 %），「金色メモリー」是綠的，屬性名是水藍的，其餘字白。
 * 它只套在**不是圖示**的那些片段上：圖示已經把那段字吃掉了，不會再被上色。
 *
 * 回傳 [{text}, {icon, text}, {text, mark}, …]：有 icon 的片段要畫圖示，text 是卡面上原本
 * 那段字；其中 keep 為真的那種（行首宣告的 SET）圖示與原文都要出；有 mark 的片段要上色。 */
function tokenise(line, rules, marks) {
  if (!rules || !rules.length) return split(line, marks);
  // 整張表併成一條交替式，每條規則各佔一個捕捉群組——所以規則自己不可以再開捕捉群組
  // （要分組請用 (?:…)）。群組編號就是規則編號，哪一條中了看哪個群組有值。
  const rx = new RegExp(rules.map(([pattern]) => `(${pattern})`).join("|"), "g");
  const out = [];
  let last = 0;
  for (let m; (m = rx.exec(line)); ) {
    if (!m[0]) { rx.lastIndex += 1; continue; }   // 不該發生，但零寬匹配會死迴圈
    const nth = m.slice(1).findIndex((g) => g !== undefined);
    const [, icon, keep] = rules[nth];
    if (!icon) continue;                          // 排除清單：這個詞原樣留著當文字
    if (m.index > last) out.push(...split(line.slice(last, m.index), marks));
    out.push({ icon, text: m[0], keep: !!keep });
    last = m.index + m[0].length;
  }
  if (last < line.length) out.push(...split(line.slice(last), marks));
  return out.length ? out : split(line, marks);
}

/* 把一段純文字再依上色表切成 [{text}, {text, mark}, …]。沒有表就原樣一片。 */
function split(text, marks) {
  if (!text) return [];
  if (!marks || !marks.length) return [{ text }];
  const rx = new RegExp(marks.map(([pattern]) => `(${pattern})`).join("|"), "g");
  const out = [];
  let last = 0;
  for (let m; (m = rx.exec(text)); ) {
    if (!m[0]) { rx.lastIndex += 1; continue; }
    const nth = m.slice(1).findIndex((g) => g !== undefined);
    if (m.index > last) out.push({ text: text.slice(last, m.index) });
    out.push({ text: m[0], mark: marks[nth][1] });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last) });
  return out.length ? out : [{ text }];
}

/* 回傳一個 <svg> 節點。name 是該數值在當前語言的名稱，供指標提示與朗讀使用；
 * 看不見的字與缺字是同一件事（add-stat-icons 的 localization 需求）。 */
function statIcon(key, name) {
  const shapes = SHAPES[key];
  if (!shapes) return null;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", `sicon sicon-${key}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", name);
  svg.setAttribute("focusable", "false");
  const title = document.createElementNS(NS, "title");
  title.textContent = name;
  svg.appendChild(title);
  for (const [d, part, transform] of shapes) {
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", d);
    path.setAttribute("class", `sp-${part}`);
    if (transform) path.setAttribute("transform", transform);
    svg.appendChild(path);
  }
  return svg;
}

/* 同一個圖示的 HTML 字串版。資訊列那條本來就在放 HTML（barHtml），加一個 <svg>
 * 不改變它的性質；但路徑資料只能有一份，所以這裡一樣是建節點再取 outerHTML，
 * 不另外手寫一份標記。name 由 setAttribute 經手，跳脫由 DOM 自己負責。 */
function statIconHtml(key, name) {
  const el = statIcon(key, name);
  return el ? el.outerHTML : "";
}

/* 上色表能用的記號。記號就是 CSS 類別名——文本（icon.delta／icon.keyword）指名哪個
 * 記號，呈現層就掛哪個類別，中間不轉譯。表裡寫了這裡沒有的記號＝那段字會沒有顏色而且
 * 安靜地沒有，所以 tests/test_stat_icons.py 兩頭對帳：文本用到的都在這裡、這裡有的
 * style.css 都畫得出來。 */
const MARKS = ["num-up", "num-down", "kw-gold", "kw-attr"];

root.StatIcons = { statIcon, statIconHtml, tokenise, KEYS: Object.keys(SHAPES), MARKS };
})(typeof globalThis !== "undefined" ? globalThis : this);

if (typeof module !== "undefined" && module.exports) {
  module.exports = globalThis.StatIcons;   // 讓測試在 node 下載得動
}
