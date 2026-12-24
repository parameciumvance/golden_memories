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
  /* 回傳 {ok: true} 或 {ok: false, issue: {code, values}}。

     回報的是理由的種類與具名值，不是句子——成句在呈現層（app.js 的 reasonText），
     和引擎走同一條路（design 決策 4）。這支在 node 下受測，而 node 下沒有介面語言
     可言；回傳中文等於把語言釘死在一個根本不知道誰要讀它的地方。
     meta 是 /api/meta 的整份回應（要 deck_pages、characters、cards 三個鍵）。 */
  function checkDeckShape(spec, meta) {
    const badIssue = (code, values) => ({ ok: false, issue: { code, values: values || {} } });

    if (spec === null || typeof spec !== "object" || Array.isArray(spec)) {
      return badIssue("import_not_a_deck");
    }
    if (typeof spec.character !== "string" || !spec.character) {
      return badIssue("import_no_character");
    }
    const chars = meta.characters || [];
    const ch = chars.find((c) => c.id === spec.character);
    if (!ch) {
      return badIssue("import_character_unknown", { character: spec.character });
    }
    if (spec.name !== undefined && typeof spec.name !== "string") {
      return badIssue("import_name_not_text");
    }
    if (spec.id !== undefined && typeof spec.id !== "string") {
      return badIssue("import_id_not_text");
    }

    // ---- 對頁 ----
    if (!Array.isArray(spec.pages)) {
      return badIssue("import_pages_not_array");
    }
    const want = meta.deck_pages;
    if (spec.pages.length !== want) {
      return badIssue("import_wrong_page_count", { expected: want, actual: spec.pages.length });
    }
    const cards = meta.cards || {};
    for (let i = 0; i < spec.pages.length; i++) {
      const pair = spec.pages[i];
      if (!Array.isArray(pair) || pair.length !== 2) {
        return badIssue("import_page_not_a_pair", { page: i + 1 });
      }
      for (let k = 0; k < 2; k++) {
        const n = pair[k];
        const slot = k === 0 ? "L" : "R";
        if (n === null) continue;        // 空格由伺服器的規則驗證去管，不在結構這一層擋
        if (typeof n !== "string") {
          return badIssue("import_slot_not_a_number", { page: i + 1, slot });
        }
        /* 卡號查卡表：放行一個不存在的卡號，編輯器會把它渲染成空格，
           看起來像玩家自己沒填——錯誤就此沉默，正是這個 change 要修的那種坑。 */
        if (!Object.prototype.hasOwnProperty.call(cards, n)) {
          return badIssue("import_card_unknown", { page: i + 1, slot, number: n });
        }
      }
    }

    // ---- 能力 ----
    if (spec.skills !== undefined) {
      if (!Array.isArray(spec.skills)) {
        return badIssue("import_skills_not_array");
      }
      const seen = {};
      for (const name of spec.skills) {
        if (typeof name !== "string") {
          return badIssue("import_skill_not_text");
        }
        const sk = (ch.skills || []).find((s) => s.name_ja === name);
        if (!sk) {
          return badIssue("import_skill_not_on_character",
                     { skill: name, character: ch.name_ja });
        }
        if (!sk.implemented) {
          return badIssue("import_skill_unimplemented", { skill: sk.name_ja });
        }
        if (seen[sk.side]) {
          return badIssue("import_two_skills_on_side", { side: sk.side });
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
