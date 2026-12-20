"use strict";

/* Golden Memories 對戰前端。
 * 核心：伺服器一次回傳整回合的有序 events（每則都附完整盤面快照），
 * 前端逐事件「演出」——開牌→效果→攻擊(傷害浮字/HP流失)→SET→進回合，可跳過。 */

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const api = (path, opts) => fetch(path, opts).then(async (r) => {
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
});

const PLAYER = 0, OPP = 1;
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
  CARDS = META.cards || {};
  $("version").textContent = "v: " + META.version;
  fillDeckSelects();
  HAS_ART = !!META.assets_installed;
  $("start-hint").textContent = HAS_ART ? "" : "（未安裝卡圖，將以卡面文字呈現）";
}

/* 牌組選單：預設牌組 + 這台瀏覽器裡的自訂牌組（值為 `custom:<id>`）。
   AI 那一欄只給預設——對手由伺服器載入，自訂牌組不在伺服器上。 */
function fillDeckSelects() {
  const keep = { you: $("your-deck").value, ai: $("ai-deck").value };
  for (const [sel, withCustom] of [[$("your-deck"), true], [$("ai-deck"), false]]) {
    sel.innerHTML = "";
    for (const d of META.decks) {
      const o = document.createElement("option");
      o.value = d.id;
      const chname = d.character ? `${d.character.name}・` : "";
      o.textContent = `${d.name}（${chname}${d.pages}頁 · HP${d.hp}）`;
      if (d.skills?.length) o.title = d.skills.map((sk) => `${sk.name}：${sk.text}`).join("\n");
      sel.appendChild(o);
    }
    if (!withCustom) continue;
    const mine = customDecks();
    for (const id of Object.keys(mine)) {
      const spec = mine[id];
      const o = document.createElement("option");
      o.value = "custom:" + id;
      o.textContent = `${spec.name}（自訂 · ${charOf(spec.character)?.name || spec.character}）`;
      sel.appendChild(o);
    }
  }
  if (keep.you) $("your-deck").value = keep.you;
  if (keep.ai) $("ai-deck").value = keep.ai;
  else if (META.decks.length > 1) $("ai-deck").selectedIndex = 1;
  if (!$("your-deck").value) $("your-deck").selectedIndex = 0;
  syncEditBtn();
}

/* 編輯鈕一直都能按：選預設牌組時是「以它為底複製一份來改」（預設牌組本身不動），
   選自訂牌組時才是真的編輯它。按鈕上要寫清楚待會會發生哪一件事。 */
function syncEditBtn() {
  const mine = $("your-deck").value.startsWith("custom:");
  $("edit-btn").textContent = mine ? "編輯這副牌組" : "以這副為底編輯";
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
    $("start-hint").textContent = "開局失敗：" + e.message;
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
  art.textContent = c.attribute || c.name || "";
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
  banner.textContent = c.name || c.name_ja || c.number;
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
  const text = (c.effect || c.effect_ja || "").trim();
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
      <span class="setslot ${b.sets[idx] ? "held" : "empty"}" id="set-${side}"
        title="${b.sets[idx] ? "set格：保存中" : "set格：空"}">SET</span>
    </div>`;
}

/* 原作的做法：資訊列放魔物與搭檔兩個頭像，點下去才看能力（教學2「點擊角色頭像能確認角色效果」）。
 * 頭像沒有獨立素材，是專用卡卡面角落星框裡的那張臉，故以卡圖裁切呈現（見 Character.avatar）。 */
function avatarsHtml(idx) {
  const view = idx === PLAYER ? state.snapshot?.you : state.snapshot?.opponent;
  const ch = view?.character;
  if (!ch) return "";
  const slots = [
    ["mamodo", ch.avatar, ch.name || ch.name_ja],
    ["partner", ch.partner_avatar, ch.partner || ch.partner_ja],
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
  const owner = side === "mamodo" ? (ch?.name || ch?.name_ja) : (ch?.partner || ch?.partner_ja);
  const mine = (view?.skills || []).filter((sk) => sk.side === side);

  const body = mine.length
    ? mine.map((sk) => `<div class="sk">
        <div class="sk-name">${esc(sk.name)}<span class="sk-ja">${esc(sk.name_ja)}</span></div>
        <div class="sk-text">${esc(sk.text || "")}</div>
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
  if (!e.target.closest?.("#skillpop")) hideSkillPop();
});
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
  return hit ? hit.name : nameJa;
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
    logLine("錯誤：" + e.message, "dmg");
    if (state.snapshot) renderHand(state.snapshot);
  }
}

// ---------- 卡片詳情（右鍵） ----------

function showCardDetail(c) {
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
  $("detail-name").textContent = c.name || c.name_ja || c.number;
  const bits = [`${c.number}`, `攻 ${c.atk}`, (c.rarity || "").toUpperCase()];
  if (c.attribute) bits.push(c.attribute);
  if (c.color) bits.push(c.color === "red" ? "紅" : "藍");
  $("detail-meta").textContent = bits.join("　·　");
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
}
function dropDeck(id) {
  const all = customDecks();
  delete all[id];
  localStorage.setItem(STORE, JSON.stringify(all));
}
const charOf = (id) => (META?.characters || []).find((c) => c.id === id);
const lockSlot = (lock) => (lock ? META.page_lock_slots[lock] : undefined);
const slotLock = (i) =>
  Object.keys(META.page_lock_slots).find((k) => META.page_lock_slots[k] === i) || null;

function blankDraft(character) {
  const ch = charOf(character) || META.characters[0];
  return {
    id: "d" + Date.now().toString(36),
    name: `我的${ch.name}`,
    character: ch.id,
    skills: [],
    pages: Array.from({ length: META.deck_pages }, () => [null, null]),
  };
}

function openBuilder(spec) {
  draft = JSON.parse(JSON.stringify(spec));
  $("start").classList.add("hidden");
  $("builder").classList.remove("hidden");
  renderBuilder();
  runValidate();
}

function closeBuilder() {
  $("builder").classList.add("hidden");
  $("start").classList.remove("hidden");
  fillDeckSelects();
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
  renderSkillSelects();
  renderSlots();
  $("bd-delete").style.display = customDecks()[draft.id] ? "" : "none";
}

/* 每側至多一個能力，且只能是這個角色的、已實作的。未實作的照樣列出來但停用——
   讓人知道原作有這個能力、只是這裡還沒做，而不是憑空消失。 */
function renderSkillSelects() {
  const ch = charOf(draft.character);
  for (const side of ["mamodo", "partner"]) {
    const sel = $("bd-skill-" + side);
    sel.innerHTML = "";
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "（不掛）";
    sel.appendChild(none);
    for (const sk of ch.skills.filter((s) => s.side === side)) {
      const o = document.createElement("option");
      o.value = sk.name_ja;
      o.textContent = sk.name + (sk.implemented ? "" : "（尚未實作）");
      o.disabled = !sk.implemented;
      o.title = sk.implemented ? sk.text : sk.unimplemented || "";
      sel.appendChild(o);
    }
    const mine = draft.skills.find((n) => ch.skills.some((s) => s.name_ja === n && s.side === side));
    sel.value = mine || "";
  }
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
    if (q && ![c.number, c.name, c.name_ja, c.effect, c.effect_ja]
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
        msg.textContent = r.errors.join("／");
        $("bd-hp").textContent = "";
        $("bd-save").disabled = true;
      }
    } catch (e) {
      msg.className = "bd-msg bad";
      msg.textContent = "檢查失敗：" + e.message;
    }
  }, 180);
}

function syncSkills() {
  const picked = [$("bd-skill-mamodo").value, $("bd-skill-partner").value].filter(Boolean);
  draft.skills = picked;
}

function openDeckIo() {
  $("io-text").value = JSON.stringify(Object.values(customDecks()), null, 2);
  $("io-msg").textContent = "";
  $("deckio").classList.remove("hidden");
}

function importDecks() {
  let data;
  try {
    data = JSON.parse($("io-text").value);
  } catch (e) {
    $("io-msg").textContent = "這段文字不是合法的 JSON：" + e.message;
    return;
  }
  const list = Array.isArray(data) ? data : [data];
  let n = 0;
  for (const spec of list) {
    if (!spec || !spec.character || !Array.isArray(spec.pages)) continue;
    putDeck({ id: spec.id || "d" + Date.now().toString(36) + n, name: spec.name || "匯入的牌組",
              character: spec.character, skills: spec.skills || [], pages: spec.pages });
    n++;
  }
  $("io-msg").textContent = n ? `匯入了 ${n} 副。` : "沒有讀到任何牌組。";
  fillDeckSelects();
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

$("new-deck-btn").onclick = () => openBuilder(blankDraft($("your-deck").value.startsWith("custom:")
  ? customDecks()[$("your-deck").value.slice(7)]?.character : $("your-deck").value));
$("edit-btn").onclick = () => {
  const v = $("your-deck").value;
  if (v.startsWith("custom:")) { openBuilder(customDecks()[v.slice(7)]); return; }
  // 選的是預設牌組 → 以它為底複製一份來改（預設牌組本身不動）
  copyPreset(v);
};
$("your-deck").onchange = syncEditBtn;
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
  renderBuilder();
  runValidate();
};
$("bd-skill-mamodo").onchange = $("bd-skill-partner").onchange = () => { syncSkills(); runValidate(); };
$("bd-save").onclick = () => {
  const spec = { id: draft.id, ...draftSpec() };
  putDeck(spec);
  draft = JSON.parse(JSON.stringify(spec));
  $("bd-msg").className = "bd-msg ok";
  $("bd-msg").textContent = "已存到這台瀏覽器。";
  $("bd-delete").style.display = "";
  fillDeckSelects();
  $("your-deck").value = "custom:" + spec.id;
};
$("bd-delete").onclick = () => {
  dropDeck(draft.id);
  closeBuilder();
};
$("bd-copy").onclick = () => copyPreset($("bd-char").value);
$("bd-io").onclick = openDeckIo;
$("io-close").onclick = () => $("deckio").classList.add("hidden");
$("io-import").onclick = importDecks;
$("picker-close").onclick = () => $("picker").classList.add("hidden");
$("picker").onclick = (e) => { if (e.target === $("picker")) $("picker").classList.add("hidden"); };
$("picker-q").oninput = renderPicker;
$("picker-legal").onchange = renderPicker;

/* 以預設牌組為底複製一份：空白起手要擺 24 張，門檻太高；
   從一副跑得動的牌組改起比較像原作的「編成」。預設牌組本身不動。 */
async function copyPreset(deckId) {
  const id = META.decks.some((d) => d.id === deckId) ? deckId
    : (META.decks.find((d) => d.character?.id === deckId)?.id || META.decks[0].id);
  try {
    const d = await api("/api/deck/" + encodeURIComponent(id));
    openBuilder({ id: "d" + Date.now().toString(36), name: d.name + "（複製）",
                  character: d.character, skills: d.skills, pages: d.pages });
  } catch (e) {
    $("start-hint").textContent = "複製失敗：" + e.message;
  }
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
loadMeta().catch((e) => { $("start-hint").textContent = "載入失敗：" + e.message; });
