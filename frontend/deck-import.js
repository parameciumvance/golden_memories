"use strict";

/* 匯入牌組的結構檢查：純資料進、純結果出，不碰 DOM 也不碰 localStorage。
 *
 * 為什麼獨立成一支：匯入是這份前端唯一一條「外來資料」的入口，原本卻完全不驗證——
 * 只確認 character 存在且 pages 是陣列就直接寫進 localStorage，不合法的牌組會安靜
 * 混進選單，要按下開始對戰才被伺服器擋下。前端其餘部分綁著 DOM 所以測不到，但這一段
 * 沒有理由測不到，所以抽出來讓 node 也載得動（檔尾的 module.exports）。
 *
 * 分工：這裡只管「形狀」——欄位型別、對頁數、卡號與能力存不存在。
 * 「規則上合不合法」（顏色、指定頁面位置、對頁填滿沒有）一律問伺服器，
 * 規則權威是引擎，前端不自己再寫一份。見 design 決策 5。
 */

(function (root) {
  /* 回傳 {ok: true} 或 {ok: false, reason: "<給人看的理由>"}。
     meta 是 /api/meta 的整份回應（要 deck_pages、characters、cards 三個鍵）。 */
  function checkDeckShape(spec, meta) {
    const bad = (reason) => ({ ok: false, reason });

    if (spec === null || typeof spec !== "object" || Array.isArray(spec)) {
      return bad("不是一個牌組物件");
    }
    if (typeof spec.character !== "string" || !spec.character) {
      return bad("缺少角色（character）");
    }
    const chars = meta.characters || [];
    const ch = chars.find((c) => c.id === spec.character);
    if (!ch) {
      return bad(`角色「${spec.character}」不存在`);
    }
    if (spec.name !== undefined && typeof spec.name !== "string") {
      return bad("名稱（name）不是文字");
    }
    if (spec.id !== undefined && typeof spec.id !== "string") {
      return bad("識別碼（id）不是文字");
    }

    // ---- 對頁 ----
    if (!Array.isArray(spec.pages)) {
      return bad("對頁（pages）不是陣列");
    }
    const want = meta.deck_pages;
    if (spec.pages.length !== want) {
      return bad(`牌組須固定 ${want} 對頁，這副有 ${spec.pages.length} 對`);
    }
    const cards = meta.cards || {};
    for (let i = 0; i < spec.pages.length; i++) {
      const pair = spec.pages[i];
      if (!Array.isArray(pair) || pair.length !== 2) {
        return bad(`第 ${i + 1} 對頁不是「左右兩格」的陣列`);
      }
      for (let k = 0; k < 2; k++) {
        const n = pair[k];
        const side = k === 0 ? "左" : "右";
        if (n === null) continue;        // 空格由伺服器的規則驗證去管，不在結構這一層擋
        if (typeof n !== "string") {
          return bad(`第 ${i + 1} 對頁${side}格不是卡號也不是空格`);
        }
        /* 卡號查卡表：放行一個不存在的卡號，編輯器會把它渲染成空格，
           看起來像玩家自己沒填——錯誤就此沉默，正是這個 change 要修的那種坑。 */
        if (!Object.prototype.hasOwnProperty.call(cards, n)) {
          return bad(`第 ${i + 1} 對頁${side}格的卡號「${n}」不在卡表中`);
        }
      }
    }

    // ---- 能力 ----
    if (spec.skills !== undefined) {
      if (!Array.isArray(spec.skills)) {
        return bad("能力（skills）不是陣列");
      }
      const seen = {};
      for (const name of spec.skills) {
        if (typeof name !== "string") {
          return bad("能力（skills）裡有不是文字的項目");
        }
        const sk = (ch.skills || []).find((s) => s.name_ja === name);
        if (!sk) {
          return bad(`能力「${name}」不是${ch.name || ch.name_ja}的能力`);
        }
        if (!sk.implemented) {
          return bad(`能力「${sk.name || name}」尚未實作，掛不上去`);
        }
        if (seen[sk.side]) {
          return bad(`${sk.side === "mamodo" ? "魔物" : "搭檔"}側掛了兩個能力，每側至多一個`);
        }
        seen[sk.side] = true;
      }
    }

    return { ok: true };
  }

  /* 兩副牌組是不是「同一副」：比對角色、能力與對頁，不看 id 與 name。
     用在匯入的識別碼相撞處理——內容相同視為備份還原，略過即可（design 決策 6）。 */
  function sameDeckContent(a, b) {
    if (!a || !b) return false;
    if (a.character !== b.character) return false;
    const skills = (d) => (d.skills || []).slice().sort();
    const sa = skills(a), sb = skills(b);
    if (sa.length !== sb.length || sa.some((s, i) => s !== sb[i])) return false;
    const pa = a.pages || [], pb = b.pages || [];
    if (pa.length !== pb.length) return false;
    for (let i = 0; i < pa.length; i++) {
      const x = pa[i] || [], y = pb[i] || [];
      if (x.length !== y.length || x.some((n, k) => n !== y[k])) return false;
    }
    return true;
  }

  root.DeckImport = { checkDeckShape, sameDeckContent };
})(typeof globalThis !== "undefined" ? globalThis : this);

if (typeof module !== "undefined" && module.exports) {
  module.exports = globalThis.DeckImport;   // 讓 tests/test_deck_import.py 在 node 下載得動
}
