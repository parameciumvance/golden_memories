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

  /* 01-180R、01-174L：上指比下指短，拇指從掌背斜向左下，壓在兩根彎指上。
   * 先鋪暗金底，再疊指面。縮到 10px 時，指縫仍有底色把整隻手連起來。 */
  set: [
    ["M11.5 4.4H17.8L23.8 10V11C23.8 12.1 23.3 12.7 23.1 13.7L18.1 18.7"
     + "C15.3 18.7 15.4 17.4 13.5 18.5L10 19Q9.2 17.3 7.7 16.6L7.5 14.2"
     + "L9 11.6Q9.4 11.1 8.5 11.1Z", "setShade"],
    // 併攏的兩指與下方較細的彎指
    ["M3.5 4.4H15.2L8.5 11.1H1.6a1.4 1.4 0 0 1 0-2.8H9a.6.6 0 0 0 0-1.2H3.5a1.35 1.35 0 0 1 0-2.7Z"
     + "M8 13.2Q8.5 15 10.4 15.4L8.5 16.8C6.8 16.6 6.5 15.1 8 13.2Z"
     + "M10.3 16.6 13.4 15Q13.9 14.7 14.1 15.3L14.5 16.9Q14.7 17.9 13.5 18.5"
     + "L11.2 19.5C9.2 20.3 8.3 17.6 10.3 16.6Z", "set"],
    // 掌背連到拇指，弧形指縫下露出另一根彎指
    ["M9.4 11.7 15.3 5.7Q17.4 3.5 20.1 5.1L22.2 6.3Q23.8 7.3 23.8 9.5V11"
     + "C23.8 12.2 22.8 12.9 21.6 12.5L17.7 11.1Q15.7 10.4 14.2 11.8L11.9 14C10.1 15.7 7.7 13.5 9.4 11.7Z"
     + "M23.1 13.7C22.5 16.7 20.6 18.7 18.1 18.7Q16.5 18.7 16 16.9L15.2 13.7"
     + "Q14.8 11.4 17.4 12.2L21.1 13.5Q22.1 13.8 23.1 13.7Z", "setLight"]],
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

/* 卡圖那一角被遮掉的黃色閃電。
 *
 * 不是 SHAPES.atk。那一個是**行內排版用**的閃電，主軸離水平 74 度——立起來是為了不在
 * 一行字裡橫向吃掉太多寬度。卡面印的那一道躺得多了（約 45 度），而這裡要接的正是卡面
 * 那一道：遮罩只蓋住數字那一格，閃電的左下尖端露在遮罩之外，現在就看得見。補畫的這段
 * 要與露出來的那一截接得上，所以角度與位置照卡面量，不能沿用行內那一版再轉一下。
 *
 * 量法：把 180 張卡的該角對齊成同一邊（R 卡左右鏡像），取黃色像素（HSV 色相
 * 0.10~0.16、飽和 >.55、亮度 >.55）疊加。數字會擋住一部分，所以改用 142 張個位數
 * 攻擊力的卡再疊一次——數字窄，閃電露得多。得到的形狀是一道由左下尖端往右上、
 * 尖端落在遮罩框左下角外、右上端越出卡緣的閃電。
 *
 * viewBox 就是遮罩那一格本身（卡寬 29% × 卡高 15.5%，於 370×535 的卡圖上是 107×83），
 * 所以路徑座標可以直接照量到的位置寫。越出 viewBox 的兩端由 svg 自己裁掉——那兩截
 * 本來就在遮罩之外，由卡圖自己畫。 */
const CARD_BOLT = "M108 -12 L32.2 37.4 L47.5 49.3 L6 90 L81.8 40.6 L66.6 28.7 Z";

function cardBolt() {
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 107 83");
  svg.setAttribute("preserveAspectRatio", "none");   // viewBox 與遮罩框同比例，不會變形
  svg.setAttribute("class", "atkbolt");
  svg.setAttribute("aria-hidden", "true");           // 純裝飾，數值由旁邊的數字說
  svg.setAttribute("focusable", "false");
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", CARD_BOLT);
  path.setAttribute("class", "sp-atk");
  svg.appendChild(path);
  return svg;
}

/* 合計攻擊力後面那個發光體。原作是**兩道鋸齒閃電交叉成 X**，不是八芒星——四個尖端
 * 落在對角線上（量 `教學3.jpg` 的上方那一組：尖端在 -42.4°／-143.2°／+37.9°／+140.2°，
 * 離中心 51.8～73.5px，外接框 114×97px），中間被白色數字蓋住，所以交叉處看不到。
 *
 * 舊版用 clip-path 切八芒星，長芒在上下左右，遠看是一個垂直十字——那是照印象畫的，
 * 與 SET 圖示同一個毛病（見 docs/icons-ja.md）。
 *
 * 兩道各自成一條 path，不是一個自交的多邊形：自交的 clip-path 要靠填充規則決定哪裡算
 * 內部，兩條獨立的閃電既好讀也好改。viewBox 取 100×100，百分比即座標。 */
const BURST_BOLTS = [
  // 左上 ↔ 右下。尖端 (13,18) 與 (100,95)，中段一個折角。
  "M13 18 L34 45 L57 60 L100 95 L69 48 L45 31 Z",
  // 右上 ↔ 左下。尖端 (96,0) 與 (0,99)。
  "M96 0 L57 25 L35 54 L0 99 L47 66 L69 37 Z",
];

/* 回傳那兩道閃電。不放進 SHAPES：那裡是效果文與資訊列用的數值圖示，
 * 這一個不是數值，也不該出現在規則頁的圖例裡。 */
function burstBolts() {
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("class", "burst-bolts");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  for (const d of BURST_BOLTS) {
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  }
  return svg;
}

root.StatIcons = { statIcon, statIconHtml, cardBolt, burstBolts, tokenise,
                   KEYS: Object.keys(SHAPES), MARKS };
})(typeof globalThis !== "undefined" ? globalThis : this);

if (typeof module !== "undefined" && module.exports) {
  module.exports = globalThis.StatIcons;   // 讓測試在 node 下載得動
}
