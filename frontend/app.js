"use strict";

/* Golden Memories 對戰前端。
 * 核心：伺服器一次回傳整回合的有序 events（每則都附完整盤面快照），
 * 前端逐事件「演出」——開牌→效果→攻擊(傷害浮字/HP流失)→SET→進回合，可跳過。 */

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
/* 伺服器的錯誤回應帶的是結構化理由（`{code, values}`，見 engine/issues.py），不是句子。
   把它掛在 error 上而不是塞進訊息字串——`new Error({...})` 的結果是 "[object Object]"。 */
const api = (path, opts) => fetch(path, opts).then(async (r) => {
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const detail = data.detail;
    const err = new Error(typeof detail === "string" ? detail : r.statusText);
    err.issue = detail && typeof detail === "object" ? detail : null;
    throw err;
  }
  return data;
});

/* 例外要給人看時一律經這裡：有結構化理由就按當前語言成句，沒有就退回原訊息。 */
const errText = (e) => (e && e.issue ? reasonText(e.issue) : (e && e.message) || "");

const PLAYER = 0, OPP = 1;

/* 卡片文字的回退鏈：當前語言 → 日文原值 → 最後手段。見 i18n.js 的 text()。
   伺服器給的譯文對照裡沒有日文（它是權威資料本身），所以日文介面會自然落回 `ja`。 */
const tx = (field, ja, last) => I18n.text(field, ja, last);
let CARDS = {};  // 卡號 → 卡面資料（/api/meta 提供，公開遊戲資料）
let HAS_ART = true;  // 卡圖是否安裝；沒有時頭像退回文字圓片
let META = null;     // /api/meta 整份（牌組編輯器要角色、能力與組牌位置資訊）

const state = {
  matchId: null,
  maxHp: [1, 1],
  snapshot: null,
  board: null,     // 畫面上的盤面：{hps,hearts,shields,atks,sets,pages:[pv|null,pv|null],first,round}
  skip: false,
  playing: false,
  slots: [null, null, null],  // 候選槽位 → 牌組頁 index（維持卡片位置用）
  slotted: [],                // 依槽位排好的候選（鍵盤 1/2/3 對應視覺位置）
  // 新回合開始到雙方開牌之間，事件帶的 atks 一律不採用，見 updateBoard 的註解
  atkFrozen: true,
};

// ---------- 卡號工具 ----------

/* 由卡號組出可渲染的頁面。連号加成是規則判定，一律用伺服器給的旗標，前端不自行判斷。 */
function pageFromNumbers(nums, atk, consecutive) {
  if (!nums) return null;
  const [l, r] = nums;
  return { left: CARDS[l], right: CARDS[r], atk, consecutive: !!consecutive };
}

// ---------- 開始畫面 ----------

async function loadMeta() {
  META = await api("/api/meta");
  await loadCatalogues();
  CARDS = META.cards || {};
  $("version").textContent = "v: " + META.version;
  fillDeckSelects();
  HAS_ART = !!META.assets_installed;
  $("start-hint").textContent = HAS_ART ? "" : "（未安裝卡圖，將以卡面文字呈現）";
}

/* 介面文本目錄。可用語言由伺服器回報（localization〈可用語言由伺服器回報〉），
   前端不自己寫死一份清單——寫兩處必然漂移。 */
async function loadCatalogues() {
  const langs = (META.languages || []).map((l) => l.code);
  await Promise.all(langs.map(async (code) => {
    try {
      I18n.setCatalogue(code, await api(`/i18n/${code}.json`));
    } catch (e) {
      console.error(`[i18n] 載不到 ${code} 的介面文本`, e);
    }
  }));
  I18n.setLang(chooseLanguage(langs));
}

/* 選語言：記住的選擇 → 瀏覽器語言 → 伺服器給的預設。 */
function chooseLanguage(langs) {
  const saved = localStorage.getItem(LANG_KEY);
  if (saved && langs.includes(saved)) return saved;
  for (const want of navigator.languages || []) {
    const hit = langs.find((c) => c.toLowerCase() === want.toLowerCase())
      || langs.find((c) => c.split("-")[0] === want.split("-")[0]);
    if (hit) return hit;
  }
  return META.default_language || langs[0];
}

const LANG_KEY = "golden.lang.v1";


/* 把伺服器回報的理由成句。
 *
 * 伺服器給的是種類與具名值（見 engine/issues.py），不是句子——規則層不該知道
 * 「mamodo」在繁中叫「魔物」、英文叫 Mamodo。這裡是那個知識唯一該待的地方
 * （design 決策 4；`SIDE_NAMES` 原本在引擎裡，已隨本次改動刪除）。 */
function reasonText(iss) {
  const v = { ...(iss?.values || {}) };
  if (v.side) v.side = I18n.t("side." + v.side);
  let code = iss?.code || "illegal";
  // 卡片未實作但資料沒給原因時，別讓文案長出一對空括號
  if (code === "card_unimplemented" && !v.why) code = "card_unimplemented_no_reason";
  return I18n.t("reason." + code, v);
}

const reasonsText = (list) => (list || []).map(reasonText).join("／");

/* 本地就能判斷的理由也走同一條路，形狀與伺服器一致——兩種形狀會讓呼叫端得分兩路處理。 */
const localIssue = (code, values) => ({ code, values: values || {} });

/* 牌組選單：預設牌組 + 這台瀏覽器裡的自訂牌組（值為 `custom:<id>`）。
   AI 那一欄只給預設——對手由伺服器載入，自訂牌組不在伺服器上。 */
function fillDeckSelects() {
  const keep = { you: $("your-deck").value, ai: $("ai-deck").value };
  for (const [sel, withCustom] of [[$("your-deck"), true], [$("ai-deck"), false]]) {
    sel.innerHTML = "";
    for (const d of META.decks) {
      const o = document.createElement("option");
      o.value = d.id;
      const chname = d.character ? `${tx(d.character.name, d.character.name_ja)}・` : "";
      o.textContent = `${d.name}（${chname}${d.pages}頁 · HP${d.hp}）`;
      if (d.skills?.length) o.title = d.skills.map(
        (sk) => `${tx(sk.name, sk.name_ja)}：${tx(sk.text, sk.text_ja)}`).join("\n");
      sel.appendChild(o);
    }
    if (!withCustom) continue;
    const mine = customDecks();
    for (const id of Object.keys(mine)) {
      const spec = mine[id];
      const o = document.createElement("option");
      o.value = "custom:" + id;
      const chObj = charOf(spec.character);
      const ch = chObj ? tx(chObj.name, chObj.name_ja) : spec.character;
      const pages = (spec.pages || []).length;
      /* 自訂牌組顯示的資訊要和預設牌組一樣多。HP 得問伺服器，所以先列出其餘的，
         回來再補——不讓整個選單等一輪請求。 */
      o.textContent = `${spec.name}（自訂 · ${ch}・${pages}頁）`;
      sel.appendChild(o);
      deckStatusOf(o.value).then((st) => {
        if (!o.isConnected) return;
        if (st.ok) o.textContent = `${spec.name}（自訂 · ${ch}・${pages}頁 · HP${st.hp}）`;
        else if (st.ok === false) o.textContent = `${spec.name}（自訂 · ${ch}・${pages}頁 · 不合法）`;
      });
    }
  }
  if (keep.you) $("your-deck").value = keep.you;
  if (keep.ai) $("ai-deck").value = keep.ai;
  else if (META.decks.length > 1) $("ai-deck").selectedIndex = 1;
  if (!$("your-deck").value) $("your-deck").selectedIndex = 0;
  syncEditBtn();
  syncStartBtn();
}

/* 編輯鈕一直都能按：選預設牌組時是「以它為底複製一份來改」（預設牌組本身不動），
   選自訂牌組時才是真的編輯它。按鈕上要寫清楚待會會發生哪一件事。 */
function syncEditBtn() {
  const mine = $("your-deck").value.startsWith("custom:");
  $("edit-btn").textContent = mine ? "編輯這副牌組" : "以這副為底編輯";
}

/* 選到不合法的牌組就把開始鈕停掉，並寫出理由——不該讓人按下去才被伺服器以 400 擋下。
   合法性問的是和牌組一覽同一份快取（design 決策 4）。 */
function syncStartBtn() {
  const value = $("your-deck").value;
  const note = $("deck-note");
  if (!value) return;
  note.className = "hint deck-note";
  note.textContent = "";
  note.title = "";
  $("start-btn").disabled = false;
  if (!value.startsWith("custom:")) return;    // 預設牌組一定合法，不必等
  note.textContent = "檢查中…";
  deckStatusOf(value).then((st) => {
    if ($("your-deck").value !== value) return;   // 期間又換過牌組，這個結果已經過期
    if (st.unknown) {
      note.className = "hint deck-note warn";
      note.textContent = "無法驗證這副牌組（連不上伺服器）";
      $("start-btn").disabled = false;            // 問不到就別擋人，開局時伺服器還會再驗一次
      return;
    }
    if (st.ok) {
      note.textContent = `HP ${st.hp}`;
      $("start-btn").disabled = false;
    } else {
      const why = reasonsText(st.errors) || I18n.t("reason.illegal");
      note.className = "hint deck-note bad";
      note.textContent = "這副牌組還不能開打：" + why;
      note.title = why;
      $("start-btn").disabled = true;
    }
  });
}

async function startMatch() {
  $("start-hint").textContent = "";
  try {
    const data = await api("/api/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(matchBody()),
    });
    state.matchId = data.match_id;
    state.maxHp = [data.snapshot.you.hp, data.snapshot.opponent.hp];
    $("log").innerHTML = "";
    $("start").classList.add("hidden");
    $("battle").classList.remove("hidden");
    $("result").classList.add("hidden");
    state.slots = [null, null, null];
    applySnapshot(data.snapshot, { resetBoard: true });
  } catch (e) {
    $("start-hint").textContent = errText(e);
  }
}

/* 自訂牌組不在伺服器上，所以開局時整副隨請求送過去（deck_spec）。
   引擎照樣會驗一次——規則權威在引擎，編輯器的即時檢查只是回饋。 */
function matchBody() {
  const v = $("your-deck").value;
  const body = { opponent_deck: $("ai-deck").value };
  if (v.startsWith("custom:")) {
    const spec = customDecks()[v.slice(7)];
    if (!spec) throw new Error("找不到這副自訂牌組");
    body.deck_spec = { name: spec.name, character: spec.character,
                       skills: spec.skills, pages: spec.pages };
  } else {
    body.deck = v;
  }
  return body;
}

// ---------- 卡片 / 頁面渲染 ----------

function cardEl(c, { mini = false } = {}) {
  const el = document.createElement("div");
  el.className = `card ${c ? c.rarity : "c"} ${c ? c.color : ""}` + (mini ? " mini" : "");
  if (!c) { el.innerHTML = `<div class="eff">（無卡）</div>`; return el; }
  el.dataset.number = c.number;
  el.title = "右鍵看完整卡圖與效果";
  el.oncontextmenu = (e) => { e.preventDefault(); showCardDetail(c); };
  // 沒有卡圖時的備援數值；有卡圖時改由卡圖上的覆蓋層顯示，見 artWithOverlay
  const atkBadge = document.createElement("div");
  atkBadge.className = "atk";
  atkBadge.textContent = c.atk;
  el.appendChild(atkBadge);
  const art = document.createElement("div");
  art.className = "art";
  art.textContent = tx(c.attribute, c.attribute_ja) || tx(c.name, c.name_ja) || "";
  if (c.image) {
    artWithOverlay(c, (wrap) => {
      art.textContent = "";
      art.classList.add("hasimg");
      art.appendChild(wrap);
      atkBadge.remove();
    });
  }
  el.appendChild(art);
  const banner = document.createElement("div");
  banner.className = "banner";
  banner.textContent = tx(c.name, c.name_ja, c.number);
  el.appendChild(banner);
  const eff = document.createElement("div");
  eff.className = "eff";
  for (const [i, line] of effectLines(c).entries()) {
    const ln = document.createElement("div");
    ln.className = i === 0 ? "eff-do" : "eff-cond";
    ln.textContent = line;
    eff.appendChild(ln);
  }
  el.appendChild(eff);
  const meta = document.createElement("div");
  meta.className = "meta";
  meta.innerHTML = `<span>${c.number}</span><span>${(c.rarity || "").toUpperCase()}</span>`;
  el.appendChild(meta);
  return el;
}

/* 卡圖上印的攻擊力是「金色化前」的數值，而本作全卡固定金色化（攻 +1，見 cards.GOLDEN_ATK_BONUS），
 * 所以卡圖印的永遠比引擎實際使用的少 1。第 1 彈 180 張裡只有 01-015L 是金色化後的截圖。
 * 那個數字不作數，就整塊蓋掉——而且不補印正確值：原作場上的卡本來就只畫見開き的合計
 * 攻擊力、不畫單張，所以蓋成空白才是照原作（合計見 .atk-total，單張見右鍵的卡片詳情）。
 * 這同時解掉一個版面衝突：合計攻擊力的星芒正落在這兩個角上，先前兩個數字會疊在一起。
 *
 * 數字印在左上（R 卡）或右上（L 卡）——L/R 版面是鏡像的，故看卡號尾碼決定邊。
 * 卡圖都經 tools/align_cards.py 裁成同一個卡框，所以一組尺寸對 180 張通用，見 .atkover。
 * 尺寸驗收方式：把遮罩畫進 180 張卡圖做成接觸印樣，看有沒有白字漏在外面。
 * 覆蓋層掛在一層與卡圖等大的 .artwrap 裡，百分比才是對卡圖本身算的——.art 會把卡圖
 * 下半截裁掉，直接拿 .art 當基準會算錯。 */
function artWithOverlay(c, onReady) {
  const img = new Image();
  img.className = "artimg";
  img.alt = "";
  img.onload = () => {
    const wrap = document.createElement("div");
    wrap.className = "artwrap";
    wrap.appendChild(img);
    const over = document.createElement("div");
    over.className = "atkover " + (c.number.endsWith("L") ? "right" : "left");
    over.setAttribute("aria-hidden", "true");   // 純遮罩，沒有內容可讀
    wrap.appendChild(over);
    onReady(wrap);
  };
  img.src = c.image;
}

/* SET 卡的文字格式是「SET：<效果>。<條件>時發動。」──把條件句切成獨立一行，
 * 讓「做什麼」和「何時發動」在卡面上一眼分得開。非 SET 卡原樣回傳。 */
function effectLines(c) {
  const text = tx(c.effect, c.effect_ja).trim();
  if (!text) return [];
  if (c.effect_icon !== "set") return [text];
  const m = /^(.*?[。])\s*([^。]*(?:發動|発動)[。]?)$/.exec(text);
  return m ? [m[1], m[2]] : [text];
}

function pageInner(page, opts) {
  const row = document.createElement("div");
  row.className = "cardrow";
  row.appendChild(cardEl(page.left, opts));   // 左卡
  row.appendChild(cardEl(page.right, opts));  // 右卡（左右並排＝一個見開き跨頁）
  return row;
}

/* 本回合合計攻擊力，疊在該方見開き的正中央。
 * 不加「對手／你」標籤：位置已經說明了是誰的。
 * 也不掛「連号+2」：那是選牌時才需要判斷的事，候選那一組上已經標了（見 renderHand）；
 * 打出來之後只剩這個合計要讀，旁邊掛標籤反而把它從正中心推歪。 */
function renderAtkTotal(side) {
  const idx = side === "opp" ? OPP : PLAYER;
  const b = state.board;
  const el = $("atk-" + side);
  const shown = b && b.shown[idx];
  const val = shown ? String(b.atks[idx]) : "–";
  const changed = el.dataset.val !== undefined && el.dataset.val !== val && shown;
  el.dataset.val = val;
  el.classList.toggle("empty", !shown);
  el.innerHTML = `<span class="atk-burst"><span class="atk-num">${val}</span></span>`;
  if (changed) pulse(el.querySelector(".atk-num"), "bump");
}

function renderPageSlot(slotId, page, { flip = false } = {}) {
  const slot = $(slotId);
  const side = slotId.startsWith("opp") ? "opp" : "you";
  const idx = side === "opp" ? OPP : PLAYER;
  if (state.board) {
    state.board.shown[idx] = !!page;
    state.board.consecutives[idx] = !!(page && page.consecutive);
    if (page) state.board.atks[idx] = page.atk;
  }
  renderAtkTotal(side);
  slot.innerHTML = "";
  if (!page) return;  // 空頁面槽留白（不畫框）
  const wrap = document.createElement("div");
  wrap.className = "page" + (flip ? " flip-in" : "");
  wrap.appendChild(pageInner(page));
  slot.appendChild(wrap);
}

// ---------- 玩家資訊列 ----------

/* 版面照原作（教學2 的中央截圖）：HP 是一條橫跨整列的粗條，放在畫面最外緣
 * （對手的在最上、我方的在最下）；其餘資訊擠在靠中央的那一列，順序是
 * 先/後 徽章 → 魔物＋搭檔頭像 → 心之力 →（我們多加的盾）→ set格。
 * 兩列的上下順序由 CSS 的 column / column-reverse 決定，HTML 只有一種寫法。
 *
 * 列最外側那個圓形凹槽是 set格，不是牌堆：教學2 右欄寫明「效果使用後不會馬上發動，
 * 而是保存在場上的 set 格」，配的圖就是這個圓。原作的對戰畫面沒有山札剩餘數。 */
function barHtml(side, b, idx) {
  const hp = b.hps[idx], mhp = state.maxHp[idx] || hp || 1;
  const pct = Math.max(0, Math.min(100, (hp / mhp) * 100));
  const view = idx === PLAYER ? state.snapshot?.you : state.snapshot?.opponent;
  const name = view?.name || (idx === PLAYER ? "你" : "AI");
  const isFirst = b.first === idx;
  return `<div class="hprow">
      <span class="hpheart">♥</span>
      <span class="hpnum"><span id="hpnum-${side}">${hp}</span><small>/${mhp}</small></span>
      <div class="hpbar"><div class="hpfill" id="hpfill-${side}" style="width:${pct}%"></div></div>
    </div>
    <div class="inforow">
      <span class="firsttag ${isFirst ? "first" : "second"}"
        title="${isFirst ? "本回合先攻" : "本回合後攻"}">${isFirst ? "先" : "後"}</span>
      ${avatarsHtml(idx)}
      <span class="pname">${esc(name)}</span>
      <span class="gem heart" id="heart-${side}" title="心之力"><i></i>${b.hearts[idx]}</span>
      <span class="stat shield ${b.shields[idx] ? "" : "off"}" id="shield-${side}">盾 ${b.shields[idx]}</span>
      <button type="button" class="setslot ${b.sets[idx] ? "held" : "empty"}" id="set-${side}"
        data-setowner="${idx}"
        title="${b.sets[idx]
          ? (idx === PLAYER ? "set格：保存中　點擊看設了什麼" : "set格：保存中（對手的內容看不到）")
          : "set格：空"}">SET</button>
    </div>`;
}

/* 原作的做法：資訊列放魔物與搭檔兩個頭像，點下去才看能力（教學2「點擊角色頭像能確認角色效果」）。
 * 頭像沒有獨立素材，是專用卡卡面角落星框裡的那張臉，故以卡圖裁切呈現（見 Character.avatar）。 */
function avatarsHtml(idx) {
  const view = idx === PLAYER ? state.snapshot?.you : state.snapshot?.opponent;
  const ch = view?.character;
  if (!ch) return "";
  const slots = [
    ["mamodo", ch.avatar, tx(ch.name, ch.name_ja)],
    ["partner", ch.partner_avatar, tx(ch.partner, ch.partner_ja)],
  ];
  return `<span class="avatars">` + slots.map(([side, av, nm]) => {
    if (!nm) return "";
    const art = HAS_ART && av ? avatarStyle(av) : "";
    return `<button type="button" class="avatar${art ? "" : " noart"}" style="${art}"
      data-actor="${idx}" data-skillside="${side}"
      title="${esc(nm)}　點擊看能力" aria-label="${esc(nm)}的角色能力"
      ><span class="initial">${esc(nm.slice(0, 1))}</span></button>`;
  }).join("") + `</span>`;
}

/* 把「卡圖的哪一塊」換成 CSS 背景定位。rect 是 0〜1 的比例，與卡圖解析度無關。 */
function avatarStyle(av) {
  const [x, y, w, h] = av.rect;
  if (!(w > 0 && h > 0)) return "";
  const px = w < 1 ? (x / (1 - w)) * 100 : 0;
  const py = h < 1 ? (y / (1 - h)) * 100 : 0;
  return `background-image:url(assets/cards/${encodeURIComponent(av.card)}.jpg);`
       + `background-size:${(100 / w).toFixed(2)}% ${(100 / h).toFixed(2)}%;`
       + `background-position:${px.toFixed(2)}% ${py.toFixed(2)}%;`;
}

// ---------- 角色能力浮層 ----------

/* 浮層刻意掛在 <body> 上、絕對定位：資訊列是固定高度的區域，能力不能把它撐開。
 * 也因此 renderBars() 重繪資訊列時浮層不會被清掉，只需重新對位。 */
let popFor = null;   // 目前展開的頭像識別 `${actor}:${side}`，再點一次就收起

function skillPop() {
  let el = $("skillpop");
  if (!el) {
    el = document.createElement("div");
    el.id = "skillpop";
    el.className = "skillpop";
    document.body.appendChild(el);
  }
  return el;
}

function hideSkillPop() {
  popFor = null;
  const el = $("skillpop");
  if (el) el.classList.remove("show");
  for (const b of document.querySelectorAll(".avatar.open")) b.classList.remove("open");
}

function showSkillPop(btn) {
  const actor = Number(btn.dataset.actor);
  const side = btn.dataset.skillside;
  const key = `${actor}:${side}`;
  if (popFor === key) { hideSkillPop(); return; }
  hideSkillPop();

  const view = actor === PLAYER ? state.snapshot?.you : state.snapshot?.opponent;
  const ch = view?.character;
  const owner = side === "mamodo" ? tx(ch?.name, ch?.name_ja) : tx(ch?.partner, ch?.partner_ja);
  const mine = (view?.skills || []).filter((sk) => sk.side === side);

  const body = mine.length
    ? mine.map((sk) => `<div class="sk">
        <div class="sk-name">${esc(tx(sk.name, sk.name_ja))}<span class="sk-ja">${esc(sk.name_ja)}</span></div>
        <div class="sk-text">${esc(tx(sk.text, sk.text_ja))}</div>
        <div class="sk-ja-text">${esc(sk.text_ja)}</div>
      </div>`).join("")
    : `<div class="sk-none">這一側沒有掛能力</div>`;

  const el = skillPop();
  el.innerHTML = `<div class="sk-owner">${esc(owner || "")}</div>${body}`;
  el.classList.add("show");
  btn.classList.add("open");
  popFor = key;
  placeSkillPop(btn);
}

/* 對準頭像，但夾在視窗內，避免貼邊時被切掉。 */
function placeSkillPop(btn) {
  const el = $("skillpop");
  if (!el || !btn) return;
  const r = btn.getBoundingClientRect();
  const w = el.offsetWidth, h = el.offsetHeight;
  const margin = 8;
  let left = r.left + r.width / 2 - w / 2;
  left = Math.max(margin, Math.min(left, window.innerWidth - w - margin));
  // 預設放在頭像下方；下方空間不夠就翻到上方
  let top = r.bottom + 6;
  if (top + h > window.innerHeight - margin) top = Math.max(margin, r.top - h - 6);
  el.style.left = `${Math.round(left + window.scrollX)}px`;
  el.style.top = `${Math.round(top + window.scrollY)}px`;
}

function currentPopButton() {
  if (!popFor) return null;
  const [actor, side] = popFor.split(":");
  return document.querySelector(`.avatar[data-actor="${actor}"][data-skillside="${side}"]`);
}

document.addEventListener("click", (e) => {
  const btn = e.target.closest?.(".avatar");
  if (btn) { showSkillPop(btn); return; }
  const slot = e.target.closest?.(".setslot");
  if (slot) { showSetDetail(+slot.dataset.setowner); return; }
  if (!e.target.closest?.("#skillpop")) hideSkillPop();
});

/* 點 SET 格看自己設了什麼。SET 是「登錄起來等條件成立」，隔了幾回合就記不得了。
 * 只看得到自己的：對手的 SET 是隱藏資訊，知不知道會改變選牌（伺服器也不送內容，
 * 見 views._opponent_view）。 */
let setToastTimer = null;
function showSetDetail(owner) {
  const own = owner === PLAYER;
  const set = own ? state.snapshot?.you?.set : null;
  /* toast 本身不會自己消失（演出流程靠下一步收掉），這裡是玩家主動點的，自己收 */
  const say = (t) => { toast(t); clearTimeout(setToastTimer); setToastTimer = setTimeout(hideToast, 2200); };
  if (!own) {
    say(state.snapshot?.opponent?.has_set
      ? "對手的 SET 格有東西，但內容看不到。" : "對手的 SET 格是空的。");
    return;
  }
  if (!set) { say("你的 SET 格是空的。"); return; }
  const card = CARDS[set.source];
  if (!card) { say(`SET：${set.source}`); return; }
  showCardDetail(card, `第 ${set.registered_round} 回合登錄的 SET　·　條件成立的回合結束時發動`);
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideSkillPop(); });
window.addEventListener("resize", () => placeSkillPop(currentPopButton()));

function renderBars() {
  const b = state.board;
  $("opp-bar").innerHTML = barHtml("opp", b, OPP);
  $("you-bar").innerHTML = barHtml("you", b, PLAYER);
  // 資訊列整段重繪會換掉頭像元素：把展開中的那顆標記回去，浮層本身不受影響。
  const btn = currentPopButton();
  if (popFor && !btn) hideSkillPop();
  else if (btn) { btn.classList.add("open"); placeSkillPop(btn); }
}

/* 把某欄位的變化套到畫面，並在數值變動時給視覺反饋 */
function pulse(el, cls) { if (!el) return; el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls); }

/* skipAtks：引擎在進下一回合時已把 current_atk 歸零，但場上的對頁要留到玩家下次選牌才換，
 * 套用那個 0 會讓顯示的合計攻擊力瞬間掉成 0。不只 round_start 一則——round_start 之後
 * 引擎還會跑「回合開始時」的角色能力（例如ティオ的「這次換我們了！！」），那些事件帶的
 * 同樣是歸零後的值。所以用 state.atkFrozen 把整段（round_start → reveal）都擋掉，
 * 而不是只擋 round_start 那一則。開牌之後的事件則要即時反映效果造成的增減。 */
function updateBoard(ev, { skipAtks = false } = {}) {
  if (state.atkFrozen) skipAtks = true;
  const b = state.board;
  const prev = { hearts: b.hearts.slice(), shields: b.shields.slice(), hps: b.hps.slice() };
  const keys = skipAtks ? ["hps", "hearts", "shields", "sets"]
                        : ["hps", "hearts", "shields", "atks", "sets"];
  for (const k of keys) if (ev[k]) b[k] = ev[k].slice();
  renderBars();
  if (!skipAtks) { renderAtkTotal("opp"); renderAtkTotal("you"); }
  for (const [side, idx] of [["you", PLAYER], ["opp", OPP]]) {
    if (prev.hearts[idx] !== b.hearts[idx]) pulse($(`heart-${side}`), "bump");
    if (prev.shields[idx] !== b.shields[idx] && b.shields[idx]) pulse($(`shield-${side}`), "bump");
    if (prev.hps[idx] < b.hps[idx]) pulse($(`hpnum-${side}`), "bump");
  }
}

// ---------- 浮動數字 / 命中 ----------

function floatOn(side, text, cls) {
  const anchor = side === "you" ? $("you-bar") : $("opp-bar");
  const f = document.createElement("div");
  f.className = `float ${cls}`;
  f.textContent = text;
  anchor.appendChild(f);
  setTimeout(() => f.remove(), 1100);
}
function hit(side) {
  const slot = side === "you" ? $("you-bar") : $("opp-bar");
  pulse(slot, "shake");
}

// ---------- 套用快照（落定狀態） ----------

function applySnapshot(snap, { resetBoard = false } = {}) {
  state.snapshot = snap;
  const prev = resetBoard ? null : state.board;
  state.board = {
    hps: [snap.you.hp, snap.opponent.hp],
    hearts: [snap.you.heart, snap.opponent.heart],
    shields: [snap.you.shield, snap.opponent.shield],
    atks: [snap.you.current_atk, snap.opponent.current_atk],
    sets: [snap.you.has_set, snap.opponent.has_set],
    // 對頁與其合計攻擊力都保留到下次選牌，故沿用上一輪的顯示狀態
    shown: prev ? prev.shown.slice() : [false, false],
    consecutives: prev ? prev.consecutives.slice() : [false, false],
    first: snap.first,
    round: snap.round,
  };
  renderBars();
  // 原作是左上角一塊寫著「R1」的小牌子；這裡照它做成兩行，窄欄位也不會折行折得難看
  $("roundinfo").innerHTML = `第 ${snap.round} 回合<br><small>／共 ${snap.max_rounds}</small>`;
  if (resetBoard) {
    state.atkFrozen = true;        // 新的一局：還沒開過牌，事件帶的 atks 一樣不採用
    renderPageSlot("opp-page", null);
    renderPageSlot("you-page", null);
  } else {
    // 引擎在進下一回合時已把 current_page 與 current_atk 清掉；場上的對頁與攻擊力
    // 要留著，等玩家下次選牌才換新。故快照為空時沿用上一輪的值而非歸零。
    for (const [side, idx, cur] of [["opp", OPP, snap.opponent.current_page],
                                    ["you", PLAYER, snap.you.current_page]]) {
      if (cur) renderPageSlot(side + "-page", cur);
      else if (prev) { state.board.atks[idx] = prev.atks[idx]; renderAtkTotal(side); }
    }
  }
  renderHand(snap);
  if (snap.over) showResult(snap);
}

/* 候選槽位：已在場上的候選留在原槽，新抽到的頁面補進剛空出來的那個槽。
 * 伺服器回傳的是「剩餘牌組的前 3 頁」，直接照順序畫會讓卡片每回合往前遞補、位置亂跳。 */
function slotted(cands) {
  const byIndex = new Map(cands.map((c) => [c.index, c]));
  const slots = state.slots.map((idx) => (byIndex.has(idx) ? idx : null));
  const placed = new Set(slots.filter((x) => x !== null));
  const incoming = cands.filter((c) => !placed.has(c.index)).map((c) => c.index);
  for (let i = 0; i < slots.length && incoming.length; i++) {
    if (slots[i] === null) slots[i] = incoming.shift();
  }
  while (incoming.length) slots.push(incoming.shift());  // 候選數超過槽數時擴充
  state.slots = slots;
  state.slotted = slots.map((idx) => (idx === null ? null : byIndex.get(idx) || null));
  return state.slotted;
}

function renderHand(snap) {
  const hand = $("hand");
  hand.classList.remove("busy");
  hand.innerHTML = "";
  const label = document.createElement("div");
  label.className = "handlabel";
  label.textContent = snap.awaiting_you ? "選擇本回合的頁面" : "本局結束";
  hand.appendChild(label);
  if (!snap.candidates || !snap.candidates.length) return;  // 僅在終局發生（結果視窗會蓋上）
  const row = document.createElement("div");
  row.className = "handrow";
  slotted(snap.candidates).forEach((cand, i) => {
    if (!cand) return;                 // 該槽暫時沒卡（固定 12 對頁下不會發生）
    const c = document.createElement("div");
    c.className = "cand";
    c.dataset.slot = i;
    c.tabIndex = 0;
    const p = cand.page;
    // 合計攻擊力擺在該組的右上角（原作教學2 的候選列就是這樣標），不再是卡片下方的一行字
    const atk = document.createElement("span");
    atk.className = "cand-atk";
    atk.textContent = p ? p.atk : 0;
    c.appendChild(atk);
    c.appendChild(pageInner(p, { mini: true }));
    const info = document.createElement("div");
    info.className = "cand-info";
    info.innerHTML = (p && p.consecutive ? `<span class="combo">連号+2</span>` : "")
      + ` <span class="kbd">${i + 1}</span>`;
    c.appendChild(info);
    const go = () => pick(cand.index, p, c);
    c.onclick = go;
    c.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } };
    row.appendChild(c);
  });
  hand.appendChild(row);
}

/* 演出期間不清空選牌區：候選卡留在原地變暗停用、你選的那組高亮，只換標題文字 */
function setHandBusy(text, pickedEl) {
  const hand = $("hand");
  hand.classList.add("busy");
  const label = hand.querySelector(".handlabel");
  if (label) label.textContent = text;
  if (pickedEl) pickedEl.classList.add("picked");
}

// ---------- 事件演出 ----------

const who = (i) => (i === PLAYER ? "你" : "AI");
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* 事件只帶日文能力名；中譯從快照裡該方掛的能力找回來。 */
function skillLabel(actor, nameJa) {
  const view = actor === PLAYER ? state.snapshot?.you : state.snapshot?.opponent;
  const hit = (view?.skills || []).find((sk) => sk.name_ja === nameJa);
  return hit ? tx(hit.name, hit.name_ja) : nameJa;
}
const sideOf = (i) => (i === PLAYER ? "you" : "opp");

function logLine(text, cls, head) {
  const log = $("log");
  const line = document.createElement("div");
  if (head) line.classList.add("rhead");
  if (cls) line.classList.add(cls);
  line.textContent = text;
  log.appendChild(line);
  log.scrollTop = log.scrollHeight;
}

function toast(text, cls) {
  const t = $("toast");
  t.className = "toast show " + (cls || "");
  t.textContent = text;
}
function hideToast() { $("toast").className = "toast"; }

/* block 動作的 what → 給玩家看的說法。引擎那邊是 effects._BLOCKS。 */
const BLOCK_TEXT = {
  heal: "無法回復 ♡",
  heartDown: "的心之力不會被對手的效果扣減",
  atkDown: "的攻擊力不會被對手的效果扣減",
  atkChange: "的攻擊力不再變動",
};

async function step(ev) {
  const d = (ms) => sleep(state.skip ? 0 : ms);
  switch (ev.kind) {
    case "round_start":
      state.board.round = ev.round;
      state.board.first = ev.first;
      $("roundinfo").innerHTML = `第 ${ev.round} 回合<br><small>／共 ${state.snapshot?.max_rounds ?? 10}</small>`;
      state.atkFrozen = true;               // 到 reveal 為止，事件帶的 atks 都是歸零後的值
      updateBoard(ev);                      // 不清場：上一回合的對頁留到玩家選牌時才換掉
      logLine(`── 第 ${ev.round} 回合（${who(ev.first)}先攻）`, null, true);
      await d(420);
      break;
    case "reveal": {
      state.atkFrozen = false;
      updateBoard(ev);
      const [first, second] = ev.order;
      renderPageSlot(sideOf(first) + "-page",
        pageFromNumbers(ev.pages[first], ev.atks[first], ev.consecutives?.[first]), { flip: true });
      await d(260);
      renderPageSlot(sideOf(second) + "-page",
        pageFromNumbers(ev.pages[second], ev.atks[second], ev.consecutives?.[second]), { flip: true });
      logLine("雙方開牌");
      await d(460);
      break;
    }
    case "effect_applied":
      updateBoard(ev);
      flashCard(ev.actor, ev.source);
      toast(`${ev.source}　効果発動`, "fx");
      logLine(`${ev.source}：效果發動`);
      await d(520);
      hideToast();
      break;
    case "effect_skipped":
      await d(0);
      break;
    case "skill_applied": {
      updateBoard(ev);
      const label = skillLabel(ev.actor, ev.skill);
      toast(`${label}　能力発動`, "fx");
      logLine(`${who(ev.actor)}的角色能力「${label}」發動`, "skill");
      await d(ev.timing === "battleStart" ? 320 : 460);
      hideToast();
      break;
    }
    case "page_atk_mod":
    case "body_level":
      updateBoard(ev);
      await d(0);
      break;
    case "set_registered":
      updateBoard(ev);
      toast(`${ev.source}　SET`, "set");
      logLine(`${ev.source}：登錄 SET`, "set");
      await d(360);
      hideToast();
      break;
    case "luck":
      toast(ev.lucky ? "幸運！" : "不幸…", ev.lucky ? "lucky" : "unlucky");
      logLine(`幸運判定：${ev.lucky ? "幸運" : "不幸"}${ev.forced ? "（常幸運）" : ""}`);
      await d(460);
      hideToast();
      break;
    case "attack": {
      const def = 1 - ev.attacker;
      updateBoard(ev);
      // 会心／回避要講出來，否則玩家只看到傷害莫名變大或變成 0（數值是自訂的，見 data/house-rules.json）
      if (ev.evaded) {
        floatOn(sideOf(def), "回避！", "evade");
        logLine(`${who(def)} 回避了 ${who(ev.attacker)} 的攻擊 ${ev.atk}`, "evade");
        await d(520);
        break;
      }
      if (ev.crit) {
        toast("会心！", "crit");
        logLine(`${who(ev.attacker)} 会心！攻擊力放大為 ${ev.atk}`, "crit");
        await d(420);
        hideToast();
      }
      if (ev.damage > 0) { floatOn(sideOf(def), `-${ev.damage}`, ev.crit ? "dmg crit" : "dmg"); hit(sideOf(def)); }
      logLine(`${who(ev.attacker)} 攻擊 ${ev.atk}${ev.shield ? `（盾擋 ${ev.shield}）` : ""} → 傷害 ${ev.damage}`, "dmg");
      await d(560);
      break;
    }
    case "direct_damage":
      updateBoard(ev);
      floatOn(sideOf(ev.target), `-${ev.value}`, "dmg direct");
      hit(sideOf(ev.target));
      logLine(`${who(ev.target)} 受到直接傷害 ${ev.value}`, "dmg");
      await d(500);
      break;
    case "direct_immune":
      logLine(`${who(ev.target)} 免疫直接傷害 ${ev.value}`);
      await d(260);
      break;
    case "heal":
      updateBoard(ev);
      floatOn(sideOf(ev.target), `+${ev.value}`, "heal");
      logLine(`${who(ev.target)} 回復 ${ev.value}`, "heal");
      await d(420);
      break;
    case "set_fired":
      updateBoard(ev);
      flashCard(ev.actor, ev.source);
      toast(`${ev.source}　SET 発動！`, "set");
      logLine(`${ev.source}：SET 發動！`, "set");
      await d(620);
      hideToast();
      break;
    /* 「這回合不准做某事」的封鎖與它擋下來的事（見 design 決策 18）。
       擋下來的事一定要說出來——不然畫面上只會看到「回血卡打了但血沒加」。 */
    case "blocked":
      logLine(`${who(ev.target)} 本回合${BLOCK_TEXT[ev.what] || ev.what}`, "block");
      await d(300);
      break;
    case "heal_blocked":
      floatOn(sideOf(ev.target), "✕", "block");
      logLine(`${who(ev.target)} 無法回復（${ev.value} 被封鎖）`, "block");
      await d(380);
      break;
    case "heart_down_blocked":
      logLine(`${who(ev.target)} 的心之力沒被扣下來（封鎖中）`, "block");
      await d(300);
      break;
    case "atk_down_blocked":
      logLine(`${who(ev.target)} 的攻擊力沒被扣下來（封鎖中）`, "block");
      await d(300);
      break;
    case "atk_change_blocked":
      logLine(`${who(ev.target)} 的攻擊力不受影響（本回合凍結）`, "block");
      await d(300);
      break;
    case "heart_cap":
      updateBoard(ev);
      logLine(`${who(ev.target)} 本回合心之力上限 ${ev.cap}`, "block");
      await d(360);
      break;
    case "hp_scaled":
      updateBoard(ev);
      floatOn(sideOf(ev.target), "÷2", "dmg direct");
      hit(sideOf(ev.target));
      logLine(`${who(ev.target)} 的 ♡ 減半 → ${ev.hp}`, "dmg");
      await d(520);
      break;
    case "set_destroyed":
      updateBoard(ev);
      logLine(`${who(ev.target)} 的 SET${ev.source ? `（${ev.source}）` : ""}被破壞`, "set");
      await d(480);
      break;
    case "keep_turn_order":
      logLine("下一回合先攻後攻不互換", "set");
      await d(360);
      break;
    /* turn_order_kept 是下一回合開始時的確認，刻意不另外寫一行：緊接著的 round_start
       已經印了「第 N 回合（X先攻）」，再講一次只是重複。留著 case 是為了表明它被看過了，
       不是漏掉掉進 default。 */
    case "turn_order_kept":
      break;
    /* 会心／回避被壓成 0（01-178R、01-128R）。這兩個先前沒人接，打出去畫面上毫無反應。 */
    case "crit_zeroed":
      logLine(`${who(ev.target)} 本回合的会心率被壓成 0`, "block");
      await d(320);
      break;
    case "evasion_zeroed":
      logLine(`${who(ev.target)} 本回合的回避率被壓成 0`, "block");
      await d(320);
      break;
    /* 「ラウンドNの攻+X」排到了已經過去的回合（見 design 決策 17）。
       靜默吃掉會讓人以為生效了，所以這裡照樣留一行。 */
    case "schedule_missed":
      logLine(`${who(ev.actor)}：第 ${ev.round_wanted} 回合已經過去，這個加成沒能發動`);
      await d(300);
      break;
    case "game_over":
      updateBoard(ev);
      await d(300);
      break;
    default:
      break;
  }
}

function flashCard(actor, number) {
  const slot = $(sideOf(actor) + "-page");
  const el = slot.querySelector(`.card[data-number="${number}"]`);
  if (el) pulse(el, "flash");
}

async function playEvents(events) {
  state.playing = true;
  state.skip = false;
  $("skip-btn").classList.remove("invisible");
  for (const ev of events) await step(ev);
  hideToast();
  $("skip-btn").classList.add("invisible");
  state.playing = false;
}

// ---------- 動作 ----------

async function pick(pageIndex, page, pickedEl) {
  if (state.playing) return;
  // 選牌才是換卡的時機：清掉上一回合留在場上的對手頁，自己的頁換成剛選的這組
  renderPageSlot("opp-page", null);
  renderPageSlot("you-page", page
    ? pageFromNumbers([page.left.number, page.right.number], page.atk, page.consecutive)
    : null);
  setHandBusy("對手出牌中…", pickedEl);
  try {
    const data = await api(`/api/pick/${state.matchId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page: pageIndex }),
    });
    await playEvents(data.events);
    applySnapshot(data.snapshot);
  } catch (e) {
    logLine(errText(e), "dmg");
    if (state.snapshot) renderHand(state.snapshot);
  }
}

// ---------- 卡片詳情（右鍵） ----------

function showCardDetail(c, note) {
  if (!c) return;
  const box = $("detail-img");
  box.classList.toggle("noimg", !c.image);
  box.textContent = c.attribute || c.name || c.number;   // 卡圖載入前／沒有卡圖時的替身
  box.dataset.number = c.number;
  // 連續開兩張卡的詳情時，先前那張的卡圖可能較慢才載完；認卡號，不讓它蓋到後開的這張
  if (c.image) artWithOverlay(c, (wrap) => {
    if (box.dataset.number !== c.number) return;
    box.textContent = "";
    box.appendChild(wrap);
  });
  $("detail-name").textContent = tx(c.name, c.name_ja, c.number);
  const bits = [`${c.number}`, `攻 ${c.atk}`, (c.rarity || "").toUpperCase()];
  if (c.attribute_ja) bits.push(tx(c.attribute, c.attribute_ja));
  if (c.color) bits.push(c.color === "red" ? "紅" : "藍");
  $("detail-meta").textContent = bits.join("　·　");
  $("detail-note").textContent = note || "";
  $("detail-note").classList.toggle("hidden", !note);
  $("detail-eff").textContent = effectLines(c).join("\n") || "（無效果）";  // .detail-eff 為 pre-wrap
  $("detail-ja").textContent = (c.effect_ja && c.effect_ja !== c.effect) ? "原文：" + c.effect_ja : "";
  $("card-detail").classList.remove("hidden");
}
function hideCardDetail() { $("card-detail").classList.add("hidden"); }

function showResult(snap) {
  const box = $("result").querySelector(".result-box");
  box.className = "result-box " + (snap.draw ? "draw" : snap.you_won ? "win" : "lose");
  $("result-title").textContent = snap.draw ? "平手" : snap.you_won ? "勝利！" : "敗北…";
  $("result-sub").textContent = `你 HP ${snap.you.hp}　/　AI HP ${snap.opponent.hp}（第 ${snap.round} 回合）`;
  $("result").classList.remove("hidden");
}

// ---------- 牌組編輯器 ----------
/* 自訂牌組存在 localStorage：這個復刻沒有帳號系統，存伺服器就得先有帳號。
   代價是換裝置就沒了，所以留了一條匯出／匯入的路（見 #deckio）。 */
const STORE = "golden.decks.v1";
let draft = null;        // 目前編輯中的牌組 {id, name, character, skills, pages}
let pickFor = null;      // 選卡面板正在填哪一格 {index, side}
let validateTimer = null;

function customDecks() {
  try { return JSON.parse(localStorage.getItem(STORE) || "{}"); } catch { return {}; }
}
function putDeck(spec) {
  const all = customDecks();
  all[spec.id] = spec;
  localStorage.setItem(STORE, JSON.stringify(all));
  invalidateDeckStatus(spec.id);
}
function dropDeck(id) {
  const all = customDecks();
  delete all[id];
  localStorage.setItem(STORE, JSON.stringify(all));
  invalidateDeckStatus(id);
}

/* 牌組的合法性與 HP：一份懶載入的快取，牌組一覽與開始畫面共用（design 決策 4）。
 * 鍵用牌組選單的值（預設牌組是 "gash"，自訂牌組是 "custom:<id>"），兩個畫面講同一種話。
 * 值是 Promise，所以同一副被問兩次只會發一個請求。 */
const deckStatus = {};

function deckStatusOf(value) {
  if (!deckStatus[value]) {
    deckStatus[value] = computeDeckStatus(value).then((st) => {
      if (st.unknown) delete deckStatus[value];   // 問不到不留快取，下次重試
      return st;
    });
  }
  return deckStatus[value];
}

function invalidateDeckStatus(id) {
  delete deckStatus["custom:" + id];
}

async function computeDeckStatus(value) {
  if (!value.startsWith("custom:")) {
    // 預設牌組：/api/meta 已經給了 hp，而且它們一定合法（伺服器載得起來才會列出來）
    const d = (META?.decks || []).find((x) => x.id === value);
    return d ? { ok: true, errors: [], hp: d.hp }
             : { ok: false, errors: [localIssue("deck_missing")], hp: null };
  }
  const spec = customDecks()[value.slice(7)];
  if (!spec) return { ok: false, errors: [localIssue("deck_missing")], hp: null };

  /* 有空格就先在本地回答。不是為了省一個請求——`/api/deck/validate` 的 pages 是
     list[list[str]]，null 會被 pydantic 擋成 422，那會變成「無法驗證」而不是
     「還有幾張沒放」，把真正的原因藏起來。編輯器的 runValidate() 也是這樣做的。 */
  const empty = spec.pages.flat().filter((x) => !x).length;
  if (empty) return { ok: false, errors: [localIssue("pages_unfilled", { n: empty })], hp: null };

  try {
    const r = await api("/api/deck/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: spec.name, character: spec.character,
                             skills: spec.skills || [], pages: spec.pages }),
    });
    return { ok: !!r.ok, errors: r.errors || [], hp: r.hp };
  } catch (e) {
    return { unknown: true, ok: null,
             errors: [e.issue || localIssue("unknown", { why: e.message })], hp: null };
  }
}
const charOf = (id) => (META?.characters || []).find((c) => c.id === id);
const lockSlot = (lock) => (lock ? META.page_lock_slots[lock] : undefined);
const slotLock = (i) =>
  Object.keys(META.page_lock_slots).find((k) => META.page_lock_slots[k] === i) || null;

function blankDraft(character) {
  const ch = charOf(character) || META.characters[0];
  return ensureSkills({
    id: "d" + Date.now().toString(36),
    name: `我的${tx(ch.name, ch.name_ja)}`,
    character: ch.id,
    skills: [],
    pages: Array.from({ length: META.deck_pages }, () => [null, null]),
  });
}

/* `from` 是進入點（"start" 或 "decks"），closeBuilder() 據此決定回哪裡。
   刻意用一個明示參數而不是通用的畫面堆疊：目前只有一個分岔點、兩個可能的來源，
   堆疊是替不存在的需求鋪路（design 決策 2）。 */
let builderFrom = "start";

function openBuilder(spec, from) {
  draft = ensureSkills(JSON.parse(JSON.stringify(spec)));
  builderFrom = from || "start";
  $("start").classList.add("hidden");
  $("decks").classList.add("hidden");
  $("builder").classList.remove("hidden");
  renderBuilder();
  runValidate();
}

function closeBuilder() {
  $("builder").classList.add("hidden");
  if (builderFrom === "decks") {
    $("decks").classList.remove("hidden");
    fillDeckSelects();
    renderDeckList();
  } else {
    $("start").classList.remove("hidden");
    fillDeckSelects();
  }
}

function renderBuilder() {
  $("bd-name").value = draft.name;
  const csel = $("bd-char");
  csel.innerHTML = "";
  for (const ch of META.characters) {
    const o = document.createElement("option");
    o.value = ch.id;
    o.textContent = `${ch.name}（HP ${ch.base_hp}・搭檔 ${ch.partner || "—"}）`;
    csel.appendChild(o);
  }
  csel.value = draft.character;
  renderSkillPickers();
  renderSlots();
}

/* 每側至多一個能力，且只能是這個角色的、已實作的。未實作的照樣列出來但停用——
   讓人知道原作有這個能力、只是這裡還沒做，而不是憑空消失。
   每個選項把效果文直接寫出來：能力決定一整場的走向，不該靠記憶或 tooltip 來選。 */
function renderSkillPickers() {
  const ch = charOf(draft.character);
  const box = $("bd-skills");
  box.innerHTML = "";
  for (const [side, title] of [["mamodo", tx(ch.name, ch.name_ja)],
                               ["partner", tx(ch.partner, ch.partner_ja)]]) {
    const col = document.createElement("div");
    col.className = "bd-skillcol";
    const h = document.createElement("div");
    h.className = "bd-skillhead";
    h.textContent = `${side === "mamodo" ? "魔物能力" : "搭檔能力"}　${title || "—"}`;
    col.appendChild(h);

    const chosen = draft.skills.find((n) => ch.skills.some((s) => s.name_ja === n && s.side === side));
    for (const sk of ch.skills.filter((s) => s.side === side)) {
      col.appendChild(skillOption(side, sk, sk.name_ja === chosen));
    }
    box.appendChild(col);
  }
}

/* 一個能力選項。沒有「不掛」——原作每側一定掛一個。 */
function skillOption(side, sk, checked) {
  const lab = document.createElement("label");
  lab.className = "bd-skill" + (checked ? " on" : "") + (sk && !sk.implemented ? " off" : "");
  const r = document.createElement("input");
  r.type = "radio";
  r.name = "bd-skill-" + side;
  r.checked = checked;
  r.disabled = !!(sk && !sk.implemented);
  r.onchange = () => pickSkill(side, sk.name_ja);
  lab.appendChild(r);

  const body = document.createElement("span");
  body.className = "bd-skill-body";
  const nm = document.createElement("span");
  nm.className = "bd-skill-name";
  nm.textContent = sk.name;
  body.appendChild(nm);
  const tx = document.createElement("span");
  tx.className = "bd-skill-text";
  tx.textContent = sk.implemented ? sk.text
    : "尚未實作：" + (sk.unimplemented || "這個能力目前掛不上去");
  body.appendChild(tx);
  lab.appendChild(body);
  return lab;
}

/* 選一個能力：換掉同一側原本掛的那個。每側恰好一個，沒有「都不掛」。 */
function pickSkill(side, nameJa) {
  const ch = charOf(draft.character);
  draft.skills = draft.skills.filter(
    (n) => !ch.skills.some((s) => s.name_ja === n && s.side === side));
  draft.skills.push(nameJa);
  renderSkillPickers();
  runValidate();
}

/* 魔物側與搭檔側各掛一個，原作沒有「不掛」這個選項。所以缺的那一側自動補上
   第一個已實作的能力，別人的能力則丟掉（換角色時會留下）。 */
function ensureSkills(spec) {
  const ch = charOf(spec.character);
  if (!ch) return spec;
  const kept = (spec.skills || []).filter((n) => ch.skills.some((s) => s.name_ja === n));
  for (const side of ["mamodo", "partner"]) {
    if (kept.some((n) => ch.skills.some((s) => s.name_ja === n && s.side === side))) continue;
    const first = ch.skills.find((s) => s.side === side && s.implemented);
    if (first) kept.push(first.name_ja);
  }
  spec.skills = kept;
  return spec;
}

function renderSlots() {
  const box = $("bd-slots");
  box.innerHTML = "";
  draft.pages.forEach((pair, i) => {
    const slot = document.createElement("div");
    slot.className = "bd-slot";
    const lock = slotLock(i);
    const head = document.createElement("div");
    head.className = "bd-slot-head";
    head.innerHTML = `<span>第 ${i + 1} 對頁</span>`
      + `<span class="bd-round">第 ${META.draw_rounds[i]} 回合抽到</span>`
      + (lock ? `<span class="bd-lock">${lock}</span>` : "");
    slot.appendChild(head);
    const row = document.createElement("div");
    row.className = "bd-pair";
    for (const [k, side] of [[0, "L"], [1, "R"]]) {
      const c = pair[k] ? CARDS[pair[k]] : null;
      const cell = document.createElement("div");
      cell.className = "bd-cell" + (c ? "" : " empty");
      if (c) {
        cell.appendChild(cardEl(c, { mini: true }));
        const x = document.createElement("button");
        x.className = "bd-clear";
        x.textContent = "✕";
        x.title = "清空這張";
        x.onclick = (e) => { e.stopPropagation(); draft.pages[i][k] = null; renderSlots(); runValidate(); };
        cell.appendChild(x);
      } else {
        cell.textContent = side === "L" ? "左頁（L）" : "右頁（R）";
      }
      cell.onclick = () => openPicker(i, k);
      row.appendChild(cell);
    }
    slot.appendChild(row);
    const foot = document.createElement("div");
    foot.className = "bd-foot";
    const [l, r] = pair.map((n) => (n ? CARDS[n] : null));
    if (l && r) {
      const consecutive = isConsecutive(l.number, r.number);
      foot.textContent = `攻 ${l.atk + r.atk + (consecutive ? 2 : 0)}`
        + (consecutive ? "（連号 +2）" : "");
      if (l.color !== r.color) foot.textContent += "　⚠ 左右不同色";
      /* 心之力每回合 +1，所以第 r 回合手上大約就是 r 點。門檻比抽到的回合高，
         這一頁抽到時還付不起——組牌時最容易犯、而且規則不會擋的錯。只提醒，不阻止：
         牌組裡的心之力加成可能補得上，那是玩家自己的盤算。 */
      const gate = Math.max(l.heart_gate || 0, r.heart_gate || 0);
      if (gate > META.draw_rounds[i] + heartBoostBefore(i)) {
        const warn = document.createElement("div");
        warn.className = "bd-warn";
        warn.textContent = `⚠ 要心之力 ${gate}，第 ${META.draw_rounds[i]} 回合才抽到`
          + (heartBoostBefore(i) ? `（前面的頁只補得了 +${heartBoostBefore(i)}）` : "");
        foot.appendChild(warn);
      }
    } else {
      foot.textContent = "—";
    }
    slot.appendChild(foot);
    box.appendChild(slot);
  });
}

/* 排在第 index 對頁之前、那些頁固定加給自己的心之力總和。
   心之力每回合 +1 常常差一截，牌組裡的加成補不補得上是組牌的一部分——
   補得上就不該跳警告（預設牌組的 legend 就是這樣過關的）。 */
function heartBoostBefore(index) {
  let sum = 0;
  draft.pages.forEach((pair, j) => {
    if (META.draw_rounds[j] >= META.draw_rounds[index]) return;
    for (const n of pair) if (n && CARDS[n]) sum += CARDS[n].heart_gain || 0;
  });
  return sum;
}

function isConsecutive(a, b) {
  const m = (x) => x.match(/^(\d+)-(\d+)([LR])$/);
  const [ma, mb] = [m(a), m(b)];
  if (!ma || !mb) return false;
  return ma[1] === mb[1] && ma[3] === "L" && mb[3] === "R"
    && parseInt(mb[2], 10) === parseInt(ma[2], 10) + 1;
}

/* 這張卡放得進這一格嗎？回傳 null＝放得進，否則回傳擋下來的理由。
   理由要講得出口：編輯器擋人的時候要說為什麼，不是把卡藏起來。 */
function whyNot(card, index, k) {
  const ch = charOf(draft.character);
  if (card.side !== (k === 0 ? "L" : "R")) return "左右位置不符";
  if (!card.implemented) return "效果尚未實作，不能進牌組";
  if (card.exclusive && card.character_ja !== ch.name_ja) {
    return `${card.character} 的專用卡`;
  }
  const other = draft.pages[index][1 - k];
  if (other && CARDS[other] && CARDS[other].color !== card.color) return "與同頁另一張不同色";
  if (card.page_lock) {
    const want = lockSlot(card.page_lock);
    if (want !== index) return `指定頁面 ${card.page_lock}，須放第 ${want + 1} 對頁`;
  }
  if (other && CARDS[other]?.page_lock && CARDS[other].page_lock !== card.page_lock
      && card.page_lock) {
    return `與同頁另一張的指定頁面衝突（${CARDS[other].page_lock}）`;
  }
  return null;
}

function openPicker(index, k) {
  pickFor = { index, k };
  const lock = slotLock(index);
  $("picker-title").textContent =
    `第 ${index + 1} 對頁 · ${k === 0 ? "左頁（L）" : "右頁（R）"}`
    + `　第 ${META.draw_rounds[index]} 回合抽到` + (lock ? `　指定頁面 ${lock}` : "");
  $("picker-q").value = "";
  $("picker").classList.remove("hidden");
  renderPicker();
  $("picker-q").focus();
}

function renderPicker() {
  const { index, k } = pickFor;
  const q = $("picker-q").value.trim().toLowerCase();
  const onlyLegal = $("picker-legal").checked;
  const used = new Set(draft.pages.flat().filter(Boolean));
  const list = $("picker-list");
  list.innerHTML = "";
  let shown = 0;
  for (const c of Object.values(CARDS)) {
    if (c.side !== (k === 0 ? "L" : "R")) continue;
    if (q && ![c.number, tx(c.name, c.name_ja), c.name_ja, tx(c.effect, c.effect_ja), c.effect_ja]
        .some((t) => (t || "").toLowerCase().includes(q))) continue;
    const no = whyNot(c, index, k);
    if (onlyLegal && no) continue;
    const item = document.createElement("div");
    item.className = "pick-item" + (no ? " bad" : "");
    item.appendChild(cardEl(c, { mini: true }));
    const tag = document.createElement("div");
    tag.className = "pick-tag";
    const late = (c.heart_gate || 0) > META.draw_rounds[index] + heartBoostBefore(index);
    tag.textContent = no ? no
      : late ? `⚠ 要心之力 ${c.heart_gate}`
      : (used.has(c.number) ? "已在這副牌組裡" : "");
    if (!no && late) tag.classList.add("warn");
    item.appendChild(tag);
    if (!no) {
      item.onclick = () => {
        draft.pages[index][k] = c.number;
        $("picker").classList.add("hidden");
        renderSlots();
        runValidate();
      };
    }
    list.appendChild(item);
    shown++;
  }
  $("picker-why").textContent = shown ? "" : "沒有符合的卡——把「只看放得進去的」取消就能看到全部與被擋下的理由。";
}

function draftSpec() {
  return {
    name: $("bd-name").value.trim() || "自訂牌組",
    character: draft.character,
    skills: draft.skills,
    pages: draft.pages.map((p) => [p[0], p[1]]),
  };
}

/* 驗證一律問伺服器：規則權威是引擎，前端自己再寫一份只會兩邊不一致。
   組到一半（還有空格）就先在本地說「還有 N 張沒放」，不必打擾伺服器。 */
function runValidate() {
  clearTimeout(validateTimer);
  const empty = draft.pages.flat().filter((x) => !x).length;
  const msg = $("bd-msg");
  if (empty) {
    msg.className = "bd-msg todo";
    msg.textContent = `還有 ${empty} 張沒放。`;
    $("bd-hp").textContent = "";
    $("bd-save").disabled = true;
    return;
  }
  msg.className = "bd-msg";
  msg.textContent = "檢查中…";
  validateTimer = setTimeout(async () => {
    try {
      const r = await api("/api/deck/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(draftSpec()),
      });
      if (r.ok) {
        msg.className = "bd-msg ok";
        msg.textContent = "這副牌組合法，可以存檔開打。";
        $("bd-hp").textContent = `HP ${r.hp}`;
        $("bd-save").disabled = false;
      } else {
        msg.className = "bd-msg bad";
        msg.textContent = reasonsText(r.errors);
        $("bd-hp").textContent = "";
        $("bd-save").disabled = true;
      }
    } catch (e) {
      msg.className = "bd-msg bad";
      msg.textContent = errText(e);
    }
  }, 180);
}

function openDeckIo() {
  $("io-text").value = JSON.stringify(Object.values(customDecks()), null, 2);
  $("io-msg").textContent = "";
  $("deckio").classList.remove("hidden");
}

/* 匯入：外來資料，逐副處理、逐副回報。
 *
 * 分三件事（見 design 決策 5、6）：
 *  1. 結構檢查在本機（DeckImport.checkDeckShape），不符者整副拒絕並說出理由。
 *     舊版只檢查 character 存在與 pages 是陣列，其餘一律 `continue` 無聲跳過。
 *  2. 規則上合不合法「不」在這裡擋——本機儲存本來就允許存下沒填完的牌組，
 *     匯入沒道理比它嚴格（換裝置時半成品也該跟著搬）。它只會被標示出來。
 *  3. 識別碼相撞絕不覆蓋：內容相同視為備份還原、略過；不同則另給新 id。
 *
 * 刻意不做整批原子性：備份檔裡混一副壞的，不該讓其他副也救不回來。
 */
function importDecks() {
  let data;
  try {
    data = JSON.parse($("io-text").value);
  } catch (e) {
    showImportReport({ fatal: "這段文字不是合法的 JSON：" + e.message });
    return;
  }
  if (data === null || typeof data !== "object") {
    showImportReport({ fatal: "這段文字不是牌組，也不是牌組的陣列。" });
    return;
  }
  const list = Array.isArray(data) ? data : [data];
  if (!list.length) {
    showImportReport({ fatal: "這段文字裡沒有任何牌組。" });
    return;
  }

  const existing = customDecks();
  const report = { added: [], existed: [], renumbered: [], rejected: [] };
  let n = 0;
  for (let i = 0; i < list.length; i++) {
    const spec = list[i];
    const where = `第 ${i + 1} 副`;
    const shape = DeckImport.checkDeckShape(spec, META);
    if (!shape.ok) {
      report.rejected.push(`${where}：${shape.reason}`);
      continue;
    }
    const incoming = {
      id: typeof spec.id === "string" && spec.id ? spec.id : "",
      name: spec.name || "匯入的牌組",
      character: spec.character,
      skills: spec.skills || [],
      pages: spec.pages,
    };
    const clash = incoming.id && existing[incoming.id];
    if (clash && DeckImport.sameDeckContent(clash, incoming)) {
      /* 備份還原：已經有了，什麼都不必做。名字不同也算同一副（內容才是身分），
         但要講出檔案裡的名字，否則報告會出現兩個一模一樣的名稱、看不出發生什麼事。 */
      report.existed.push(clash.name === incoming.name ? clash.name
        : `${clash.name}（檔案裡叫「${incoming.name}」）`);
      continue;
    }
    let id = incoming.id;
    if (!id || existing[id]) {
      id = newDeckId(n++);
      if (clash) report.renumbered.push(`${incoming.name}（原識別碼與「${clash.name}」相撞）`);
    }
    const saved = { id, name: incoming.name, character: incoming.character,
                    skills: incoming.skills, pages: incoming.pages };
    putDeck(saved);
    existing[id] = saved;                    // 同一批裡後面的牌組也要看得到它，否則會再撞一次
    report.added.push(saved);
  }
  showImportReport(report);
  fillDeckSelects();
  if (!$("decks").classList.contains("hidden")) renderDeckList();
}

/* 匯入結果的分類回報：成功／已存在／已改碼／被拒絕，各自說清楚是哪一副。
   舊版只有一句「匯入了 N 副」，被跳過的那些完全不留痕跡。 */
function showImportReport(report) {
  const box = $("io-msg");
  box.innerHTML = "";
  const line = (cls, text) => {
    const p = document.createElement("p");
    p.className = "io-line " + cls;
    p.textContent = text;
    box.appendChild(p);
  };
  if (report.fatal) { line("bad", report.fatal); return; }

  const { added, existed, renumbered, rejected } = report;
  if (added.length) line("ok", `匯入了 ${added.length} 副：` + added.map((d) => d.name).join("、"));
  if (existed.length) line("", `${existed.length} 副已經有了，內容相同所以略過：` + existed.join("、"));
  for (const r of renumbered) line("", "改了識別碼以免蓋掉既有牌組：" + r);
  for (const r of rejected) line("bad", "沒收下 " + r);
  if (!added.length && !existed.length && !rejected.length) line("bad", "沒有讀到任何牌組。");

  /* 規則上不合法的要點名——它們存進來了，但開不了局。
     合法性要問伺服器，所以這段是非同步補上的。 */
  if (added.length) {
    Promise.all(added.map((d) => deckStatusOf("custom:" + d.id))).then((sts) => {
      const bad = added.filter((d, i) => sts[i] && sts[i].ok === false);
      if (bad.length) {
        line("bad", `其中 ${bad.length} 副規則上還不合法，整理好才能開打：`
          + bad.map((d) => d.name).join("、"));
      }
    }).catch(() => { /* 驗證問不到不影響「已匯入」這件事 */ });
  }
}

/* 新的牌組識別碼。同一批匯入會連續要好幾個，所以加一個序號避免同毫秒相撞。 */
function newDeckId(seq) {
  let id = "d" + Date.now().toString(36) + (seq ? seq.toString(36) : "");
  const all = customDecks();
  while (all[id]) id += "x";
  return id;
}

// ---------- 牌組管理 ----------
/* 跨牌組的動作集中在這裡。做成第四個 .screen 而不是彈窗：編輯器本身也是 .screen，
   彈窗和整頁畫面疊不起來，所以彈窗方案每按一次「編輯」就得關掉彈窗、編輯完又回到
   開始畫面——整理牌組是連續動作，每做一件就丟一次狀態。見 design 決策 1。 */

let pendingDelete = null;   // 正在等第二次確認的牌組 id（行內兩段式刪除，不用 confirm()）
let renamingId = null;      // 正在就地改名的牌組 id

function openDeckList() {
  pendingDelete = renamingId = null;
  $("start").classList.add("hidden");
  $("builder").classList.add("hidden");
  $("decks").classList.remove("hidden");
  $("dk-msg").textContent = "";
  renderDeckList();
}

function closeDeckList() {
  pendingDelete = renamingId = null;
  $("decks").classList.add("hidden");
  $("start").classList.remove("hidden");
  fillDeckSelects();
}

/* 預設牌組與自訂牌組攤成同一種形狀。value 用牌組選單的值，和 deckStatus 的鍵一致。 */
function allDeckEntries() {
  const presets = (META?.decks || []).map((d) => ({
    value: d.id, id: d.id, preset: true, name: d.name,
    ch: d.character, pages: d.pages, skills: d.skills || [],
  }));
  const mine = customDecks();
  const custom = Object.keys(mine).map((id) => {
    const spec = mine[id];
    const ch = charOf(spec.character);
    /* 自訂牌組存的是能力的日文名，查回角色身上才拿得到譯名與效果文；
       預設牌組的 /api/meta 已經給了完整的 skill_view。 */
    const skills = (spec.skills || [])
      .map((n) => (ch?.skills || []).find((s) => s.name_ja === n))
      .filter(Boolean);
    return {
      value: "custom:" + id, id, preset: false, name: spec.name,
      ch, pages: (spec.pages || []).length, skills,
    };
  });
  return presets.concat(custom);
}

function renderDeckList() {
  const box = $("deck-list");
  box.innerHTML = "";
  const chosen = $("your-deck").value;
  for (const e of allDeckEntries()) box.appendChild(deckRow(e, e.value === chosen));
}

function deckRow(e, chosen) {
  const row = document.createElement("div");
  row.className = "deck-row" + (chosen ? " chosen" : "") + (e.preset ? " preset" : "");

  // 頭像：用既有的 avatarStyle() 自己組，不碰 avatarsHtml()——那支綁著對戰盤面索引。
  const av = document.createElement("span");
  av.className = "avatars";
  for (const [a, nm] of [[e.ch?.avatar, tx(e.ch?.name, e.ch?.name_ja)],
                         [e.ch?.partner_avatar, tx(e.ch?.partner, e.ch?.partner_ja)]]) {
    if (!nm) continue;
    const art = HAS_ART && a ? avatarStyle(a) : "";
    const b = document.createElement("span");
    b.className = "avatar" + (art ? "" : " noart");
    b.setAttribute("style", art);
    b.title = nm;
    b.innerHTML = `<span class="initial">${esc(nm.slice(0, 1))}</span>`;
    av.appendChild(b);
  }
  row.appendChild(av);

  const main = document.createElement("div");
  main.className = "deck-main";
  if (renamingId === e.id) {
    main.appendChild(renameField(e));
  } else {
    const nm = document.createElement("div");
    nm.className = "deck-name";
    nm.textContent = e.name;
    if (e.preset) {
      const tag = document.createElement("span");
      tag.className = "deck-tag";
      tag.textContent = "預設";
      tag.title = "預設牌組不能改，複製一份就能改";
      nm.appendChild(tag);
    }
    main.appendChild(nm);
  }
  const meta = document.createElement("div");
  meta.className = "deck-meta";
  const chname = e.ch ? tx(e.ch.name, e.ch.name_ja) : "（角色不存在）";
  meta.innerHTML = `<span>${esc(chname)}</span><span>${e.pages} 對頁</span>`
    + `<span class="deck-status" data-status-for="${esc(e.value)}">…</span>`;
  main.appendChild(meta);
  main.appendChild(deckSkillsEl(e));
  row.appendChild(main);

  row.appendChild(deckRowActions(e, chosen));
  fillDeckStatus(e.value, row);
  return row;
}

/* 這副牌組掛了哪兩個能力，連效果一起寫出來。只給名字等於要人背——
   能力決定一整場的走向，在挑牌組時就該看得見。 */
function deckSkillsEl(e) {
  const box = document.createElement("div");
  box.className = "deck-skills";
  for (const side of ["mamodo", "partner"]) {
    const sk = (e.skills || []).find((s) => s.side === side);
    const line = document.createElement("div");
    line.className = "deck-skill" + (sk ? "" : " missing");
    const tag = document.createElement("span");
    tag.className = "deck-skill-side";
    tag.textContent = side === "mamodo" ? "魔物" : "搭檔";
    line.appendChild(tag);
    const body = document.createElement("span");
    if (sk) {
      body.innerHTML = `<b>${esc(tx(sk.name, sk.name_ja))}</b>　${esc(tx(sk.text, sk.text_ja))}`;
    } else {
      body.textContent = "沒掛能力";
    }
    line.appendChild(body);
    box.appendChild(line);
  }
  return box;
}

/* HP 與合法性要問伺服器，所以先畫骨架（名稱、角色、對頁數立刻有），回來再補這一格。
   列高不因此跳動：這一格永遠是一行。 */
function fillDeckStatus(value, row) {
  const cell = row.querySelector(`[data-status-for="${CSS.escape(value)}"]`);
  deckStatusOf(value).then((st) => {
    if (!cell.isConnected) return;
    if (st.unknown) {
      cell.textContent = "無法驗證";
      cell.className = "deck-status warn";
      cell.title = reasonsText(st.errors);
      return;
    }
    if (st.ok) {
      cell.textContent = `HP ${st.hp}`;
      cell.className = "deck-status";
      cell.title = "";
    } else {
      const why = reasonsText(st.errors) || I18n.t("reason.illegal");
      cell.textContent = "不合法：" + why;
      cell.className = "deck-status bad";
      cell.title = why;
    }
  });
}

function deckRowActions(e, chosen) {
  const acts = document.createElement("div");
  acts.className = "deck-acts";
  const btn = (label, cls, fn, title) => {
    const b = document.createElement("button");
    b.className = cls;
    b.textContent = label;
    if (title) b.title = title;
    b.onclick = fn;
    acts.appendChild(b);
    return b;
  };

  if (chosen) {
    const b = btn("使用中", "ghost", () => {});
    b.disabled = true;
  } else {
    btn("選用", "primary", () => chooseDeck(e.value), "這一局用這副");
  }
  btn(e.preset ? "複製來改" : "編輯", "ghost", () => editFromList(e));
  btn("複製", "ghost", () => copyDeck(e.value));

  if (e.preset) return acts;      // 預設牌組不提供改名與刪除
  btn("改名", "ghost", () => { renamingId = e.id; pendingDelete = null; renderDeckList(); });

  const zone = document.createElement("span");
  zone.setAttribute("data-del-zone", "");    // 點這個區域以外的地方＝取消確認
  if (pendingDelete === e.id) {
    const yes = document.createElement("button");
    yes.className = "danger";
    yes.textContent = "確定刪除";
    yes.onclick = () => {
      dropDeck(e.id);
      pendingDelete = null;
      $("dk-msg").textContent = `已刪除「${e.name}」。`;
      fillDeckSelects();          // 刪掉的若正被選用，這裡會退回第一副存在的牌組
      renderDeckList();
    };
    const no = document.createElement("button");
    no.className = "ghost";
    no.textContent = "取消";
    no.onclick = () => { pendingDelete = null; renderDeckList(); };
    zone.append(yes, no);
  } else {
    const b = document.createElement("button");
    b.className = "ghost";
    b.textContent = "刪除";
    b.onclick = () => { pendingDelete = e.id; renamingId = null; renderDeckList(); };
    zone.appendChild(b);
  }
  acts.appendChild(zone);
  return acts;
}

/* 就地改名：Enter 或失焦存檔、Esc 取消。改名是清單層級的動作（為了在清單裡分辨彼此），
   不該為了改一個字跑一趟編輯器。編輯器的 bd-name 照樣能改。 */
function renameField(e) {
  const input = document.createElement("input");
  input.className = "deck-rename";
  input.value = e.name;
  input.setAttribute("aria-label", "牌組名稱");
  let done = false;
  const save = () => {
    if (done) return;
    done = true;
    const spec = customDecks()[e.id];
    const name = input.value.trim();
    if (spec && name && name !== spec.name) {
      putDeck({ ...spec, name });
      $("dk-msg").textContent = `已改名為「${name}」。`;
    }
    renamingId = null;
    fillDeckSelects();
    renderDeckList();
  };
  input.onkeydown = (ev) => {
    if (ev.key === "Enter") { ev.preventDefault(); save(); }
    if (ev.key === "Escape") { ev.stopPropagation(); done = true; renamingId = null; renderDeckList(); }
  };
  input.onblur = save;
  setTimeout(() => { input.focus(); input.select(); }, 0);
  return input;
}

function chooseDeck(value) {
  $("your-deck").value = value;
  syncEditBtn();
  syncStartBtn();
  renderDeckList();
}

function editFromList(e) {
  if (e.preset) { copyDeck(e.value, true); return; }
  const spec = customDecks()[e.id];
  if (spec) openBuilder(spec, "decks");
}

/* 以任一牌組為底複製一份。舊版的 copyPreset() 只吃預設牌組或角色 id，
   自己的自訂牌組沒辦法分岔出一份來改。預設與自訂一律不被改動。
   open=true 時直接進編輯器改，否則只存一份複本留在清單裡。
   from 是這次操作的來源畫面，決定編輯器之後回哪裡、以及錯誤訊息寫在哪一行。 */
async function copyDeck(value, open, from) {
  const where = from === "start" ? "start-hint" : "dk-msg";
  try {
    let base;
    if (value.startsWith("custom:")) {
      const spec = customDecks()[value.slice(7)];
      if (!spec) throw new Error("找不到這副自訂牌組");
      base = { name: spec.name, character: spec.character,
               skills: spec.skills || [], pages: spec.pages };
    } else {
      const d = await api("/api/deck/" + encodeURIComponent(value));
      base = { name: d.name, character: d.character, skills: d.skills, pages: d.pages };
    }
    const copy = { id: newDeckId(0), name: base.name + "（複製）",
                   character: base.character, skills: base.skills, pages: base.pages };
    if (open) { openBuilder(copy, from || "decks"); return; }
    putDeck(copy);
    $(where).textContent = `已複製出「${copy.name}」。`;
    fillDeckSelects();
    renderDeckList();
  } catch (err) {
    $(where).textContent = "複製失敗：" + err.message;
  }
}

// ---------- 綁定 ----------

$("start-btn").onclick = startMatch;
$("skip-btn").onclick = () => { state.skip = true; };
$("again-btn").onclick = () => {
  $("result").classList.add("hidden");
  $("battle").classList.add("hidden");
  $("start").classList.remove("hidden");
  $("log").innerHTML = "";
};
$("detail-close").onclick = hideCardDetail;

/* 左上角標題＝回開始畫面。對戰還沒分出勝負時先問一次——誤點一下就丟掉整局，
   而重新開始是不可逆的（對局狀態只存在伺服器的記憶體裡，沒有「繼續上一局」）。 */
$("brand").onclick = () => {
  const inPlay = !$("battle").classList.contains("hidden") && !state.snapshot?.over;
  if (inPlay) { $("brand-confirm").classList.remove("hidden"); return; }
  goHome();
};
$("brand-no").onclick = () => $("brand-confirm").classList.add("hidden");
$("brand-yes").onclick = () => { $("brand-confirm").classList.add("hidden"); goHome(); };

function goHome() {
  state.matchId = null;
  state.playing = false;
  state.skip = false;
  hideCardDetail();
  hideToast();
  $("picker").classList.add("hidden");
  $("deckio").classList.add("hidden");
  $("result").classList.add("hidden");
  $("battle").classList.add("hidden");
  $("builder").classList.add("hidden");
  $("decks").classList.add("hidden");
  $("log").innerHTML = "";
  $("start").classList.remove("hidden");
  fillDeckSelects();
}

const charOfSelection = () => {
  const v = $("your-deck").value;
  return v.startsWith("custom:") ? customDecks()[v.slice(7)]?.character : v;
};
$("new-deck-btn").onclick = () => openBuilder(blankDraft(charOfSelection()), "start");
$("edit-btn").onclick = () => {
  const v = $("your-deck").value;
  if (v.startsWith("custom:")) { openBuilder(customDecks()[v.slice(7)], "start"); return; }
  copyPreset(v);     // 選的是預設牌組 → 以它為底複製一份來改（預設牌組本身不動）
};
$("your-deck").onchange = () => { syncEditBtn(); syncStartBtn(); };

// 牌組管理
$("decks-btn").onclick = openDeckList;
$("dk-back").onclick = closeDeckList;
$("dk-new").onclick = () => openBuilder(blankDraft(charOfSelection()), "decks");
$("dk-io").onclick = openDeckIo;
/* 刪除確認在點了別處之後自動取消。掛在冒泡階段：按鈕自己的 onclick 先跑完，
   這裡才收尾，否則重繪會在動作執行前就把那顆按鈕拆掉。 */
$("decks").addEventListener("click", (e) => {
  if (pendingDelete && !e.target.closest?.("[data-del-zone]")) {
    pendingDelete = null;
    renderDeckList();
  }
});
$("bd-back").onclick = closeBuilder;
$("bd-name").oninput = () => { draft.name = $("bd-name").value; };
$("bd-char").onchange = () => {
  const keep = draft.pages.map((pair) => pair.map((n) => {
    const c = n ? CARDS[n] : null;
    return c && c.exclusive && c.character_ja !== charOf($("bd-char").value).name_ja ? null : n;
  }));
  draft.character = $("bd-char").value;
  draft.pages = keep;        // 換角色只清掉「別人的專用卡」，通用卡留著
  draft.skills = [];
  ensureSkills(draft);       // 新角色的能力各補一個：每側一定要有
  renderBuilder();
  runValidate();
};
$("bd-save").onclick = () => {
  const spec = { id: draft.id, ...draftSpec() };
  putDeck(spec);
  draft = JSON.parse(JSON.stringify(spec));
  $("bd-msg").className = "bd-msg ok";
  $("bd-msg").textContent = "已存到這台瀏覽器。";
  fillDeckSelects();
  $("your-deck").value = "custom:" + spec.id;
};
$("io-close").onclick = () => $("deckio").classList.add("hidden");
$("io-import").onclick = importDecks;
$("picker-close").onclick = () => $("picker").classList.add("hidden");
$("picker").onclick = (e) => { if (e.target === $("picker")) $("picker").classList.add("hidden"); };
$("picker-q").oninput = renderPicker;
$("picker-legal").onchange = renderPicker;

/* 開始畫面的「以這副為底編輯」：接受預設牌組 id 或角色 id，解析成一副預設牌組後
   交給 copyDeck() 複製。空白起手要擺 24 張，門檻太高；從一副跑得動的牌組改起
   比較像原作的「編成」。預設牌組本身不動。 */
function copyPreset(deckId) {
  const id = META.decks.some((d) => d.id === deckId) ? deckId
    : (META.decks.find((d) => d.character?.id === deckId)?.id || META.decks[0].id);
  return copyDeck(id, true, "start");
}
$("card-detail").onclick = (e) => { if (e.target === $("card-detail")) hideCardDetail(); };
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    hideCardDetail();
    $("picker").classList.add("hidden");
    $("deckio").classList.add("hidden");
    return;
  }
  if (state.playing) return;
  const snap = state.snapshot;
  if (!snap || !snap.awaiting_you) return;
  const n = parseInt(e.key, 10);
  const cand = n >= 1 ? state.slotted[n - 1] : null;   // 數字鍵對應「視覺槽位」而非伺服器順序
  if (cand) pick(cand.index, cand.page, $("hand").querySelector(`.cand[data-slot="${n - 1}"]`));
});
loadMeta().catch((e) => { $("start-hint").textContent = errText(e); });
