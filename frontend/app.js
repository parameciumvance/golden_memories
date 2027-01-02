"use strict";

/* Golden Memories 對戰前端。
 * 核心：伺服器一次回傳整回合的有序 events（每則都附完整盤面快照），
 * 前端逐事件「演出」——開牌→效果→攻擊(傷害浮字/HP流失)→SET→進回合，可跳過。 */

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
/* 伺服器的錯誤回應帶的是結構化理由（`{code, values}`，見 engine/issues.py），不是句子。
   把它掛在 error 上而不是塞進訊息字串——`new Error({...})` 的結果是 "[object Object]"。

   cache: "no-cache" 是說「可以存，但每次用之前先回來問」。伺服器也送同樣的指示，
   這裡再說一次不是重複：瀏覽器的「硬重新整理」只對導覽本身與載入期間的子資源繞過快取，
   頁面載好之後才由腳本發出的 fetch 不吃那個旗標——而目錄正是這樣抓的。
   症狀是 index.html 與 app.js 每次都是新版，只有 i18n/<lang>.json 停在上一版，
   於是新版按鈕查不到新鍵，首頁印出 ⟦start.rules⟧，而且硬重新整理幾次都不會好。 */
const api = (path, opts) => fetch(path, { cache: "no-cache", ...opts }).then(async (r) => {
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const detail = data.detail;
    const err = new Error(typeof detail === "string" ? detail : r.statusText);
    err.issue = detail && typeof detail === "object" ? detail : null;
    throw err;
  }
  return data;
});

/* 例外要給人看時一律經這裡：有結構化理由就按當前語言成句，沒有就退回原訊息。

   理由有兩種形狀：單一條（`{code, values}`，大多數端點）與一串（`{errors: [...]}`，
   牌組驗證與牌組碼——一副牌可能同時犯好幾條，只說第一條等於叫玩家一條一條試）。 */
const errText = (e) => {
  if (!e || !e.issue) return (e && e.message) || "";
  return Array.isArray(e.issue.errors) ? reasonsText(e.issue.errors) : reasonText(e.issue);
};

/* 開局當時伺服器的 boot id（/api/meta）。對局只活在伺服器的行程記憶體裡，行程一換就
   全數不見——記下它，之後對局查不到時才分得出是「伺服器換過一輪」還是這個 id 本來就
   不存在。不用版本號：同一版的容器重啟版本字串一模一樣。 */
let bootAtStart = null;

/* 對局查不到時該說什麼。

   必須**重抓** /api/meta，不能讀啟動時抓的那份 META——重啟之後它還是舊的，拿它比對
   永遠相等，等於沒做。/api/ 的回應帶 no-store、api() 又用 cache: "no-cache"，重抓拿得到
   新值。

   抓不到就不猜（伺服器可能正在重啟，那一趟也會失敗）：退回原本的說法。謊稱重啟過與
   謊稱沒重啟一樣糟。

   只在錯誤路徑上多這一趟，平時不花。 */
async function matchGoneText(e) {
  if (!e || !e.issue || e.issue.code !== "match_not_found" || !bootAtStart) return errText(e);
  try {
    const fresh = await api("/api/meta");
    if (fresh.boot_id && fresh.boot_id !== bootAtStart) return I18n.t("battle.serverRestarted");
  } catch (_) { /* 伺服器可能正在重啟 */ }
  return errText(e);
}

const PLAYER = 0, OPP = 1;

/* 對局雙方的稱呼。引擎只有 0 與 1，「你」「AI」是呈現層的字——
   資訊列與對戰紀錄都用它，兩邊分頭寫會在換語言時只改到一半。 */
/* 以下三個把「絕對座位」與「畫面上的哪一側」接起來。

   事件裡的索引是絕對座位（伺服器的 0 號位、1 號位），而 state.board 是視角相對的
   （索引 0 永遠是自己）。單人對戰時兩者剛好相同，因為自己永遠是 0 號位；連線對戰的
   座位 1 則會整個相反——傷害浮字落錯邊、翻牌動畫翻錯側，而盤面數字是對的，所以看起來
   不像壞掉，只像「怪怪的」。state.seat 是唯一的真相，由快照的 viewer 帶來。 */
const sideOf = (seat) => (seat === state.seat ? "you" : "opp");
const sideSeat = (idx) => (idx === PLAYER ? state.seat : 1 - state.seat);
const sideName = (seat) => (seat === state.seat
  ? I18n.t("battle.sideYou") : opponentName());

/* 對手在介面上怎麼稱呼。

   單人對戰是「NPC」，三語相同（battle-ui〈對手在介面上稱為 NPC〉）；連線對戰的對手
   是另一個人，不該叫 NPC——有暱稱就用暱稱，沒設就用當前語言的預設稱呼。

   暱稱是使用者輸入。它會出現在資訊列（經 esc 進 innerHTML）與對戰紀錄（經 text node），
   兩條路都不會讓它變成標記。 */
function opponentName() {
  if (!state.room) return I18n.t("battle.sideNpc");
  const nicks = state.room.nicknames || [];
  return nicks[1 - state.seat] || I18n.t("battle.sideOpponent");
}

/* 卡片文字的回退鏈：當前語言 → 日文原值 → 最後手段。見 i18n.js 的 text()。
   伺服器給的譯文對照裡沒有日文（它是權威資料本身），所以日文介面會自然落回 `ja`。 */
const tx = (field, ja, last) => I18n.text(field, ja, last);
let CARDS = {};  // 卡號 → 卡面資料（/api/meta 提供，公開遊戲資料）
let HAS_ART = true;  // 卡圖是否安裝；沒有時頭像退回文字圓片
let META = null;     // /api/meta 整份（牌組編輯器要角色、能力與組牌位置資訊）

const state = {
  matchId: null,
  // 自己坐在哪一個絕對座位。單人對戰永遠是 0；連線對戰由快照的 viewer 決定。
  seat: 0,
  // 連線對戰時的房間：{ code, token, table, nicknames, status }。單人對戰為 null，
  // 而「是不是連線對戰」整個介面都問這一個欄位。
  room: null,
  maxHp: [1, 1],
  snapshot: null,
  board: null,     // 畫面上的盤面：{hps,hearts,shields,atks,sets,pages:[pv|null,pv|null],first,round}
  skip: false,
  playing: false,
  slots: [null, null, null],  // 候選槽位 → 牌組頁 index（維持卡片位置用）
  slotted: [],                // 依槽位排好的候選（鍵盤 1/2/3 對應視覺位置）
  // 新回合開始到雙方開牌之間，事件帶的 atks 一律不採用，見 updateBoard 的註解
  atkFrozen: true,
  /* 畫面上的數字目前走到哪。與 state.board 分開的理由：數值是一格一格跳過去的，
     跳到一半時「盤面是多少」與「畫面寫著多少」本來就不同，而只有前者可以拿來做判斷。
     名字不叫 shown——state.board.shown 已經是「這一側有沒有開著頁」了。 */
  display: { atks: [0, 0], hearts: [0, 0], shields: [0, 0] },
  // 正在預覽、尚未送出的那一組：{index, page, el}。null 表示還沒選。
  preview: null,
  tickers: { atks: [null, null], hearts: [null, null], shields: [null, null] },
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
  $("start-hint").textContent = HAS_ART ? "" : I18n.t("start.noArt");
  renderOnlineBtn();
  // 人數先問一次：按鈕上那個數字要在第一眼就在，不是等人點進去才知道
  Online.online().then((o) => { onlineCount = o.count || 0; renderOnlineBtn(); })
    .catch(() => {});
  openInvite();
}

/* 建房時給的連結是 `/?room=XXXXXX`（見 api_room_create 的 join_url）。點進來的人
   還沒選牌組，所以不自動加入——帶他到大廳、房號填好、切到房號那一頁，剩下的他自己按。
   自動加入等於替他決定用哪一副牌組打，而那是這一局唯一要他決定的事。 */
function openInvite() {
  const code = new URLSearchParams(location.search).get("room");
  if (!code) return;
  openOnline();
  showOnlineTab("code");
  $("on-join-code").value = code.trim().toUpperCase();
}

/* 介面文本目錄。可用語言由伺服器回報（localization〈可用語言由伺服器回報〉），
   前端不自己寫死一份清單——寫兩處必然漂移。 */
async function loadCatalogues() {
  const langs = (META.languages || []).map((l) => l.code);
  await Promise.all(langs.map(async (code) => {
    try {
      I18n.setCatalogue(code, await api(`/i18n/${code}.json`));
    } catch (e) {
      // i18n-exempt: 主控台訊息，玩家看不到；真要翻它還得先有目錄，而這裡正是目錄載不到的分支
      console.error(`[i18n] 載不到 ${code} 的介面文本`, e);
    }
  }));
  I18n.setLang(chooseLanguage(langs));
  applyStaticText();
  renderLangPick();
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

/* 語言切換入口。選項照 /api/meta 的 languages 生，當前語言標在按鈕上
   （battle-ui〈語言切換入口〉）。前端不自己寫死一份語言清單——寫兩處必然漂移。 */
function renderLangPick() {
  const box = $("langpick");
  box.innerHTML = "";
  for (const l of META?.languages || []) {
    const on = l.code === I18n.lang();
    const b = document.createElement("button");
    b.type = "button";
    b.className = "lang" + (on ? " on" : "");
    b.lang = l.code;              // 語言名用該語言自己的字型排
    b.textContent = l.name;
    if (on) b.setAttribute("aria-current", "true");
    else b.onclick = () => switchLang(l.code);
    box.appendChild(b);
  }
}

/* 換語言只換字。對局狀態一律在伺服器，這裡一步都不碰它——
 * 連一次請求都不發（localization〈切換語言不改變任何對局結果〉）。
 *
 * 重畫的是「目前看得到的東西」：已寫出的紀錄整段重新成句（事件存著，見 logLine），
 * 開著的畫面重跑自己的渲染函式。演出進行中不動盤面——那是一半的狀態，
 * 接下來的事件本來就會把它畫完；硬套快照反而會把演出跳掉。 */
function switchLang(code) {
  if (!code || code === I18n.lang()) return;
  localStorage.setItem(LANG_KEY, code);
  I18n.setLang(code);
  applyStaticText();
  renderLangPick();
  $("start-hint").textContent = HAS_ART ? "" : I18n.t("start.noArt");
  fillDeckSelects();
  renderLog();
  if (!$("decks").classList.contains("hidden")) renderDeckList();
  if (!$("builder").classList.contains("hidden")) renderBuilder();
  if (!$("picker").classList.contains("hidden") && pickFor) {
    openPicker(pickFor.index, pickFor.k);
  }
  renderOnlineBtn();
  if (!$("online").classList.contains("hidden")) {
    renderOnlineCount();
    renderTables(tableRows);
    syncOnlineNote();
  }
  if (!$("waiting").classList.contains("hidden")) showWaiting();
  renderLink();
  hideSkillPop();
  hideCardDetail();
  // 規則頁不跟著關：它是讀物，切語言是為了換一種語言讀同一段，不是為了離開它
  if (rulesOpen()) openRules();
  if (state.board) {
    renderBars();
    $("roundinfo").innerHTML = roundInfoHtml(state.board.round,
                                             state.snapshot?.max_rounds ?? 10);
  }
  if (state.snapshot && !state.playing) applySnapshot(state.snapshot);
  // 教學不因切語言而中斷：對局狀態不動，停在同一則，換一種語言重講
  if (inTutorial()) {
    loadTutorialData(code).then(() => {
      tutRender();
      if (state.snapshot && !state.playing) renderHand(state.snapshot);
      if (!$("result").classList.contains("hidden") && state.snapshot) showResult(state.snapshot);
    }).catch(() => {});
  }
}

/* 把 index.html 裡標了鍵的靜態文字填上當前語言。
 *
 * 鍵寫在 HTML 而不是在這裡逐個 `$("x").textContent = t(...)`：那些字本來就長在版面上，
 * 分成兩處寫必然漂移；而且新增一種語言只要多一份目錄，不必動程式（localization
 * 〈介面文字不寫死〉）。三種標法分別對應文字節點、title 與 placeholder——
 * 後兩者是屬性，querySelectorAll 看不出差別，所以各給一個屬性名。
 *
 * HTML 裡刻意不留一份中文當備援：留了就是第二份文案。目錄真的載不到時 t() 回傳
 * ⟦key⟧，看得出是哪個鍵壞了，而不是靜靜變成一片空白（決策 8）。 */
function applyStaticText(root = document) {
  // 靜態文字也拿得到規則數字：「最多 10 回合」這種句子裡的 10 是引擎說了算的，
  // 打進三種語言就是同一個數字寫三次。規則說明早就這樣做了，介面文字沒有理由例外。
  const nums = META.rule_numbers || {};
  for (const el of root.querySelectorAll("[data-t]")) {
    el.textContent = I18n.t(el.dataset.t, nums);
  }
  for (const el of root.querySelectorAll("[data-t-title]")) el.title = I18n.t(el.dataset.tTitle);
  for (const el of root.querySelectorAll("[data-t-ph]")) el.placeholder = I18n.t(el.dataset.tPh);
  for (const el of root.querySelectorAll("[data-t-aria]")) {
    el.setAttribute("aria-label", I18n.t(el.dataset.tAria));
  }
  // <html lang> 影響中日文的字型挑選，所以它的值也是每種語言各一份（zh-TW 的頁面標 zh-Hant）
  document.documentElement.lang = I18n.t("lang.html");
}


/* 把伺服器回報的理由成句。
 *
 * 伺服器給的是種類與具名值（見 engine/issues.py），不是句子——規則層不該知道
 * 「mamodo」在繁中叫「魔物」、英文叫 Mamodo。這裡是那個知識唯一該待的地方
 * （design 決策 4；`SIDE_NAMES` 原本在引擎裡，已隨本次改動刪除）。 */
function reasonText(iss) {
  const v = { ...(iss?.values || {}) };
  if (v.side) v.side = I18n.t("side." + v.side);
  if (v.slot) v.slot = I18n.t("slot." + v.slot);
  /* 清單型的值（如重複卡出現在哪幾對頁）在這裡接成一串。交給 interpolate 的 String()
     會接成 "1,2"——分隔符是語言的事，而伺服器只給種類與值，不給標點。 */
  for (const k of Object.keys(v)) {
    if (Array.isArray(v[k])) v[k] = v[k].join(I18n.t("common.listSep"));
  }
  let code = iss?.code || "illegal";
  // 卡片未實作但資料沒給原因時，別讓文案長出一對空括號
  if (code === "card_unimplemented" && !v.why) code = "card_unimplemented_no_reason";
  return I18n.t("reason." + code, v);
}

const reasonsText = (list) => (list || []).map(reasonText).join(I18n.t("common.reasonSep"));

/* 本地就能判斷的理由也走同一條路，形狀與伺服器一致——兩種形狀會讓呼叫端得分兩路處理。 */
const localIssue = (code, values) => ({ code, values: values || {} });

/* 要用 throw 送出去的理由。訊息字串只給開發者看（主控台／堆疊），成句一律走 issue——
   `new Error("找不到…")` 那種寫法等於把中文釘死在程式裡，換語言就換不掉。 */
const issueError = (code, values) => Object.assign(new Error(code), {
  issue: localIssue(code, values),
});

/* 牌組選單：預設牌組 + 這台瀏覽器裡的自訂牌組（值為 `custom:<id>`）。
   AI 那一欄只給預設——對手由伺服器載入，自訂牌組不在伺服器上。 */
function fillDeckSelects() {
  const keep = { you: $("your-deck").value, ai: $("ai-deck").value };
  for (const [sel, withCustom] of [[$("your-deck"), true], [$("ai-deck"), false]]) {
    sel.innerHTML = "";
    /* 兩條隨機的路排在最前面。對手那側預設就停在「隨機組一副」——每局換一個對手，
       是這個選項存在的理由（random-deck〈對手預設就是隨機組的〉）。 */
    for (const src of RANDOM_SOURCES) {
      const o = document.createElement("option");
      o.value = src.value;
      o.textContent = src.label();
      o.title = src.why();
      sel.appendChild(o);
    }
    for (const d of META.decks) {
      const o = document.createElement("option");
      o.value = d.id;
      const ch = d.character ? tx(d.character.name, d.character.name_ja) : "";
      /* pages 只有「不合法」那個樣板用得到——合法的牌組一定是 12 對頁
         （DECK_PAGES = 候選數 + 最大回合數 − 1，頁數不符的牌組 API 直接擋掉），
         每副都印同一個數字等於沒說。不合法時它反而說明了為什麼不合法，所以留著。 */
      const vals = { name: presetDeckName(d), ch, pages: d.pages, hp: d.hp };
      o.textContent = ch ? I18n.t("deck.option", vals) : I18n.t("deck.optionNoChar", vals);
      if (d.skills?.length) o.title = d.skills.map((sk) => I18n.t("deck.skillLine", {
        name: tx(sk.name, sk.name_ja), text: tx(sk.text, sk.text_ja),
      })).join("\n");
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
      const vals = { name: spec.name, ch, pages };
      o.textContent = I18n.t("deck.custom", vals);
      sel.appendChild(o);
      deckStatusOf(o.value).then((st) => {
        if (!o.isConnected) return;
        if (st.ok) o.textContent = I18n.t("deck.customHp", { ...vals, hp: st.hp });
        else if (st.ok === false) o.textContent = I18n.t("deck.customIllegal", vals);
      });
    }
  }
  /* 先清空再塞回去：選單重畫後 value 會自動停在第一個選項（也就是「隨機挑一副」），
     那是個真值，用 `if (!value)` 判斷不出「剛才選的那副已經不在了」。 */
  $("your-deck").value = keep.you || "";
  $("ai-deck").value = keep.ai || "";
  /* 你這側預設第一副預設牌組：初次進來就被丟進一場不知道自己用什麼的對局，
     比「每局換一個對手」難接受得多。隨機是選出來的，不是預設給你的。 */
  if (!$("your-deck").value) $("your-deck").value = META.decks[0]?.id || RANDOM_BUILD;
  if (!$("ai-deck").value) $("ai-deck").value = RANDOM_BUILD;
  syncEditBtn();
  syncStartBtn();
  syncDeckFaces();
}

/* 開始畫面的牌組頭像。選牌組其實是在選角色——角色決定基本 HP 與兩個能力——而牌組名
 * 括號裡那個角色名在說同一件事，只是要讀。臉不用讀，掃一眼就知道換到誰了。
 *
 * 用的是對戰中那兩個頭像的同一份資料與同一個裁切（avatarStyle）：頭像沒有獨立素材，
 * 是專用卡卡面角落星框裡的那張臉。這裡不給點擊——能力在下拉的 title 裡，
 * 而開始畫面上多一個會跳出浮層的東西只會擋住它自己要做的事。 */
/* 兩個隨機來源（random-deck〈牌組來源包含兩條隨機的路〉）。它們是**來源**不是某一副牌：
   停在這裡時，實際用哪一副由伺服器在每一局開始時決定，所以角色與初始 HP 在開局前
   並不存在。差別只在來源——一個是現成的，一個是當場組的。 */
const RANDOM_PICK = "random:pick";
const RANDOM_BUILD = "random:build";

/* 文案寫成字面呼叫而不是 `t(cond ? "a" : "b")`：雙向掃描只認 `t("字面值")`，
   動態拼出來的鍵會被當成沒人用而報成廢棄文案（見 test_i18n）。 */
const RANDOM_SOURCES = [
  { value: RANDOM_PICK,
    label: () => I18n.t("deck.randomPick"),
    why: () => I18n.t("deck.randomPickWhy") },
  { value: RANDOM_BUILD,
    label: () => I18n.t("deck.randomBuild"),
    why: () => I18n.t("deck.randomBuildWhy") },
];
const randomSource = (value) => RANDOM_SOURCES.find((r) => r.value === value);
const isRandom = (value) => Boolean(randomSource(value));

function deckCharacter(value) {
  if (isRandom(value)) return null;       // 還沒決定，不是「查不到」
  if (!value) return null;
  if (value.startsWith("custom:")) {
    const spec = customDecks()[value.slice(7)];
    return spec ? charOf(spec.character) : null;
  }
  return META.decks.find((d) => d.id === value)?.character || null;
}

function syncDeckFaces() {
  renderFaces("your-deck", "your-faces");
  renderFaces("ai-deck", "ai-faces");
}

function renderFaces(selId, boxId) {
  const value = $(selId).value;
  /* 來源是隨機時，角色與初始 HP 在開局前並不存在（random-deck〈隨機來源在開局前沒有
     角色與初始 HP〉）。畫兩個「？」而不是留白，也不是先畫一位之後再換掉——顯示一個
     會被換掉的值，比不顯示更難讀。兩個格子佔的位置與真頭像一樣，所以版面不跳。 */
  if (isRandom(value)) {
    const nm = I18n.t("deck.undecided");
    $(boxId).innerHTML = [0, 1].map(() =>
      `<span class="avatar noart undecided" role="img"
        title="${esc(nm)}" aria-label="${esc(nm)}"
        ><span class="initial">?</span></span>`).join("");
    return;
  }
  const ch = deckCharacter(value);
  const slots = ch ? [[ch.avatar, tx(ch.name, ch.name_ja)],
                      [ch.partner_avatar, tx(ch.partner, ch.partner_ja)]] : [];
  $(boxId).innerHTML = slots.map(([av, nm]) => {
    if (!nm) return "";
    const art = HAS_ART && av ? avatarStyle(av) : "";
    return `<span class="avatar${art ? "" : " noart"}" style="${art}"
      role="img" title="${esc(nm)}" aria-label="${esc(nm)}"
      ><span class="initial">${esc(nm.slice(0, 1))}</span></span>`;
  }).join("");
}

/* 編輯鈕一直都能按：選預設牌組時是「以它為底複製一份來改」（預設牌組本身不動），
   選自訂牌組時才是真的編輯它。按鈕上要寫清楚待會會發生哪一件事。 */
function syncEditBtn() {
  const value = $("your-deck").value;
  /* 隨機來源沒有哪一副可以當底——它還不是一副牌。停用而不是藏起來：
     按鈕消失會讓那一列的寬度變動（battle-ui〈畫面佈局穩定〉）。 */
  $("edit-btn").disabled = isRandom(value);
  const mine = value.startsWith("custom:");
  $("edit-btn").textContent = mine ? I18n.t("start.editThisDeck") : I18n.t("start.editAsBase");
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
  if (isRandom(value)) {
    // 還沒決定用哪一副，沒有合法性可言——真正用上的那副由伺服器驗
    note.textContent = randomSource(value).why();
    return;
  }
  if (!value.startsWith("custom:")) return;    // 預設牌組一定合法，不必等
  note.textContent = I18n.t("common.checking");
  deckStatusOf(value).then((st) => {
    if ($("your-deck").value !== value) return;   // 期間又換過牌組，這個結果已經過期
    if (st.unknown) {
      note.className = "hint deck-note warn";
      note.textContent = I18n.t("start.cannotVerify");
      $("start-btn").disabled = false;            // 問不到就別擋人，開局時伺服器還會再驗一次
      return;
    }
    if (st.ok) {
      note.textContent = I18n.t("common.hp", { hp: st.hp });
      $("start-btn").disabled = false;
    } else {
      const why = reasonsText(st.errors) || I18n.t("reason.illegal");
      note.className = "hint deck-note bad";
      note.textContent = I18n.t("start.deckNotPlayable", { why });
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
    bootAtStart = META && META.boot_id;
    state.maxHp = [data.snapshot.you.hp, data.snapshot.opponent.hp];
    rememberMyDeck(data.your_deck);
    clearLog();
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
  return { ...opponentBody($("ai-deck").value), ...deckBody($("your-deck").value) };
}

/* 對手那側的欄位名不一樣（`opponent_deck` / `opponent_random`），但「是哪一種」的
   判斷只該有一處，所以借 deckBody 判完再改名。對手不吃自訂牌組，只會是這兩種。 */
function opponentBody(value) {
  const body = deckBody(value);
  return body.random_deck ? { opponent_random: body.random_deck }
                          : { opponent_deck: body.deck };
}

/* 牌組選單的值 → 請求裡的牌組欄位。單人對局、開房、加入、入座，四個入口共用這一個：
   自訂牌組要整副送過去，預設牌組只要名字，而「哪一種」只該判斷一次。 */
function deckBody(value) {
  if (value === RANDOM_BUILD) return { random_deck: { kind: "build" } };
  if (value === RANDOM_PICK) return { random_deck: randomPickPool() };
  if (!value.startsWith("custom:")) return { deck: value };
  const spec = customDecks()[value.slice(7)];
  if (!spec) throw issueError("custom_deck_missing");
  return {
    deck_spec: { name: spec.name, character: spec.character,
                 skills: spec.skills, pages: spec.pages },
  };
}

/* 「隨機挑一副」的候選。

   為什麼由這裡送而不是伺服器自己找：自訂牌組不存在於伺服器（battle-api〈自訂牌組的
   驗證與使用〉），它無從得知這個人櫃子裡有什麼。預設牌組以名字給就夠，自訂牌組要
   整副送過去。

   不合法的自訂牌組先在這裡濾掉——抽到一副開不了局的牌組，等於這個選項壞了。
   伺服器收到之後仍會再濾一次：規則權威在引擎，這裡只是少送幾副。
   合法性問的是既有的那份快取，還沒問到答案的一律先送，讓伺服器去判。 */
function randomPickPool() {
  const decks = (META?.decks || []).map((d) => d.id);
  const mine = customDecks();
  const specs = [];
  for (const id of Object.keys(mine)) {
    if (settledDeckStatus["custom:" + id]?.ok === false) continue;
    const spec = mine[id];
    specs.push({ name: spec.name, character: spec.character,
                 skills: spec.skills, pages: spec.pages });
  }
  return { kind: "pick", decks, specs };
}

// ---------- 卡片 / 頁面渲染 ----------

/* thumb＝縮圖：只畫插圖，不畫名稱列、效果框與卡號列（battle-ui〈窄螢幕的候選以縮圖呈現〉）。
 *
 * 為什麼不是把整張卡等比縮小：卡片內部是「名稱列／效果四行／卡號列高度固定，插圖吸收
 * 剩餘」，卡愈小插圖佔比愈低——72px 寬的卡只剩約 10px 高的插圖，一條縫而已。
 * 原作的縮圖就是插圖本身（量過教學2 那一排：插圖視窗 60x48 = 1:0.8），而 .art.hasimg
 * 已經把卡圖裁成同一個比例，所以縮圖不需要另一套裁切。
 *
 * 讀效果靠預覽：點一下就把那一組完整畫到主畫面上。右鍵的卡片詳情也還在。 */
function cardEl(c, { mini = false, thumb = false, showAtk = false } = {}) {
  const el = document.createElement("div");
  el.className = `card ${c ? c.rarity : "c"} ${c ? c.color : ""}`
    + (mini ? " mini" : "") + (thumb ? " thumb" : "");
  if (!c) { el.innerHTML = `<div class="eff">${esc(I18n.t("card.none"))}</div>`; return el; }
  el.dataset.number = c.number;
  el.title = I18n.t("card.rightClickHint");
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
      // 備援數字一律移除：showAtk 時卡圖上那個數字由 artWithOverlay 畫在遮罩裡，
      // 位置與字級都跟著遮罩走，不是把這一個留在原處。
      atkBadge.remove();
      // 卡圖是後到的，而它一到就換一種插圖區高度（.art.hasimg），效果區跟著改變高度，
      // 於是溢不溢出也跟著變——圖到了要重新量這張卡。
      if (el.isConnected) markClipped(el);
      // 縮圖不印單張攻擊力（見下面的 thumb 那一行）——開關與它一起擋，
      // 不靠「目前沒有呼叫點同時傳兩個」這種巧合。
    }, { showAtk: showAtk && !thumb });
  }
  el.appendChild(art);
  /* 縮圖到此為止。卡圖印的攻擊力那塊補丁掛在 .artwrap 裡，一併繼承——所以縮圖上
     不會冒出單張的攻擊力，只有該組的合計，與原作一致。 */
  if (thumb) { atkBadge.remove(); return el; }   // 縮圖上不畫單張攻擊力，只有該組的合計
  const banner = document.createElement("div");
  banner.className = "banner";
  banner.textContent = tx(c.name, c.name_ja, c.number);
  el.appendChild(banner);
  const eff = document.createElement("div");
  eff.className = "eff";
  for (const [i, line] of effectLines(c).entries()) {
    const ln = document.createElement("div");
    ln.className = i === 0 ? "eff-do" : "eff-cond";
    fillEffect(ln, line);
    eff.appendChild(ln);
  }
  el.appendChild(eff);
  const meta = document.createElement("div");
  meta.className = "meta";
  // 中間格是屬性。它不是裝飾：22 張卡的效果以「自己開的是某屬性的見開き」為發動條件，
  // 兩個角色能力也只加成特定屬性的見開き——選牌時三組六張同時在場，這件事得在卡面上
  // 看得到，不能只有右鍵的卡片詳情查得到。沒有屬性的卡不插這一格，也不留空位。
  const attr = tx(c.attribute, c.attribute_ja);
  meta.innerHTML = `<span class="num">${c.number}</span>`
    + (attr ? `<span class="attr">${esc(attr)}</span>` : "")
    + `<span class="rar">${(c.rarity || "").toUpperCase()}</span>`;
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
function artWithOverlay(c, onReady, { showAtk = false } = {}) {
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
    /* 逐張檢視的場合（卡片詳情、牌組編輯器、挑卡視窗）在遮罩那一格補印這張卡的
       實際攻擊力——c.atk 是 card_view 給的 effective_atk，已經含金色化的 +1，
       正是引擎實際用的那個值。場上與候選不走這條：那裡照原作只畫見開き的合計。
       數字另外掛一個元素、不塞進 .atkover，因為遮罩是 aria-hidden 的純背景。 */
    if (showAtk) {
      const num = document.createElement("div");
      num.className = "atk " + (c.number.endsWith("L") ? "right" : "left");
      // 閃電先進、數字後進：卡面上數字是壓在閃電上的。
      num.appendChild(StatIcons.cardBolt());
      const text = document.createElement("span");
      text.className = "atknum";
      text.textContent = c.atk;
      num.appendChild(text);
      wrap.appendChild(num);
    }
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
  // SET 卡的效果文是兩句：做什麼、什麼時候發動。切開的位置是語言相關的——日文與
  // 中文的條件句以「発動／發動」收尾，英文的則以 Fires 起頭——所以切法本身是一條
  // 文本（card.setTail），不是寫死在這裡的規則。寫死的那一版只認得中日文，英文會
  // 整段擠成一行。
  const m = new RegExp(I18n.t("card.setTail")).exec(text);
  if (!m || !m.index) return [text];
  return [text.slice(0, m.index).trim(), m[0].trim()];
}

/* 效果文的 token 化：把一行文字切成「文字節點」與「圖示節點」交錯的串。
 *
 * 哪一段寫法是哪個圖示，是各語言文本裡的一張表（icon.rules），不是寫死在這裡——同一個
 * 數值三種語言寫法不同（心／心之力／heart power）、語序也不同（日文「攻+15」、英文
 * 「+15 attack」），這些差異由文本承擔，新增一種語言只要補一張表。切法本身在
 * StatIcons.tokenise（不碰 DOM，所以 node 下測得到逐張卡的結果）。
 *
 * 產出是節點不是 HTML 字串：卡片文字目前一路到 textContent，完全不可能變成標記，
 * 這個性質要保住（add-stat-icons 決策 6）。 */
function effectNodes(line, inLang) {
  // inLang 是「這一行是哪個語言寫的」，預設當前語言；卡片詳情下面那行原文是日文，
  // 拿當前語言的表去切它會一個也切不到。沒有表就會是 null，整行原樣出文字。
  const rules = I18n.data("icon.rules", inLang);
  // 上色的兩張表接成一張：數字的增減（delta）與關鍵詞（keyword）在卡面上是同一件事，
  // 都是「這段字有自己的顏色」。兩張表的樣式不會互咬——一邊只找帶號數字，一邊只找詞。
  const marks = [...(I18n.data("icon.keyword", inLang) || []),
                 ...(I18n.data("icon.delta", inLang) || [])];
  const out = [];
  for (const piece of StatIcons.tokenise(line, rules, marks)) {
    if (!piece.icon) {
      // mark＝這段字在卡面上是有顏色的：+N 綠、-N 紅、金色回憶綠、屬性名水藍。
      // 記號就是類別名，中間不轉譯。包一層 span 著色，字仍然只經 textContent。
      if (piece.mark) {
        const sp = document.createElement("span");
        sp.className = piece.mark;
        sp.textContent = piece.text;
        out.push(sp);
      } else {
        out.push(document.createTextNode(piece.text));
      }
      continue;
    }
    const el = StatIcons.statIcon(piece.icon, I18n.t(`icon.name.${piece.icon}`));
    out.push(el || document.createTextNode(piece.text));
    // keep＝圖示與原文都留。只有行首宣告的 SET 是這樣，卡面上印的就是「[手] SET：」；
    // 當名詞用的那幾處（01-133L／01-145R／01-174L）卡面只印圖示、沒有 SET 字樣。
    if (piece.keep) out.push(document.createTextNode(piece.text));
  }
  return out;
}

/* 把一行效果文填進某個元素。取代 el.textContent = line。 */
function fillEffect(el, line) {
  el.textContent = "";
  for (const node of effectNodes(line)) el.appendChild(node);
  return el;
}

/* 效果文放不下時在下緣淡出，讓人看得出是「下面還有」而不是寫完了（wrap-set-condition 決策 2）。
 * 只能在卡片進了版面之後量：`.eff` 的高度來自卡片的縱向彈性分配，離屏量到的是內容高，
 * 怎麼量都不溢出。量的是一個布林，不回寫任何尺寸。
 * 只對戰鬥畫面上的卡（一次最多十張）呼叫；牌組編輯器一次畫幾十張，不在這裡量。 */
const isClipped = (el) => el.scrollHeight > el.clientHeight + 1;  // +1：次像素的高度差不算溢出

function markClipped(root) {
  for (const eff of root.querySelectorAll(".eff")) {
    // 被切的可能是整格（非 SET 卡只有一段，溢出的是 .eff 本身），也可能是末段
    // （SET 卡的兩段各自 overflow: hidden，.eff 自己不會溢出）。淡出要加在真的被切的
    // 那一個上面，否則「下面還有」會指錯地方——續寫處在中間而不是底下。
    // 「做什麼」不在此列：它夾在固定的兩行上，-webkit-line-clamp 已經替它打了 `…`，
    // 再加一層淡出只是把同一件事說兩遍。
    const cond = eff.querySelector(".eff-cond");
    if (cond) cond.classList.toggle("clipped", isClipped(cond));
    eff.classList.toggle("clipped", isClipped(eff));
  }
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
/* 合計攻擊力那一顆（放射星芒＋數字）。場上與候選共用這一個產生器——
 * 兩邊各寫一份長得像的 HTML，就會各自漂移，而那正是「同一個數字兩種長相」的來源
 * （tidy-candidate-overlays 決策 1）。字一律只經 textContent。 */
function atkBurst(val) {
  const burst = document.createElement("span");
  burst.className = "atk-burst";
  // 閃電先進、數字後進：原作的數字是壓在閃電上的，交叉處正好被數字蓋住。
  burst.appendChild(StatIcons.burstBolts());
  const num = document.createElement("span");
  num.className = "atk-num";
  num.textContent = String(val);
  burst.appendChild(num);
  return burst;
}

/* 合計攻擊力著色時拿來比的基準：**兩張卡的攻擊力本身**，連號的 +2 要先扣掉。
 *
 * 為什麼扣：那個 +2 是「這一組連號」掙來的，是玩家選牌換來的加成，不是這一頁本來
 * 的樣子。不扣的話連號頁的基準等於它自己，於是連號永遠不上色——而連號正是選牌時
 * 最該看得出來的一件事。扣掉之後，連號且沒被動過手腳的那一頁會是綠的。
 *
 * 為什麼不改引擎的 round_initial_atk：那是**規則的一部分**，01-177L
 * 「【攻が初期値より低いとき】攻+15」讀的就是它，含不含 +2 會改變那張卡發不發動
 * （engine/effects 的 atkDownFromInitial）。所以這裡另算一個只供呈現的值，
 * 場上與候選走同一條算式——兩邊各寫一份就會各自漂移。 */
function atkColourBase(atk, consecutive) {
  const bonus = (META.rule_numbers || {}).consecutiveBonus || 0;
  return atk - (consecutive ? bonus : 0);
}

/* 合計比基準高是增加色、低是減少色、一樣就不上色。抽出來是為了讓場上與候選
 * 共用同一個判斷——顏色語彙沿用卡面效果文那一套（--n-up／--n-down）。 */
function atkTrendClass(now, base) {
  if (now > base) return "num-up";
  if (now < base) return "num-down";
  return "";
}

/* 比的是引擎給的目標值，不是跳號途中顯示到哪了：數字從 20 走到 15 的路上會經過
 * 19、18…，跟著顯示值比的話顏色要到第一格才變紅，看起來像「數字先動、顏色後追」。
 * 顏色在事件抵達的那一刻就定下來，數字再慢慢走過去。 */
function atkTrend(idx) {
  const b = state.board;
  if (!b || !b.shown[idx] || !b.baseAtks) return "";
  return atkTrendClass(b.atks[idx], atkColourBase(b.baseAtks[idx], b.consecutives[idx]));
}

function renderAtkTotal(side) {
  const idx = side === "opp" ? OPP : PLAYER;
  const b = state.board;
  const el = $("atk-" + side);
  const shown = b && b.shown[idx];
  // 數字讀顯示值（跳號走到哪就寫到哪），顏色讀目標值（見 atkTrend）。
  const val = shown ? String(state.display.atks[idx]) : "–";
  const changed = el.dataset.val !== undefined && el.dataset.val !== val && shown;
  el.dataset.val = val;
  el.classList.toggle("empty", !shown);
  el.textContent = "";
  const burst = atkBurst(val);
  // 增減色沿用卡面效果文那一套（--n-up／--n-down）：同一件事在同一個畫面上
  // 有兩種顏色語彙，玩家得各記一套。
  const trend = atkTrend(idx);
  if (trend) burst.querySelector(".atk-num").classList.add(trend);
  el.appendChild(burst);
  if (changed) pulse(el.querySelector(".atk-num"), "bump");
}

function renderPageSlot(slotId, page, { flip = false } = {}) {
  const slot = $(slotId);
  const side = slotId.startsWith("opp") ? "opp" : "you";
  const idx = side === "opp" ? OPP : PLAYER;
  if (state.board) {
    state.board.shown[idx] = !!page;
    state.board.consecutives[idx] = !!(page && page.consecutive);
    // 剛畫上去的頁還沒有任何效果作用於其上，所以基準就是它自己——不跟著設的話，
    // 上一回合留下來的基準會拿來跟這一頁比，預覽一畫上去就先上了色。
    if (page) {
      state.board.atks[idx] = page.atk;
      state.board.baseAtks[idx] = page.atk;
      // 新畫上去的一頁直接顯示它自己的攻擊力，不從上一頁的數字跳上來——
      // 那不是「這個值變了」，是換了一頁。跳號留給效果造成的增減。
      stopTick("atks", idx);
      state.display.atks[idx] = page.atk;
    }
  }
  renderAtkTotal(side);
  slot.innerHTML = "";
  if (!page) return;  // 空頁面槽留白（不畫框）
  const wrap = document.createElement("div");
  wrap.className = "page" + (flip ? " flip-in" : "");
  wrap.appendChild(pageInner(page));
  slot.appendChild(wrap);
  markClipped(wrap);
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
  // 刻意不用 view.name：那是引擎的內部標籤（"you"／"ai"），不是給人讀的
  const seat = sideSeat(idx);
  const name = sideName(seat);
  const isFirst = b.first === seat;   // b.first 是絕對座位，idx 是畫面上的哪一側
  return `<div class="hprow">
      <span class="hpheart">${StatIcons.statIconHtml("hp", I18n.t("icon.name.hp"))}</span>
      <span class="hpnum"><span id="hpnum-${side}">${hp}</span><small>/${mhp}</small></span>
      <div class="hpbar"><div class="hpfill" id="hpfill-${side}" style="width:${pct}%"></div></div>
    </div>
    <div class="inforow">
      <span class="firsttag ${isFirst ? "first" : "second"}"
        title="${esc(isFirst ? I18n.t("battle.firstTitle") : I18n.t("battle.secondTitle"))}"
        >${esc(isFirst ? I18n.t("battle.firstTag") : I18n.t("battle.secondTag"))}</span>
      ${avatarsHtml(idx)}
      <span class="pname">${esc(name)}</span>
      <span class="gem heart" id="heart-${side}" title="${esc(I18n.t("battle.heart"))}"
        >${StatIcons.statIconHtml("heart", I18n.t("icon.name.heart"))}<span class="statnum"
        >${state.display.hearts[idx]}</span></span>
      <span class="stat shield ${state.display.shields[idx] ? "" : "off"}" id="shield-${side}"
        title="${esc(I18n.t("battle.shield", { n: b.shields[idx] }))}"
        >${StatIcons.statIconHtml("shield", I18n.t("icon.name.shield"))}<span class="statnum"
        >${state.display.shields[idx]}</span></span>
      <button type="button" class="setslot ${b.sets[idx] ? "held" : "empty"}" id="set-${side}"
        data-setowner="${idx}"
        title="${esc(b.sets[idx]
          ? (idx === PLAYER ? I18n.t("battle.setHeldYours") : I18n.t("battle.setHeldOpp"))
          : I18n.t("battle.setEmpty"))}"
        >${StatIcons.statIconHtml("set", I18n.t("icon.name.set"))}</button>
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
      title="${esc(I18n.t("battle.avatarTitle", { name: nm }))}"
      aria-label="${esc(I18n.t("battle.avatarAria", { name: nm }))}"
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
    : `<div class="sk-none">${esc(I18n.t("battle.noSkillThisSide"))}</div>`;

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
  if (e.target.closest?.(".logbtn")) { openLog(); return; }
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
      ? I18n.t("battle.oppSetHeld") : I18n.t("battle.oppSetEmpty"));
    return;
  }
  if (!set) { say(I18n.t("battle.yourSetEmpty")); return; }
  const card = CARDS[set.source];
  if (!card) { say(I18n.t("battle.setSource", { source: set.source })); return; }
  showCardDetail(card, I18n.t("battle.setNote", { round: set.registered_round }));
}
/* 對戰記錄的面板。寬螢幕上記錄常駐在側欄裡，這兩個函式只動外殼的 open——
   外殼在寬螢幕是 display: contents，加不加 open 都不產生盒子，所以同一段程式兩邊通用，
   不必問「現在是不是手機」。開關不碰對局狀態，也不讓演出前進或倒退
   （battle-ui〈結算回饋〉：日誌非常駐時入口要固定可達）。 */
function openLog() { $("logwrap").classList.add("open"); $("log-close").focus(); }
function closeLog() { $("logwrap").classList.remove("open"); }

/* 直式手機的頂列選單（規則／語言／版本）。寬螢幕上那三樣本來就攤在頂列，
   menuopen 在那邊沒有對應的樣式，加了也不會變，所以同一段程式兩邊通用。 */
function closeMenu() {
  $("topbar").classList.remove("menuopen");
  $("menu-btn").setAttribute("aria-expanded", "false");
}
function toggleMenu() {
  const on = $("topbar").classList.toggle("menuopen");
  $("menu-btn").setAttribute("aria-expanded", on ? "true" : "false");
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
/* ---------- 數值逐格跳號 ----------
 *
 * 合計攻擊力、心之力與盾的變化一格一格走過去：變化的方向與幅度本身就是演出的一部分，
 * 瞬間換掉只剩下結果。HP 不跳——單次傷害動輒數十點，逐格跳會把一次攻擊拖成好幾秒。
 *
 * 三件事決定了這個寫法：
 * 1. **不阻塞演出。** ticker 自己跑，step() 照原本的節拍 await。寫成 await tick(...)
 *    會把每一則事件的節拍都拉長。
 * 2. **同一項不重起。** 下一則事件來時只是換了目標，ticker 每一格都重讀 state.board，
 *    所以會從當前顯示的值續跳，不會回頭重來，也不會有兩段跳號同時進行。
 * 3. **總時長有預算。** 每格的間隔由差值分攤，再夾在上下限之間：差 1 格時是一次
 *    看得見的停頓，差 30 格時也不會跳成好幾秒。
 */
const TICK_BUDGET_MS = 300;   // 一次跳號想花掉的總時間
const TICK_MIN_MS = 10;       // 每格最短：再短就只是糊成一團
const TICK_MAX_MS = 110;      // 每格最長：差 1~2 格時不要快到看不見

function tickGap(dist) {
  if (dist <= 0) return TICK_MAX_MS;
  return Math.min(TICK_MAX_MS, Math.max(TICK_MIN_MS, Math.round(TICK_BUDGET_MS / dist)));
}

/* 把某一項的某一側畫出來。只改那個數字，不整段重繪資訊列——
 * renderBars() 要連頭像、SET 格、先攻徽章一起重建，每一格都做一次太貴。 */
function paintStat(field, idx) {
  const side = idx === PLAYER ? "you" : "opp";
  if (field === "atks") {
    const el = $("atk-" + side);
    const num = el.querySelector(".atk-num");
    /* 跳號途中只有數字在變，星芒那一整顆不必每格重建一次——量過：差 20 格時
       整顆重建會把 300ms 的預算吃成將近 900ms，與 effect_applied 的節拍完全脫節。
       顏色每次都跟著同步：它讀的是目標值（atkTrend），所以事件一到就該變，
       不能等跳號走完。 */
    if (num && state.board && state.board.shown[idx]) {
      num.textContent = String(state.display.atks[idx]);
      el.dataset.val = num.textContent;
      const trend = atkTrend(idx);
      num.classList.toggle("num-up", trend === "num-up");
      num.classList.toggle("num-down", trend === "num-down");
      return;
    }
    renderAtkTotal(side);
    return;
  }
  const el = $(`${field === "hearts" ? "heart" : "shield"}-${side}`);
  const num = el && el.querySelector(".statnum");
  if (num) num.textContent = String(state.display[field][idx]);
  // 盾歸零時整顆要暗下來，那是 barHtml 裡的 class，這裡跟著切。
  if (field === "shields" && el) el.classList.toggle("off", !state.display.shields[idx]);
}

function stopTick(field, idx) {
  const t = state.tickers[field];
  if (t[idx]) { clearTimeout(t[idx]); t[idx] = null; }
}

/* 把某一項推向 state.board 的值。已經在跑的 ticker 不重起——它下一格自己會讀到新目標。
 *
 * 間隔一個目標只算一次，不是每一格都照**剩餘**距離重算：那樣越接近目標每格越慢
 * （剩 1 格時 tickGap 回的是上限），20 格的總時長會變成預算的三倍左右——量過 860ms。
 * 目標換了才重新定速，所以「差 1 格的慢速」不會被帶進後面那段差 40 格的跳號裡。 */
function tickTo(field, idx) {
  // 先畫一次：顏色與空／滿狀態讀的是目標值，事件一到就該反映，不能等跳號走完。
  // 數字這一下仍寫當前顯示值，所以看起來就是「顏色先定、數字再走過去」。
  paintStat(field, idx);
  if (state.tickers[field][idx]) return;
  if (!state.board) return;
  let target = state.board[field][idx];
  let gap = tickGap(Math.abs(target - state.display[field][idx]));
  if (target === state.display[field][idx]) return;
  const stepOnce = () => {
    state.tickers[field][idx] = null;
    const now = state.board ? state.board[field][idx] : target;
    if (now !== target) {            // 目標換了：重新定速，從當前顯示的值續跳
      target = now;
      gap = tickGap(Math.abs(target - state.display[field][idx]));
    }
    const cur = state.display[field][idx];
    if (cur === target) { paintStat(field, idx); return; }
    if (state.skip) { state.display[field][idx] = target; paintStat(field, idx); return; }
    state.display[field][idx] = cur + Math.sign(target - cur);
    paintStat(field, idx);
    state.tickers[field][idx] = setTimeout(stepOnce, gap);
  };
  state.tickers[field][idx] = setTimeout(stepOnce, state.skip ? 0 : gap);
}

/* 讓顯示值追上盤面。instant：不跳號，直接到位（開新局、離開對局、按下跳過）。 */
function syncDisplay({ instant = false } = {}) {
  if (!state.board) return;
  for (const field of ["atks", "hearts", "shields"]) {
    for (const idx of [PLAYER, OPP]) {
      if (instant) {
        stopTick(field, idx);
        state.display[field][idx] = state.board[field][idx];
        paintStat(field, idx);
      } else {
        tickTo(field, idx);
      }
    }
  }
}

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
  // 事件帶的是 [0號位, 1號位]，board 要的是 [自己, 對手]。單人對戰時這個對調是
  // 恆等式，連線對戰的座位 1 就不是了。
  const mine = state.seat, theirs = 1 - state.seat;
  for (const k of keys) if (ev[k]) b[k] = [ev[k][mine], ev[k][theirs]];
  // base_atks 與 atks 同進同退（都受 skipAtks 擋）：事件名用底線、board 用駝峰，
  // 所以沒跟著上面那個同名迴圈走。
  if (!skipAtks && ev.base_atks) b.baseAtks = [ev.base_atks[mine], ev.base_atks[theirs]];
  renderBars();
  // 合計攻擊力、心之力、盾一律走跳號（skipAtks 時 b.atks 本來就沒變，ticker 會原地停下）。
  syncDisplay();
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
  if (typeof snap.viewer === "number") state.seat = snap.viewer;
  const prev = resetBoard ? null : state.board;
  state.board = {
    hps: [snap.you.hp, snap.opponent.hp],
    hearts: [snap.you.heart, snap.opponent.heart],
    shields: [snap.you.shield, snap.opponent.shield],
    atks: [snap.you.current_atk, snap.opponent.current_atk],
    // 本回合開牌時的攻擊力。拿它與 atks 比就知道這一頁被效果調高還是調低——
    // 引擎給的，前端不自己記（battle-api〈事件自帶盤面快照〉）。
    baseAtks: [snap.you.round_initial_atk, snap.opponent.round_initial_atk],
    sets: [snap.you.has_set, snap.opponent.has_set],
    // 對頁與其合計攻擊力都保留到下次選牌，故沿用上一輪的顯示狀態
    shown: prev ? prev.shown.slice() : [false, false],
    consecutives: prev ? prev.consecutives.slice() : [false, false],
    first: snap.first,
    round: snap.round,
  };
  // 顯示值先追上盤面再畫——反過來的話，renderBars 會先把上一局的舊數字寫上去。
  // 新的一局直接到位，不從 0 跳上來。
  syncDisplay({ instant: resetBoard });
  renderBars();
  // 原作是左上角一塊寫著「R1」的小牌子；這裡照它做成兩行，窄欄位也不會折行折得難看
  $("roundinfo").innerHTML = roundInfoHtml(snap.round, snap.max_rounds);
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
      else if (prev) {
        state.board.atks[idx] = prev.atks[idx];
        // 基準要跟著一起留：只留 atks 的話，留下來的那個數字會被拿去跟歸零後的
        // 基準比，於是上一回合打完的頁在場上會莫名其妙變成綠色。
        state.board.baseAtks[idx] = prev.baseAtks[idx];
        renderAtkTotal(side);
      }
    }
  }
  renderHand(snap);
  if (snap.over) showResult(snap);
}

/* 原作是左上角一塊寫著「R1」的小牌子；這裡照它做成兩行，窄欄位也不會折行折得難看。
   兩行拆成兩個鍵，是因為第二行在三種語言裡的接法不同（「／共 10」對上「of 10」）。 */
function roundInfoHtml(round, max) {
  return `${esc(I18n.t("battle.roundHead", { round }))}<br><small>${esc(I18n.t("battle.roundOf", { max }))}</small>`;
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

/* 直式手機那一檔。斷點與 style.css 的 `@media (max-width: 620px)` 同一個值——
   候選要畫成縮圖還是完整卡面，JS 與 CSS 必須同時改口，不然會出現「有效果文的節點
   被縮圖的樣式壓成一條縫」。改口的時機也要接住：轉螢幕、改視窗大小都會跨過它。 */
/* 「長按就是系統選單」的裝置。與 PHONE 是兩回事：PHONE 問的是版面寬度（窄到要換
   一套排版），這個問的是輸入方式——觸控筆電寬得很，長按照樣會叫出選單。 */
const COARSE = window.matchMedia("(pointer: coarse)");
const PHONE = window.matchMedia("(max-width: 620px)");
PHONE.addEventListener("change", () => {
  if (state.snapshot && !state.playing) renderHand(state.snapshot);
});

function renderHand(snap) {
  const hand = $("hand");
  hand.classList.remove("busy");
  /* 重建候選列會換掉每一個 .cand 元素，預覽指著的那一個也在內。
     只要這一輪還在等我們選牌、而且預覽的那一組還在候選裡，就把預覽接回新的元素上。
     連線對戰裡對手一出牌就會推一次快照過來，順手清掉預覽的話，玩家會發現自己
     正看著、甚至正按著的那一組突然不見了——而他什麼也沒做。
     接得回去的時候**不**收頁面槽的狀態：收了會連按住的倒數一起取消。 */
  const keepIndex = (state.preview && snap.awaiting_you) ? state.preview.index : null;
  state.preview = null;
  if (keepIndex === null) clearPreviewUi();
  hand.innerHTML = "";
  const label = document.createElement("div");
  label.className = "handlabel";
  label.textContent = snap.awaiting_you ? I18n.t("battle.pickPrompt") : I18n.t("battle.matchOver");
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
    // 合計攻擊力與場上同一種呈現：同一顆星芒，壓在該組兩張卡的交界、遮罩帶中央。
    // 不另掛「連号+2」——那 +2 早就算進這個數字裡了，徽章只是在解釋數字怎麼來的。
    const atk = document.createElement("div");
    atk.className = "atk-total cand-atk";
    const burst = atkBurst(p ? p.atk : 0);
    /* 候選也上色，與場上同一條算式：合計對上 atkColourBase 算出來的基準。
       候選還沒被任何效果作用過，所以這裡上色的實際就是「這一組是連號」——
       那正是選牌當下最該一眼看出來的事。p.atk 是 candidates_view 覆寫過的
       page_atk_for()，連號的 +2 已經算在裡面了。 */
    if (p) {
      const trend = atkTrendClass(p.atk, atkColourBase(p.atk, p.consecutive));
      if (trend) burst.querySelector(".atk-num").classList.add(trend);
    }
    atk.appendChild(burst);
    c.appendChild(atk);
    c.appendChild(pageInner(p, { mini: true, thumb: PHONE.matches }));
    // 引導期間只有被指定的那一組可選（battle-ui〈玩家操作選牌〉的教學例外）。
    // 其餘不是拿掉而是暗下來並說明理由——選項無故失效比沒有選項更難理解。
    const want = tutPickFor(snap.round);
    if (want !== undefined && snap.awaiting_you) {
      if (cand.index === want) {
        c.classList.add("tut-pick");
        c.title = tutT().pickThis || "";
      } else {
        c.classList.add("tut-locked");
        c.tabIndex = -1;
        c.setAttribute("aria-disabled", "true");
        c.title = tutFill(tutT().lockedPick || "", null, null);
      }
    }
    const go = () => {
      if (tutBlocking() || c.classList.contains("tut-locked")) return;
      preview(cand.index, p, c);        // 點一下只是預覽，送出要在主畫面上按住
    };
    c.onclick = go;
    c.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } };
    row.appendChild(c);
  });
  hand.appendChild(row);
  markClipped(row);
  if (keepIndex !== null) {
    const again = (snap.candidates || []).find((c) => c.index === keepIndex);
    const el = row.querySelector(`.cand[data-slot="${state.slots.indexOf(keepIndex)}"]`);
    if (again && el && !el.classList.contains("tut-locked")) preview(keepIndex, again.page, el);
    else clearPreviewUi();          // 那一組已經不在候選裡了（換回合了）
  }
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

const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/* 事件只帶日文能力名；中譯從快照裡該方掛的能力找回來。 */
function skillLabel(actor, nameJa) {
  // actor 是絕對座位，不是畫面上的哪一側
  const view = actor === state.seat ? state.snapshot?.you : state.snapshot?.opponent;
  const hit = (view?.skills || []).find((sk) => sk.name_ja === nameJa);
  return hit ? tx(hit.name, hit.name_ja) : nameJa;
}

/* 同上，但不指定是誰的能力。
 *
 * 傷害推導裡的「對頁加成」兩邊都可能給：自己的角色能力加自己的攻，對手的角色能力
 * 也可以扣自己的攻（ブラゴ「異なる強さ」＝「相手の手札・山札の⚡-1」）。照攻擊方
 * 去找就會在那種情況下找不到，退回日文名——畫面上看起來像「這個能力沒有譯名」，
 * 其實是找錯了人。 */
function skillLabelAnySide(nameJa) {
  for (const view of [state.snapshot?.you, state.snapshot?.opponent]) {
    const hit = (view?.skills || []).find((sk) => sk.name_ja === nameJa);
    if (hit) return tx(hit.name, hit.name_ja);
  }
  return nameJa;
}

/* 對戰紀錄存的是事件（文本鍵與具名值），不是成好句的字串。
 *
 * 存字串的話，中途換語言只剩兩條路：把已經寫出來的紀錄丟掉，或留著不翻——
 * 一局打到一半的紀錄是玩家唯一能回頭看的東西，兩種都不行。
 * 存事件則整段重新成句即可（renderLog，任務 4.3）。 */
const logEntries = [];

function logLine(key, values, cls, head) {
  const entry = { key, values, cls, head };
  logEntries.push(entry);
  const log = $("log");
  log.appendChild(logLineEl(entry));
  log.scrollTop = log.scrollHeight;
}

function logLineEl(e) {
  const line = document.createElement("div");
  if (e.head) line.classList.add("rhead");
  if (e.cls) line.classList.add(e.cls);
  // 缺模板時 t() 回傳 ⟦key⟧——紀錄少一行、或多一行空白，都比看得見的怪字難查（決策 8）
  const slots = [];
  const text = I18n.t(e.key, resolveValues(e.values, slots));
  // 哨兵帶序號，所以切開之後是「文字、序號、文字、序號…」交錯；用序號回頭取卡，
  // 同一行有兩個卡片插值、或模板把同一個插值用了兩次，都還是指向對的那張。
  // 模板根本沒用到那個插值時這裡一個切口都沒有，整行就是一段文字，與今天相同。
  const parts = text.split(CARD_SLOT_RE);
  line.appendChild(document.createTextNode(parts[0]));
  for (let i = 1; i < parts.length; i += 2) {
    const slot = slots[Number(parts[i])];
    if (slot && slot.$ === "card") line.appendChild(cardButton(slot.card));
    else if (slot && slot.$ === "damage") line.appendChild(damageButton(slot));
    line.appendChild(document.createTextNode(parts[i + 1]));
  }
  return line;
}

/* 紀錄裡可點開詳情的卡名。
 *
 * 用 <button> 而不是加了 click 的 <span>：鍵盤可達、焦點環、朗讀時報成按鈕，三件事
 * 都是免費的（決策 4）。字一律只經 textContent——卡名是資料，資料不會變成標記。 */
function cardButton(card) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "logcard";
  b.textContent = cardName(card);
  b.title = card.number;          // 卡號不佔行寬，但指上去仍查得到（決策 5）
  b.addEventListener("click", () => showCardDetail(card));
  return b;
}

/* 紀錄裡可點開計算過程的傷害值。與 cardButton 同一個形狀——用 <button>，
 * 鍵盤可達、焦點環、朗讀時報成按鈕都是免費的。 */
function damageButton(slot) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "logdmg";
  b.textContent = String(slot.value);
  b.title = I18n.t("dmg.open");
  b.setAttribute("aria-label", I18n.t("dmg.openOf", { n: slot.value }));
  b.addEventListener("click", () => showDamageDetail(slot));
  return b;
}

/* 具名值裡也有要翻的東西（是誰、哪種封鎖、能力叫什麼），所以存的是「指向什麼」
 * 而不是「寫成什麼」。
 *
 * 存成字串會過一次就定型：模板在換語言時換掉了，值卻還是當初那個語言——
 * 英文介面照樣讀到「你 受到直接傷害 5」裡的那個「你」。所以這裡一律存標記，
 * 到 logLineEl 要畫出來時才解開。 */
const ofSide = (i) => ({ $: "side", i });
const ofBlock = (what) => ({ $: "block", what });
const ofLuck = (lucky) => ({ $: "luck", lucky });
const ofSkill = (actor, nameJa) => ({ $: "skill", actor, nameJa });
const ofCard = (number) => ({ $: "card", number });
/* 傷害值：帶著它自己的推導。推導整份黏在標記上而不是事後去翻事件——紀錄換語言時
   整段重新成句（renderLog），那時早就離開當初那則事件了。 */
const ofDamage = (value, breakdown, actor) => ({ $: "damage", value, breakdown, actor });

/* 哨兵：成句之後要在這裡切開，把可點的卡名放進去（決策 2）。
 *
 * 挑的是不會出現在任何語言文本裡的字元。它只在「要元素」的那一側放進去，而放進去的
 * 那一段必然會被切掉——畫面上看得到哨兵就是哪裡漏切了，測試盯著這件事。 */
const CARD_SLOT = (i) => `\u0000${i}\u0000`;
const CARD_SLOT_RE = /\u0000(\d+)\u0000/;

/* sink＝「我要元素」。給了就把卡登記進去、該處填哨兵；沒給就直接解析成卡名文字。
 *
 * 兩種呼叫端：紀錄要可點的元素，浮動提示只要字（決策 3）。共用同一條解析，
 * 所以兩邊永遠顯示同一個名字。卡池查不到就一律退回卡號文字，不留死入口（決策 6）。 */
function resolveValues(values, sink) {
  if (!values) return values;
  const out = {};
  for (const [k, v] of Object.entries(values)) {
    if (!v || typeof v !== "object" || !v.$) { out[k] = v; continue; }
    if (v.$ === "side") out[k] = sideName(v.i);
    else if (v.$ === "block") out[k] = blockText(v.what);
    else if (v.$ === "luck") out[k] = v.lucky ? I18n.t("log.lucky") : I18n.t("log.unlucky");
    else if (v.$ === "skill") out[k] = skillLabel(v.actor, v.nameJa);
    else if (v.$ === "card") {
      const card = CARDS[v.number];
      if (!card) out[k] = v.number;
      else if (!sink) out[k] = cardName(card);
      else { out[k] = CARD_SLOT(sink.push({ $: "card", card }) - 1); }
    }
    else if (v.$ === "damage") {
      // 沒有推導就不留入口：點了沒反應的入口比沒有入口更難理解（與卡池查無該卡同理）
      if (!sink || !v.breakdown || !v.breakdown.length) out[k] = v.value;
      else out[k] = CARD_SLOT(sink.push(v) - 1);
    }
    else out[k] = v;
  }
  return out;
}

/* 卡名，缺譯時回退日文、再缺就卡號——與卡片詳情的標題同一個取法。 */
const cardName = (c) => tx(c.name, c.name_ja, c.number);

/* 換語言時整段重新成句。條目與順序不動，只有字換掉。 */
function renderLog() {
  const log = $("log");
  log.innerHTML = "";
  for (const e of logEntries) log.appendChild(logLineEl(e));
  log.scrollTop = log.scrollHeight;
}

function clearLog() {
  logEntries.length = 0;
  $("log").innerHTML = "";
}

function toast(text, cls) {
  const t = $("toast");
  t.className = "toast show " + (cls || "");
  t.textContent = text;
}
function hideToast() { $("toast").className = "toast"; }

/* 回合開場字幕。
 *
 * 跳過時整個不出現：跳過的意思是「動畫我看過了」，而字幕純粹是動畫——回合數同時
 * 寫在左上角那塊牌子上，資訊不會因此漏掉。
 *
 * 最終回合另外標一行。最後一回合的選擇與其他回合不同（之後只剩比較剩餘 HP），
 * 這件事不該要玩家自己從回合數推算。判定讀快照的 max_rounds，不在前端寫死 10。 */
function showRoundBanner(round) {
  if (state.skip) return false;
  const el = $("round-banner");
  el.textContent = "";
  const n = document.createElement("div");
  n.className = "rb-n";
  n.textContent = I18n.t("battle.roundHead", { round });
  el.appendChild(n);
  const max = state.snapshot && state.snapshot.max_rounds;
  if (max && round >= max) {
    const f = document.createElement("div");
    f.className = "rb-final";
    f.textContent = I18n.t("battle.finalRound");
    el.appendChild(f);
  }
  el.classList.add("show");
  return true;
}

function hideRoundBanner() { $("round-banner").classList.remove("show"); }

/* block 動作的 what → 文本鍵。引擎那邊是 effects._BLOCKS。
   認不得的 what 照原值印出來，不讓它變成一行空白。 */
const blockText = (what) => (
  ["heal", "heartDown", "atkDown", "atkChange"].includes(what)
    ? I18n.t("block." + what) : what);

async function step(ev) {
  const d = (ms) => sleep(state.skip ? 0 : ms);
  switch (ev.kind) {
    case "round_start":
      state.board.round = ev.round;
      state.board.first = ev.first;
      $("roundinfo").innerHTML = roundInfoHtml(ev.round, state.snapshot?.max_rounds ?? 10);
      state.atkFrozen = true;               // 到 reveal 為止，事件帶的 atks 都是歸零後的值
      updateBoard(ev);                      // 不清場：上一回合的對頁留到玩家選牌時才換掉
      logLine("log.round", { round: ev.round, who: ofSide(ev.first) }, null, true);
      if (showRoundBanner(ev.round)) {
        await d(760);
        hideRoundBanner();
        await d(200);                       // 等它淡完再往下演，別讓字幕壓著開牌
      } else {
        await d(420);
      }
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
      logLine("log.reveal");
      /* 開牌那行要說得出開的是哪幾張。原本只寫「雙方開牌」，於是回頭想查對手開了什麼，
         紀錄裡只有效果有發動的那幾張查得到——沒發動的那張連名字都沒出現過。
         直式手機的選牌態只把對手那一頁畫成插圖（battle-ui〈對頁保留至下次選牌〉），
         名稱與效果文就是靠這兩行在紀錄裡留下來的。 */
      for (const who of ev.order) {
        const [a, b] = ev.pages[who];
        logLine("log.revealSide", { who: ofSide(who), a: ofCard(a), b: ofCard(b) });
      }
      await d(460);
      break;
    }
    case "effect_applied":
      updateBoard(ev);
      flashCard(ev.actor, ev.source);
      toast(I18n.t("toast.effect", resolveValues({ source: ofCard(ev.source) })), "fx");
      logLine("log.effect", { source: ofCard(ev.source) });
      await d(520);
      hideToast();
      break;
    case "effect_skipped":
      await d(0);
      break;
    case "skill_applied": {
      updateBoard(ev);
      const label = skillLabel(ev.actor, ev.skill);
      toast(I18n.t("toast.skill", { label }), "fx");
      logLine("log.skill", { who: ofSide(ev.actor), label: ofSkill(ev.actor, ev.skill) },
              "skill");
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
      toast(I18n.t("toast.set", resolveValues({ source: ofCard(ev.source) })), "set");
      logLine("log.setRegistered", { source: ofCard(ev.source) }, "set");
      await d(360);
      hideToast();
      break;
    case "luck":
      toast(ev.lucky ? I18n.t("toast.lucky") : I18n.t("toast.unlucky"),
            ev.lucky ? "lucky" : "unlucky");
      {
        const result = ofLuck(ev.lucky);
        if (ev.forced) logLine("log.luckForced", { result });
        else logLine("log.luck", { result });
      }
      await d(460);
      hideToast();
      break;
    case "attack": {
      const def = 1 - ev.attacker;
      updateBoard(ev);
      // 会心／回避要講出來，否則玩家只看到傷害莫名變大或變成 0（數值是自訂的，見 data/house-rules.json）
      if (ev.evaded) {
        floatOn(sideOf(def), I18n.t("float.evade"), "evade");
        logLine("log.evaded",
                { who: ofSide(def), attacker: ofSide(ev.attacker), atk: ev.atk }, "evade");
        await d(520);
        break;
      }
      if (ev.crit) {
        toast(I18n.t("toast.crit"), "crit");
        logLine("log.crit", { who: ofSide(ev.attacker), atk: ev.atk }, "crit");
        await d(420);
        hideToast();
      }
      if (ev.damage > 0) { floatOn(sideOf(def), `-${ev.damage}`, ev.crit ? "dmg crit" : "dmg"); hit(sideOf(def)); }
      {
        const v = { who: ofSide(ev.attacker), atk: ev.atk, shield: ev.shield,
                    // 推導整份黏在這裡，紀錄換語言重新成句時才還找得到它
                    damage: ofDamage(ev.damage, ev.breakdown, ev.attacker) };
        if (ev.shield) logLine("log.attackShield", v, "dmg");
        else logLine("log.attack", v, "dmg");
      }
      await d(560);
      break;
    }
    case "atk_change":
      // 補這一則的理由：在此之前，效果改攻擊力時玩家只看到攻擊力條無聲地跳一下。
      // 傷害的推導不靠這則事件拼（引擎自己記著），所以這裡純粹是演出。
      updateBoard(ev);
      {
        const cls = ev.after >= ev.before ? "buff" : "debuff";
        const v = { who: ofSide(ev.target), before: ev.before, after: ev.after };
        // 兩個鍵都得是 logLine 的字面第一參數，缺字查帳才看得到它們
        if (ev.card) logLine("log.atkChange", { ...v, src: ofCard(ev.card) }, cls);
        else if (ev.skill) logLine("log.atkChange",
                                   { ...v, src: ofSkill(ev.target, ev.skill) }, cls);
        else logLine("log.atkChangeAnon", v, cls);
      }
      await d(360);
      break;
    case "direct_damage":
      updateBoard(ev);
      floatOn(sideOf(ev.target), `-${ev.value}`, "dmg direct");
      hit(sideOf(ev.target));
      logLine("log.directDamage", { who: ofSide(ev.target), value: ev.value }, "dmg");
      await d(500);
      break;
    case "direct_immune":
      logLine("log.directImmune", { who: ofSide(ev.target), value: ev.value });
      await d(260);
      break;
    case "heal":
      updateBoard(ev);
      floatOn(sideOf(ev.target), `+${ev.value}`, "heal");
      logLine("log.heal", { who: ofSide(ev.target), value: ev.value }, "heal");
      await d(420);
      break;
    case "set_fired":
      updateBoard(ev);
      flashCard(ev.actor, ev.source);
      toast(I18n.t("toast.setFired", resolveValues({ source: ofCard(ev.source) })), "set");
      logLine("log.setFired", { source: ofCard(ev.source) }, "set");
      await d(620);
      hideToast();
      break;
    /* 「這回合不准做某事」的封鎖與它擋下來的事（見 design 決策 18）。
       擋下來的事一定要說出來——不然畫面上只會看到「回血卡打了但血沒加」。 */
    case "blocked":
      logLine("log.blocked", { who: ofSide(ev.target), what: ofBlock(ev.what) }, "block");
      await d(300);
      break;
    case "heal_blocked":
      floatOn(sideOf(ev.target), "✕", "block");
      logLine("log.healBlocked", { who: ofSide(ev.target), value: ev.value }, "block");
      await d(380);
      break;
    case "heart_down_blocked":
      logLine("log.heartDownBlocked", { who: ofSide(ev.target) }, "block");
      await d(300);
      break;
    case "atk_down_blocked":
      logLine("log.atkDownBlocked", { who: ofSide(ev.target) }, "block");
      await d(300);
      break;
    case "atk_change_blocked":
      logLine("log.atkChangeBlocked", { who: ofSide(ev.target) }, "block");
      await d(300);
      break;
    case "heart_cap":
      updateBoard(ev);
      logLine("log.heartCap", { who: ofSide(ev.target), cap: ev.cap }, "block");
      await d(360);
      break;
    case "hp_scaled":
      updateBoard(ev);
      floatOn(sideOf(ev.target), "÷2", "dmg direct");
      hit(sideOf(ev.target));
      logLine("log.hpScaled", { who: ofSide(ev.target), hp: ev.hp }, "dmg");
      await d(520);
      break;
    case "set_destroyed":
      updateBoard(ev);
      if (ev.source) {
        logLine("log.setDestroyedSource",
                { who: ofSide(ev.target), source: ofCard(ev.source) }, "set");
      } else {
        logLine("log.setDestroyed", { who: ofSide(ev.target) }, "set");
      }
      await d(480);
      break;
    case "keep_turn_order":
      logLine("log.keepTurnOrder", null, "set");
      await d(360);
      break;
    /* turn_order_kept 是下一回合開始時的確認，刻意不另外寫一行：緊接著的 round_start
       已經印了「第 N 回合（X先攻）」，再講一次只是重複。留著 case 是為了表明它被看過了，
       不是漏掉掉進 default。 */
    case "turn_order_kept":
      break;
    /* 会心／回避被壓成 0（01-178R、01-128R）。這兩個先前沒人接，打出去畫面上毫無反應。 */
    case "crit_zeroed":
      logLine("log.critZeroed", { who: ofSide(ev.target) }, "block");
      await d(320);
      break;
    case "evasion_zeroed":
      logLine("log.evasionZeroed", { who: ofSide(ev.target) }, "block");
      await d(320);
      break;
    /* 「ラウンドNの攻+X」排到了已經過去的回合（見 design 決策 17）。
       靜默吃掉會讓人以為生效了，所以這裡照樣留一行。 */
    case "schedule_missed":
      logLine("log.scheduleMissed", { who: ofSide(ev.actor), round: ev.round_wanted });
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

/* 直式手機的版面分兩態（battle-ui〈直式手機的版面隨對局階段切換〉，照原作）：
 *
 *   選牌態（演出以外）  候選列在；對手那一側只畫插圖，不佔一個完整卡面的高度
 *   結算態（演出進行中）候選列收起；雙方的見開き都展成完整卡面
 *
 * 原作就是這樣容納的——選牌中（190906 skill+／教學2）對手那一側只是一張插圖，
 * 結算中（教學3）候選列整條不見。兩態各自只有「一個完整卡面 ＋ 一塊小東西」，
 * 所以卡面做得大；三塊同時常駐就只能每塊都縮。
 *
 * 版面本身全寫在 CSS 裡，這裡只掛一個類別。寬螢幕沒有這一段：那裡高度夠，維持常駐。
 */
function setPhase() {
  $("battle").classList.toggle("settling", !!state.playing);
}

async function playEvents(events) {
  const mid = state.matchId;
  state.playing = true;
  setPhase();
  state.skip = false;
  $("skip-btn").classList.remove("invisible");
  for (const ev of events) {
    // 期間離開了對局（教學中按了字標並確認）：剩下的演出不該再作用在別的盤面上
    if (state.matchId !== mid) break;
    await step(ev);
    if (state.matchId !== mid) break;
    // 跳過跳的是演出，不是講解——按跳過的意思是「動畫我看過了」，不是「別跟我說話」
    await tutEventBeats(ev);
  }
  hideToast();
  $("skip-btn").classList.add("invisible");
  state.playing = false;
  setPhase();
}

// ---------- 動作 ----------

/* 選牌是兩步（battle-ui〈玩家操作選牌〉：「對應原作長按選擇的操作」）。
 *
 *   點候選／按 1〜3 ─→ 預覽：那一組畫到主畫面，還沒送出，可以改點別組
 *   在主畫面上按住 ─→ 確定：送出，進結算演出
 *
 * 為什麼要兩步：點一下就送出，等於沒有反悔的餘地。預覽把「看清楚」與「決定」
 * 分開——那一組放大在主畫面上，與對手上一回合的頁並排看，才是原作選牌的樣子。
 *
 * 鍵盤不要求按住：「按住」在鍵盤上既無進度可言，也與鍵盤的重複輸入行為衝突。
 * 焦點落在頁面槽上時 Enter 就是確定，Esc 取消。 */

/* 按住多久才算。只定義在 CSS 的 --hold-ms 一處，JS 讀它——兩邊各寫一份，
   進度條跑完的那一刻與真正送出的那一刻就會對不上。 */
function holdMs() {
  const raw = getComputedStyle(document.documentElement).getPropertyValue("--hold-ms");
  const n = parseFloat(raw);
  return Number.isFinite(n) ? (raw.includes("ms") ? n : n * 1000) : 600;
}

function previewing() { return state.preview && !state.playing; }

function preview(pageIndex, page, el) {
  if (state.playing) return;
  state.preview = { index: pageIndex, page, el };
  // 預覽才是換卡的時機：清掉上一回合留在場上的對手頁（它與正在預覽的這一頁
  // 不屬於同一回合，並排會讀成一次對戰），自己的頁換成正在看的這組。
  renderPageSlot("opp-page", null);
  renderPageSlot("you-page", page
    ? pageFromNumbers([page.left.number, page.right.number], page.atk, page.consecutive)
    : null);
  for (const c of $("hand").querySelectorAll(".cand")) c.classList.toggle("previewing", c === el);
  const slot = $("you-page");
  slot.classList.add("previewing");
  slot.tabIndex = 0;
  holdBadge(slot);
  // preventScroll：窄螢幕上對焦會把畫面捲到那一頁，而候選列就在下面，捲走等於看不到
  slot.focus({ preventScroll: true });
  handLabel(I18n.t("battle.holdToConfirm"));
}

/* 中縫上那顆「長按確定」的圓鈕，照原作（教學2 的中央截圖：見開き中縫、名稱列上方
   一顆深色圓鈕，寫著「長押しで決定」）。

   為什麼是畫在這裡而不是寫進 index.html：renderPageSlot 每次都把頁面槽的內容整個
   重畫，寫死在 HTML 裡的節點會被它清掉。而且它只在預覽時存在——沒有在等你確定的
   時候，畫面上不該有一顆要你按的鈕。

   pointer-events: none（在 CSS 裡）：鈕只是說明，按下去要落在頁面槽上，
   長按的那一整套事件都掛在那裡。 */
/* 中縫那顆鈕縮到這麼小就不要了：兩行字各自還要看得懂，再小只剩一團發亮的圓。 */
const MIN_HOLD_BADGE = 30;

function holdBadge(slot) {
  const b = document.createElement("div");
  b.className = "hold-badge";
  // 兩行，換行由各語言自己決定（文案裡的 \n）——中日英斷在不同的地方。
  b.textContent = I18n.t("battle.holdBadge");
  b.setAttribute("aria-hidden", "true");   // 同一句話選牌區的標題已經唸過了
  slot.appendChild(b);
  /* 鈕心的高度向版面問，不寫成卡高的固定比例。原作的規則是「鈕的下緣停在名稱列上」，
     而名稱列在卡裡的位置會跟著卡寬跑：效果框保證看得到四行，那四行是用 em 算的，
     卡愈小它們佔的比例愈大、插圖愈短。量過——寫死 46% 的話，--cw=230 壓到名字上
     11px，--cw=120 壓到 27px。CSS 裡那個 top 是還沒量到以前的起手值。 */
  const place = () => {
    const banner = slot.querySelector(".card .banner");
    const num = $("atk-you").querySelector(".atk-num");
    if (!banner || !num || !b.isConnected) return;
    const slotTop = slot.getBoundingClientRect().top;
    const top = banner.getBoundingClientRect().top - slotTop;
    /* 這顆鈕能有多大，也向版面問：下緣停在名稱列上，上緣不壓到合計攻擊力的數字，
       中間剩多少就是它的上限。擠一點就縮，縮到字看不懂了才收起來。

       為什麼不是拿 #atk-you 的外框來比：那是連八芒星一起量的，星芒下面那根尖角本來
       就該被鈕蓋住一點，照外框算會提早半顆鈕判定擠不下。而 .atk-num 是一行行框，上下
       各含一截行距，看得見的字沒有那麼低——量過約一成五，不扣掉同樣會過早。

       這一段非有不可，因為卡寬是跟著**視窗高度**走的（--cw 那個 clamp 裡是 100vh）：
       真的開一個瀏覽器視窗，可視高度大多落在 620～730，卡寬只剩 96～144px。
       原本只照卡寬寫死比例，一般筆電上這顆鈕等於從來沒出現過。 */
    const nr = num.getBoundingClientRect();
    const band = top - (nr.bottom - nr.height * 0.15 - slotTop) - 2;
    b.style.removeProperty("--hbd");        // 先還原，才量得到 CSS 原本要給的大小
    if (band < b.offsetWidth) b.style.setProperty("--hbd", `${Math.floor(band)}px`);
    /* 擠不下就不畫：要按住這件事，選牌區標題那一行照樣說得清楚。
       用透明而不是 display: none——還要繼續量它，量不到就再也回不來了。 */
    b.classList.toggle("cramped", band < MIN_HOLD_BADGE);
    b.style.top = `${Math.round(top - b.offsetHeight / 2 - 2)}px`;
  };
  place();
  /* 量一次還不夠：卡圖是現做的 <img>，即使在快取裡，建出來的當下高度仍是 0，而插圖
     與效果框分著卡裡剩下的高度——圖一載進來，名稱列就往下走（量過：--cw=230 時走了
     53px，鈕會停在插圖正中間而不是名稱列上）。盯著插圖的尺寸重算，順便把字型載入
     與改視窗大小一起接住。 */
  const art = slot.querySelector(".card .art");
  if (art && window.ResizeObserver) {
    const ro = new ResizeObserver(place);
    ro.observe(art);
    b.ro = ro;            // 收掉預覽時要停掉，見 clearPreviewUi
  }
}

function clearPreviewUi() {
  holdEnd();
  const slot = $("you-page");
  slot.classList.remove("previewing", "holding");
  slot.removeAttribute("tabindex");
  for (const b of slot.querySelectorAll(".hold-badge")) { if (b.ro) b.ro.disconnect(); b.remove(); }
  for (const c of $("hand").querySelectorAll(".cand")) c.classList.remove("previewing");
}

/* 取消預覽：場上的頁留著（它就是你正在看的那一組），只是不再等你確定。
   焦點送回那一組候選，鍵盤使用者不會掉在沒有焦點的畫面上。 */
function cancelPreview() {
  if (!state.preview) return;
  const el = state.preview.el;
  state.preview = null;
  clearPreviewUi();
  handLabel(I18n.t("battle.pickPrompt"));
  if (el && el.isConnected) el.focus();
}

let holdTimer = null;

/* 選牌區那一行標題。收成一個函式是因為兩步選牌要換三次說法；
   鍵一律在呼叫端寫成字面值，`tests/test_i18n.py` 的「沒人使用的鍵」才掃得到。 */
function handLabel(text) {
  const label = $("hand").querySelector(".handlabel");
  if (label) label.textContent = text;
}

function holdStart() {
  if (!previewing() || holdTimer) return;
  $("you-page").classList.add("holding");
  // 按住的當下才說「鬆開就取消」：那是只有在按著的時候才用得上的一句話，
  // 平時掛在上面只會把「要按住」這件事說得更模糊。
  handLabel(I18n.t("battle.holdRelease"));
  holdTimer = setTimeout(() => { holdTimer = null; commit(); }, holdMs());
}

function holdEnd() {
  if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
  $("you-page").classList.remove("holding");
  if (previewing()) handLabel(I18n.t("battle.holdToConfirm"));
}

async function commit() {
  const chosen = state.preview;
  if (!chosen || state.playing) return;
  const { index: pageIndex, el: pickedEl } = chosen;
  state.preview = null;
  clearPreviewUi();
  setHandBusy(state.room ? I18n.t("online.waitingOpponent")
                         : I18n.t("battle.oppThinking"), pickedEl);
  try {
    if (state.room) {
      /* 連線對戰：事件**不**從這個回應演。同一批事件也會推給房裡每一條連線，
         而去重只有 Online.absorb 一處——兩邊各演一次就會看到兩遍同樣的動畫。
         回應裡的 awaiting_opponent 這裡用不上：還沒結算就沒有事件，選牌區自然停在
         「等對手出牌」。 */
      Online.absorb(await Online.pick(state.room.code, pageIndex));
      return;
    }
    const data = await api(`/api/pick/${state.matchId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page: pageIndex }),
    });
    await playEvents(data.events);
    applySnapshot(data.snapshot);
    if (inTutorial()) await tutPickBeats(data.snapshot);
  } catch (e) {
    logLine(await matchGoneText(e), "dmg");
    if (state.snapshot) renderHand(state.snapshot);
  }
}

// ---------- 卡片詳情（右鍵） ----------

function showCardDetail(c, note) {
  if (!c) return;
  const box = $("detail-img");
  box.classList.toggle("noimg", !c.image);
  // 卡圖載入前／沒有卡圖時的替身
  box.textContent = tx(c.attribute, c.attribute_ja) || tx(c.name, c.name_ja) || c.number;
  box.dataset.number = c.number;
  // 連續開兩張卡的詳情時，先前那張的卡圖可能較慢才載完；認卡號，不讓它蓋到後開的這張
  if (c.image) artWithOverlay(c, (wrap) => {
    if (box.dataset.number !== c.number) return;
    box.textContent = "";
    box.appendChild(wrap);
  }, { showAtk: true });
  $("detail-name").textContent = tx(c.name, c.name_ja, c.number);
  const bits = [`${c.number}`, I18n.t("card.atk", { n: c.atk }), (c.rarity || "").toUpperCase()];
  if (c.attribute_ja) bits.push(tx(c.attribute, c.attribute_ja));
  if (c.color) bits.push(c.color === "red" ? I18n.t("card.red") : I18n.t("card.blue"));
  $("detail-meta").textContent = bits.join(I18n.t("card.metaSep"));
  $("detail-note").textContent = note || "";
  $("detail-note").classList.toggle("hidden", !note);
  // .detail-eff 為 pre-wrap，所以行與行之間補一個換行的文字節點就是換行
  const de = $("detail-eff");
  de.textContent = "";
  const lines = effectLines(c);
  if (!lines.length) {
    de.textContent = I18n.t("card.noEffect");
  } else {
    lines.forEach((line, i) => {
      if (i) de.appendChild(document.createTextNode("\n"));
      for (const node of effectNodes(line)) de.appendChild(node);
    });
  }
  /* 原文那一行也要有圖示：卡圖就在旁邊，兩邊對不起來會比沒有圖示更奇怪。
     切的時候用日文的表（那一行是日文），名稱則仍取當前語言——名稱是給讀的人看的。
     「原文：」這個標籤與效果文一起切：標籤本身不含任何日文數值 token，
     tests/test_stat_icons.py 盯著這件事，哪天改成含的會紅。 */
  const dja = $("detail-ja");
  dja.textContent = "";
  if (c.effect_ja && c.effect_ja !== c.effect) {
    const line = I18n.t("card.original", { text: c.effect_ja });
    for (const node of effectNodes(line, "ja")) dja.appendChild(node);
  }
  $("card-detail").classList.remove("hidden");
}
function hideCardDetail() { $("card-detail").classList.add("hidden"); }

/* ---------- 傷害的計算過程 ---------- */

/* 每一項怎麼唸。推導的項目種類由引擎決定（battle-engine），這裡只負責把它說成人話——
   一個 kind 對一句話，沒有任何計算。引擎沒給的項目這裡不會憑空生出來。

   寫成 switch 而不是 {kind: "dmg.xxx"} 查表，是為了讓每個鍵都是字面量：缺字查帳
   （test_i18n）掃的是 `t("…")`，藏在表格值裡的鍵它看不到，那十幾個鍵就會變成
   「沒人用」而被誤刪——`setStaticKey` 當初就是這麼漏掉的。 */
function dmgLabelText(kind) {
  switch (kind) {
    case "card_atk":    return I18n.t("dmg.cardAtk");
    case "golden":      return I18n.t("dmg.golden");
    case "consecutive": return I18n.t("dmg.consecutive");
    case "page_mod":    return I18n.t("dmg.pageMod");
    case "effect":      return I18n.t("dmg.effect");
    case "crit":        return I18n.t("dmg.crit");
    case "shield":      return I18n.t("dmg.shield");
    case "cap":         return I18n.t("dmg.cap");
    case "clamp0":      return I18n.t("dmg.clamp0");
    case "evaded":      return I18n.t("dmg.evaded");
    default:            return null;
  }
}

/* 運算那一欄。純排版，不做算術：after 是引擎算好的，這裡只說「做了什麼」。 */
function dmgOpText(part) {
  const v = part.value;
  switch (part.op) {
    case "add":        return v < 0 ? `− ${-v}` : `+ ${v}`;
    case "sub":        return `− ${v}`;
    case "mul":        return `× ${v}`;
    case "mulPercent": return `× ${v / 100}`;
    case "set":        return `= ${v}`;
    case "half":       return "÷ 2";
    case "min":        return `≤ ${v}`;
    case "clamp0":     return "≥ 0";
    case "zero":       return "";
    default:           return v === undefined ? "" : String(v);
  }
}

function dmgRow(rows, part) {
  const label = document.createElement("div");
  label.className = "dmg-label";
  // 認不得的項目仍要顯示：引擎加了新種類而這裡還沒跟上時，寧可少一個名字，
  // 不可少一列——少一列會讓逐項相加對不上總數，而那正是這個面板唯一的保證。
  label.appendChild(document.createTextNode(dmgLabelText(part.kind) || part.kind));
  if (part.card) {
    const card = CARDS[part.card];
    if (card) label.appendChild(cardButton(card));
    else { const n = document.createElement("span"); n.textContent = part.card;
            label.appendChild(n); }
  } else if (part.skill) {
    // 包成元素而不是裸文字節點：.dmg-label 是 flex，裸文字不吃 gap，
    // 標籤與能力名會黏成一塊（「對頁加成異質的強大」）
    const sk = document.createElement("span");
    sk.textContent = skillLabelAnySide(part.skill);
    label.appendChild(sk);
  }
  if (part.house_rule) {
    const h = document.createElement("span");
    h.className = "dmg-house";
    h.textContent = I18n.t("dmg.houseRule");
    label.appendChild(h);
  }
  const op = document.createElement("div");
  op.className = "dmg-op";
  op.textContent = dmgOpText(part);
  const after = document.createElement("div");
  after.className = "dmg-after";
  after.textContent = String(part.after);
  rows.append(label, op, after);
}

function showDamageDetail(slot) {
  const rows = $("dmg-rows");
  rows.innerHTML = "";
  $("dmg-title").textContent = I18n.t("dmg.title", { who: sideName(slot.actor) });
  $("dmg-total").textContent = I18n.t("dmg.total", { n: slot.value });
  for (const part of slot.breakdown) dmgRow(rows, part);
  // 結果再講一次：推導長的時候，最後一項的 after 已經卷到看不見了
  const label = document.createElement("div");
  label.className = "dmg-label dmg-row-result";
  label.textContent = I18n.t("dmg.result");
  const op = document.createElement("div");
  op.className = "dmg-op dmg-row-result";
  const after = document.createElement("div");
  after.className = "dmg-after dmg-row-result";
  after.textContent = String(slot.value);
  rows.append(label, op, after);
  $("dmg-detail").classList.remove("hidden");
}

function hideDamageDetail() { $("dmg-detail").classList.add("hidden"); }

/* 規則說明。
 *
 * 內容不在介面文本目錄裡，而是 i18n/rules/<lang>.json 各一份。那兩種東西性質不同：
 * 介面文本是幾百個短句、靠 test_i18n.py 掃鍵的完備性；規則文是十來段長文章，
 * 結構是「章節 → 段落」。混在一起，zh-TW.json 會同時是字典和文章。
 *
 * 放進子目錄而不是叫 rules.<lang>.json：/api/meta 的 _languages() 掃 i18n/*.json 當語言清單，
 * 平放會讓「rules.ja」變成一種可選語言出現在頂列（第一版就是這樣）。glob 不遞迴，
 * 子目錄天然掃不到——讓目錄結構說話，比在掃描處加一條字串規則牢靠。
 *
 * 延後載入：開場就多抓三份長文，而大多數人不會打開規則頁。第一次開啟才抓當前語言那份，
 * 抓過的留著（rulesCache）。
 */
const rulesCache = Object.create(null);

/* 規則文裡的數字一律寫成佔位符，由 /api/meta 的 rule_numbers 填。
   三份譯文不各自打一次數字——十個回合變成十二個的那天，沒有人會記得去改三篇文章。
   填不出來要吵：一個沒被換掉的 {maxRounds} 漏到畫面上是無聲失敗，跟缺鍵同一類。 */
function fillRuleNumbers(text) {
  const nums = META.rule_numbers || {};
  return String(text).replace(/\{(\w+)\}/g, (whole, name) => {
    if (Object.prototype.hasOwnProperty.call(nums, name)) return String(nums[name]);
    // i18n-exempt: 主控台訊息，玩家看不到；這是程式／內容錯誤的回報，不是介面文字
    console.error(`[rules] 規則文用了沒有值的佔位符 {${name}}`);
    return whole;
  });
}

async function loadRules(lang) {
  if (!rulesCache[lang]) rulesCache[lang] = await api(`/i18n/rules/${lang}.json`);
  return rulesCache[lang];
}

/* 圖例逐一走過 StatIcons.KEYS，用的是效果文裡那些圖示的同一條路徑——
   所以必然同形同色，而且介面哪天多一個圖示，圖例自己就會有。
   規則文裡只寫一個 {"icons": true} 說「圖例放這裡」，不列清單。 */
function ruleIconsEl() {
  const box = document.createElement("div");
  box.className = "rules-icons";
  for (const key of StatIcons.KEYS) {
    const name = I18n.t(`icon.name.${key}`);
    const item = document.createElement("span");
    item.className = "rules-icon";
    const svg = StatIcons.statIcon(key, name);
    // 圖例裡名稱就印在旁邊，圖示自己那個 aria-label 會讓朗讀把名稱唸兩遍（HP HP）。
    // 卡面上沒有這個問題——那裡只有圖示，名稱只存在於 aria-label。
    svg.setAttribute("aria-hidden", "true");
    svg.removeAttribute("role");
    svg.removeAttribute("aria-label");
    svg.querySelector("title")?.remove();
    item.appendChild(svg);
    item.appendChild(document.createTextNode(name));
    box.appendChild(item);
  }
  return box;
}


/* ---------- 規則說明裡的圖 ----------
 *
 * 分工：這裡決定「指向哪裡」，i18n/rules/<lang>.json 決定「叫什麼」。位置是版面不是文案，
 * 翻譯檔裡放座標等於要翻譯的人去維護版面。
 *
 * 卡的圖不是另外畫的，是 cardEl() 畫的真卡——跟場上、候選區、牌組編輯器同一個函式、
 * 同一份卡池資料。圖例由 StatIcons.KEYS 生成也是同一個理由：圖跟著實作走，
 * 不會變成「以前長這樣」的考古資料。
 *
 * 對戰畫面沒有這個待遇，它是截圖（見 tools/make_rules_figures.py），會過期。
 * 換來的是它就是玩家等一下會看到的那個畫面，不必自己把方框對應回去。 */

/* 卡面標號掛在 cardEl 的這幾個部位上，順序就是說明文字的順序。
 * 用選擇器而不是座標：cardEl 改了版面標號跟著走，改掉了結構這裡是落空而不是指錯地方。
 *
 * 插圖那一格是 null（＝掛在卡片本身）而不是 ".art"：卡圖是後到的，一到就把 .art 清空
 * （見 artWithOverlay），掛在裡面的標號會跟著被清掉。.art 是卡片裡第一個在流中的元素，
 * 卡片的左上角就是插圖的左上角，掛在外層結果一樣而且不會被洗掉。 */
const RULE_CARD_PARTS = [null, ".banner", ".eff",
                         ".meta .num", ".meta .attr", ".meta .rar"];

// 示範用的那一對頁：第 1 彈第 1 頁，兩張都有效果文，左右成對正是「一頁」的意思。
const RULE_SPREAD = ["01-001L", "01-002R"];
// 卡面示範用 SET 卡：效果文短、兩行（做什麼／何時發動）都看得到，而且同時帶 SET 圖示、
// 數值圖示與綠色的 +10——正是這一節在講的東西。
// 這張還要有屬性：卡面圖解現在也標屬性那一格，拿一張沒屬性的卡來當示範就標不出來
// （前一張 01-018R 正是如此）。它的發動條件讀的是「格鬥」而它自己是「信愛」，
// 剛好順帶說明：卡自己的屬性，與它的條件檢查的屬性，是兩回事。
const RULE_FACE = "01-054R";

/* 對戰畫面截圖上的標號位置（百分比，相對截圖本身）。
 * 截圖由 tools/make_rules_figures.py 以固定的種子與回合數產生，三種語言拍的是同一場——
 * 「換語言不改版面」是這個專案的不變式，所以一組座標三張圖通用。
 * 改種子或回合數就要重新量這一組數字。 */
const RULE_SCREEN_MARKS = [
  [11.6, 27.5],   // 場上雙方開出的頁面（左緣空白處）
  [26.5, 20.0],   // 星芒裡的合計攻擊力
  [2.9, 82.5],    // 你的資訊列（放在資訊列上方的空白處：列上左起就是先攻/後攻徽章）
  [9.5, 46.5],    // 回合數
  [89.5, 25.0],   // 候選的三頁
  [53.5, 85.0],   // 對戰紀錄
];

/* 整段框起來、上色的那一塊。只給真的需要讀者停一下的事用——
 * 目前就一處：会心／回避那組數字是本專案編的，不是原作數值。
 * 這句話原本在開始畫面，但那裡是「選牌組、開始對戰」的地方，一句免責擠在操作中間
 * 既擋路又沒人讀；搬到它真正被需要的地方（規則說明講那些數字的那一章），再框起來。 */
function ruleCalloutEl(lines) {
  const box = document.createElement("aside");
  box.className = "rules-callout";
  for (const line of lines) {
    const para = document.createElement("p");
    para.textContent = fillRuleNumbers(line);
    box.appendChild(para);
  }
  return box;
}

function ruleMark(n) {
  const mark = document.createElement("span");
  mark.className = "fig-mark";
  mark.textContent = n;
  // 標號是給眼睛的索引，內容在下面的編號清單裡；朗讀唸一串孤立的數字只是噪音。
  mark.setAttribute("aria-hidden", "true");
  return mark;
}

/* 編號清單：圖上的 n 對應這裡的第 n 條。沒有 parts 的圖（對頁）就不畫。 */
function ruleFigPartsEl(parts) {
  const ol = document.createElement("ol");
  ol.className = "fig-parts";
  for (const text of parts) {
    const li = document.createElement("li");
    li.textContent = fillRuleNumbers(text);
    ol.appendChild(li);
  }
  return ol;
}

function ruleFigureEl(fig) {
  const el = document.createElement("figure");
  el.className = `rules-fig fig-${fig.kind}`;
  const parts = fig.parts || [];

  if (fig.kind === "spread") {
    const row = document.createElement("div");
    row.className = "fig-cards";
    for (const number of RULE_SPREAD) row.appendChild(cardEl(CARDS[number] || null));
    el.appendChild(row);
  } else if (fig.kind === "cardface") {
    const row = document.createElement("div");
    row.className = "fig-cards";
    const card = cardEl(CARDS[RULE_FACE] || null);
    for (const [i, sel] of RULE_CARD_PARTS.entries()) {
      (sel ? card.querySelector(sel) : card)?.appendChild(ruleMark(i + 1));
    }
    row.appendChild(card);
    el.appendChild(row);
  } else if (fig.kind === "screen") {
    const shot = document.createElement("div");
    shot.className = "fig-shot";
    const img = document.createElement("img");
    img.src = `/img/battle-${I18n.lang()}.webp`;
    img.alt = fig.caption || "";
    img.loading = "lazy";
    shot.appendChild(img);
    for (const [i, [x, y]] of RULE_SCREEN_MARKS.entries()) {
      if (i >= parts.length) break;        // 說明少於標號時寧可不標，不要標一個沒有說明的號
      const mark = ruleMark(i + 1);
      mark.style.left = `${x}%`;
      mark.style.top = `${y}%`;
      shot.appendChild(mark);
    }
    el.appendChild(shot);
  }

  if (parts.length) el.appendChild(ruleFigPartsEl(parts));
  if (fig.caption) {
    const cap = document.createElement("figcaption");
    cap.textContent = fillRuleNumbers(fig.caption);
    el.appendChild(cap);
  }
  return el;
}

function buildRules(doc) {
  $("rules-title").textContent = doc.title;
  const toc = $("rules-toc"), body = $("rules-body");
  toc.setAttribute("aria-label", doc.toc);
  $("rules-close").title = doc.close;
  toc.textContent = "";
  body.textContent = "";
  for (const sec of doc.sections) {
    const item = document.createElement("button");
    item.type = "button";
    item.dataset.section = sec.id;
    item.textContent = sec.title;
    item.onclick = () => scrollToRule(sec.id);
    toc.appendChild(item);

    const el = document.createElement("section");
    el.id = `rules-sec-${sec.id}`;
    const h = document.createElement("h3");
    h.textContent = sec.title;
    el.appendChild(h);
    for (const block of sec.blocks) {
      if (block.p) {
        const para = document.createElement("p");
        para.textContent = fillRuleNumbers(block.p);
        el.appendChild(para);
      } else if (block.ol) {
        const ol = document.createElement("ol");
        for (const line of block.ol) {
          const li = document.createElement("li");
          li.textContent = fillRuleNumbers(line);
          ol.appendChild(li);
        }
        el.appendChild(ol);
      } else if (block.icons) {
        el.appendChild(ruleIconsEl());
      } else if (block.figure) {
        el.appendChild(ruleFigureEl(block.figure));
      } else if (block.callout) {
        el.appendChild(ruleCalloutEl(block.callout));
      }
    }
    body.appendChild(el);
  }
  markRulesToc();
}

/* 目錄標示內文頂端所在的章節。+50 是讓「剛捲到標題上緣」就算進入該章，
   否則標題貼齊頂端的那一瞬間目錄還停在上一章。 */
function markRulesToc() {
  const body = $("rules-body");
  const top = body.getBoundingClientRect().top + 50;
  let current = null;
  for (const item of $("rules-toc").children) {
    const sec = $(`rules-sec-${item.dataset.section}`);
    if (sec && sec.getBoundingClientRect().top <= top) current = item.dataset.section;
  }
  if (!current && $("rules-toc").firstChild) current = $("rules-toc").firstChild.dataset.section;
  for (const item of $("rules-toc").children) {
    item.classList.toggle("current", item.dataset.section === current);
  }
}

function scrollToRule(id) {
  const sec = $(`rules-sec-${id}`), body = $("rules-body");
  if (sec) body.scrollTop += sec.getBoundingClientRect().top - body.getBoundingClientRect().top;
  markRulesToc();
}

function rulesOpen() { return !$("rules").classList.contains("hidden"); }

async function openRules() {
  $("rules").classList.remove("hidden");
  const lang = I18n.lang();
  if (!rulesCache[lang]) $("rules-body").innerHTML =
    `<div class="rules-loading">${I18n.t("common.loading")}</div>`;
  try {
    const doc = await loadRules(lang);
    if (rulesOpen() && I18n.lang() === lang) buildRules(doc);
  } catch (e) {
    $("rules-body").textContent = errText(e);
  }
}

function closeRules() { $("rules").classList.add("hidden"); }

/* 這一局自己用的那副牌（伺服器回的 `your_deck`，格式與 DeckSpec 相同）。

   為什麼要記：來源是隨機時，這是唯一拿得到它的機會——牌組在伺服器上當場組出來、
   用完就沒了。沒有這條路，「隨機組一副」就是一個會把自己的產出丟掉的功能
   （random-deck〈打完之後留得下來〉）。 */
let myDeckThisMatch = null;
let savedThisMatch = false;

function rememberMyDeck(spec) {
  myDeckThisMatch = spec || null;
  savedThisMatch = false;
}

/* 把這一局用的牌組存成一副自訂牌組。

   不限隨機來源：以預設牌組打完也可能想存一份來改，而「只有隨機來的存得下來」
   是一條要額外解釋的規則。對手那副不提供——那不是玩家的牌組，而且受視角過濾管。 */
function saveMyDeck() {
  if (!myDeckThisMatch || savedThisMatch) return;
  const spec = {
    id: newDeckId(),
    // 伺服器不產生任何一種語言的文字，所以生成的牌組沒有名字，由這裡命名
    name: myDeckThisMatch.name || I18n.t("deck.savedName", {
      ch: charName(myDeckThisMatch.character),
    }),
    character: myDeckThisMatch.character,
    skills: myDeckThisMatch.skills || [],
    pages: myDeckThisMatch.pages || [],
  };
  putDeck(spec);
  savedThisMatch = true;
  fillDeckSelects();
  syncSaveDeckBtn();
}

/* ---- 牌組碼 ----

   編解碼只在引擎（design 決策 6）：前端若自己寫一份 JS 版，兩份實作會各自漂移，
   而短碼一旦漂移，**先前發出去的碼就解不回同一副牌**——那種 bug 不會在測試裡出現，
   只會出現在別人貼給你的碼上。所以這裡只負責問伺服器，不負責算。 */

const deckCodeOf = (spec) => api("/api/deck-code", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    name: spec.name || "", character: spec.character,
    skills: spec.skills || [], pages: spec.pages || [],
  }),
}).then((d) => d.code);

const deckOfCode = (code) => api("/api/deck-code/decode", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ code }),
}).then((d) => d.deck);

/* 複製到剪貼簿。`navigator.clipboard` 在非 https 與舊瀏覽器上不存在，而這支程式
   在區網以 http 跑的情形是常態——所以不可用時要退回「把文字選起來讓人自己按」，
   不能只是沉默地失敗。回傳 true＝真的複製進去了。 */
async function copyText(text, field) {
  if (field) {
    field.value = text;
    field.classList.remove("hidden");
    field.focus();
    field.select();
  }
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (e) { /* 使用者拒絕授權或瀏覽器擋下——照樣退回手動複製 */ }
  return false;
}

/* 結算畫面：把這一局的牌組交出去。不要求先存起來——規格已經在手上。 */
async function copyMyDeckCode() {
  const msg = $("deck-code-msg");
  if (!myDeckThisMatch) return;
  msg.className = "hint";
  msg.textContent = I18n.t("result.codeWorking");
  try {
    const code = await deckCodeOf(myDeckThisMatch);
    const copied = await copyText(code, $("deck-code-out"));
    msg.textContent = copied ? I18n.t("result.codeCopied") : I18n.t("result.codeManual");
  } catch (e) {
    msg.className = "hint bad";
    msg.textContent = I18n.t("result.codeFailed", { why: errText(e) });
  }
}

function syncDeckCodeBtn() {
  const btn = $("deck-code-btn");
  btn.classList.toggle("hidden", !myDeckThisMatch || inTutorial());
  $("deck-code-out").classList.add("hidden");
  $("deck-code-msg").textContent = "";
}

function charName(id) {
  const ch = charOf(id);
  return ch ? tx(ch.name, ch.name_ja) : id;
}

/* 按鈕只在「這一局有自己的牌組、而且還沒存過」時可按。存過之後留著但停用並改字——
   消失會讓結果畫面那排按鈕的寬度變動，而且「已存起來」本身就是要說的話。 */
function syncSaveDeckBtn() {
  const btn = $("save-deck-btn");
  const can = !!myDeckThisMatch && !inTutorial();
  btn.classList.toggle("hidden", !can);
  btn.disabled = savedThisMatch;
  // 兩個字面呼叫而不是一個三元運算式：雙向掃描的 setStaticKey 規則只認字面值
  if (savedThisMatch) setStaticKey(btn, "result.deckSaved");
  else setStaticKey(btn, "result.saveDeck");
}

function showResult(snap) {
  const box = $("result").querySelector(".result-box");
  box.className = "result-box " + (snap.draw ? "draw" : snap.you_won ? "win" : "lose");
  $("result-title").textContent = snap.draw ? I18n.t("result.draw")
    : snap.you_won ? I18n.t("result.win") : I18n.t("result.lose");
  /* 比分那一行在單人對局裡寫死了「NPC」。連線對戰的對手是另一個人，名字要是他的
     暱稱——同一句話兩種模板，比在句子裡塞一個會變的詞好讀。 */
  const online = !!state.room;
  $("result-sub").textContent = online
    ? I18n.t("result.scoreOnline", { you: snap.you.hp, opp: snap.opponent.hp,
                                     round: snap.round, name: opponentName() })
    : I18n.t("result.score", { you: snap.you.hp, opp: snap.opponent.hp, round: snap.round });
  // 教學結束時換成自己的兩顆：「再來一局」會照開始畫面選的牌組重開，那不是教學
  const tutorial = inTutorial();
  $("again-btn").classList.toggle("hidden", tutorial || online);
  $("tut-again").classList.toggle("hidden", !tutorial);
  $("tut-home").classList.toggle("hidden", !tutorial);
  if (tutorial) {
    $("tut-again").textContent = tutT().replay || "";
    $("tut-home").textContent = tutT().backHome || "";
  }
  /* 牌桌上打完時多兩顆：同一張桌子可以再來一局，不必重新排隊。朋友房沒有這一步——
     再戰要在同一張桌子上才有意義，房號房打完就是打完了（spec〈結束後的再戰與離開〉），
     所以那邊只剩一顆「離開」，而它的字要跟著換。 */
  const onTable = online && state.room.table !== null;
  $("rematch-btn").classList.toggle("hidden", !onTable);
  $("leavetable-btn").classList.toggle("hidden", !online);
  if (online && onTable) setStaticKey($("leavetable-btn"), "online.leaveTable");
  else if (online) setStaticKey($("leavetable-btn"), "common.back");
  syncSaveDeckBtn();
  syncDeckCodeBtn();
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

/* 已經問到答案的那些，另外記一份同步讀得到的。
   `deckStatus` 的值是 Promise，而「隨機挑一副」要在送出請求的當下（同步）決定
   候選名單，等不了一輪 await。沒記到的一律視為還不知道，照送不漏。 */
const settledDeckStatus = {};

function deckStatusOf(value) {
  if (!deckStatus[value]) {
    deckStatus[value] = computeDeckStatus(value).then((st) => {
      if (st.unknown) delete deckStatus[value];   // 問不到不留快取，下次重試
      else settledDeckStatus[value] = st;
      return st;
    });
  }
  return deckStatus[value];
}

function invalidateDeckStatus(id) {
  delete deckStatus["custom:" + id];
  delete settledDeckStatus["custom:" + id];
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
    name: I18n.t("builder.defaultName", { ch: tx(ch.name, ch.name_ja) }),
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
  closePasteCode();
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
    o.textContent = I18n.t("builder.charOption", {
      name: tx(ch.name, ch.name_ja),
      hp: ch.base_hp,
      partner: tx(ch.partner, ch.partner_ja) || I18n.t("common.dash"),
    });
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
    h.textContent = I18n.t("builder.skillHead", {
      label: side === "mamodo" ? I18n.t("builder.mamodoSkill") : I18n.t("builder.partnerSkill"),
      owner: title || I18n.t("common.dash"),
    });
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
  nm.textContent = tx(sk.name, sk.name_ja);
  body.appendChild(nm);
  // 名字別取 tx：那是全域的卡片文字回退函式，在這裡遮掉它等於把它關掉
  const txt = document.createElement("span");
  txt.className = "bd-skill-text";
  txt.textContent = sk.implemented ? tx(sk.text, sk.text_ja)
    : I18n.t("builder.skillUnimplemented", {
        why: sk.unimplemented || I18n.t("builder.skillUnimplementedNoReason"),
      });
  body.appendChild(txt);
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
    head.innerHTML = `<span>${esc(I18n.t("builder.pageNth", { n: i + 1 }))}</span>`
      + `<span class="bd-round">${esc(I18n.t("builder.drawnInRound", { round: META.draw_rounds[i] }))}</span>`
      + (lock ? `<span class="bd-lock">${lock}</span>` : "");
    slot.appendChild(head);
    const row = document.createElement("div");
    row.className = "bd-pair";
    for (const [k, side] of [[0, "L"], [1, "R"]]) {
      const c = pair[k] ? CARDS[pair[k]] : null;
      const cell = document.createElement("div");
      cell.className = "bd-cell" + (c ? "" : " empty");
      if (c) {
        cell.appendChild(cardEl(c, { mini: true, showAtk: true }));
        const x = document.createElement("button");
        x.className = "bd-clear";
        x.textContent = "✕";
        x.title = I18n.t("builder.clearCard");
        x.onclick = (e) => { e.stopPropagation(); draft.pages[i][k] = null; renderSlots(); runValidate(); };
        cell.appendChild(x);
      } else {
        cell.textContent = side === "L" ? I18n.t("builder.leftSlot") : I18n.t("builder.rightSlot");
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
      foot.textContent = I18n.t("card.atk", { n: l.atk + r.atk + (consecutive ? 2 : 0) })
        + (consecutive ? I18n.t("builder.comboBonus") : "");
      if (l.color !== r.color) foot.textContent += I18n.t("builder.colorMismatch");
      /* 心之力每回合 +1，所以第 r 回合手上大約就是 r 點。門檻比抽到的回合高，
         這一頁抽到時還付不起——組牌時最容易犯、而且規則不會擋的錯。只提醒，不阻止：
         牌組裡的心之力加成可能補得上，那是玩家自己的盤算。 */
      const gate = Math.max(l.heart_gate || 0, r.heart_gate || 0);
      if (gate > META.draw_rounds[i] + heartBoostBefore(i)) {
        const warn = document.createElement("div");
        warn.className = "bd-warn";
        warn.textContent = I18n.t("builder.heartGateWarn",
                                  { gate, round: META.draw_rounds[i] })
          + (heartBoostBefore(i)
             ? I18n.t("builder.heartBoostOnly", { n: heartBoostBefore(i) }) : "");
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
  if (card.side !== (k === 0 ? "L" : "R")) return I18n.t("builder.whySide");
  if (!card.implemented) return I18n.t("builder.whyUnimplemented");
  if (card.exclusive && card.character_ja !== ch.name_ja) {
    return I18n.t("builder.whyExclusive",
                  { character: tx(card.character, card.character_ja) });
  }
  const other = draft.pages[index][1 - k];
  if (other && CARDS[other] && CARDS[other].color !== card.color) return I18n.t("builder.whyColor");
  if (card.page_lock) {
    const want = lockSlot(card.page_lock);
    if (want !== index) {
      return I18n.t("builder.whyLock", { lock: card.page_lock, page: want + 1 });
    }
  }
  if (other && CARDS[other]?.page_lock && CARDS[other].page_lock !== card.page_lock
      && card.page_lock) {
    return I18n.t("builder.whyLockClash", { lock: CARDS[other].page_lock });
  }
  return null;
}

function openPicker(index, k) {
  pickFor = { index, k };
  const lock = slotLock(index);
  $("picker-title").textContent = I18n.t("picker.title", {
    page: index + 1,
    slot: k === 0 ? I18n.t("builder.leftSlot") : I18n.t("builder.rightSlot"),
  }) + I18n.t("picker.drawn", { round: META.draw_rounds[index] })
    + (lock ? I18n.t("picker.lock", { lock }) : "");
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
    item.appendChild(cardEl(c, { mini: true, showAtk: true }));
    const tag = document.createElement("div");
    tag.className = "pick-tag";
    const late = (c.heart_gate || 0) > META.draw_rounds[index] + heartBoostBefore(index);
    tag.textContent = no ? no
      : late ? I18n.t("picker.heartGate", { n: c.heart_gate })
      : (used.has(c.number) ? I18n.t("picker.alreadyIn") : "");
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
  $("picker-why").textContent = shown ? "" : I18n.t("picker.noMatch");
}

/* 編輯器的牌組碼。複製走 draftSpec()，貼上則整個換掉 draft。

   貼錯不得弄壞既有的牌組（deck-code〈貼錯不會弄壞既有的牌組〉）：解碼成功之前
   一個字都不動 draft，失敗就只是在訊息列說一句。 */
async function copyDraftCode() {
  const msg = $("bd-code-msg");
  msg.className = "bd-msg";
  msg.textContent = I18n.t("common.checking");
  try {
    const code = await deckCodeOf(draftSpec());
    const copied = await copyText(code, $("bd-code-in"));
    $("bd-codebar").classList.remove("hidden");
    msg.className = "bd-msg ok";
    msg.textContent = copied ? I18n.t("builder.codeCopied") : I18n.t("builder.codeManual");
  } catch (e) {
    msg.className = "bd-msg bad";
    msg.textContent = I18n.t("builder.codeFailed", { why: errText(e) });
  }
}

function openPasteCode() {
  $("bd-codebar").classList.remove("hidden");
  $("bd-code-in").value = "";
  $("bd-code-in").focus();
  $("bd-code-msg").textContent = "";
}

function closePasteCode() {
  $("bd-codebar").classList.add("hidden");
  $("bd-code-msg").textContent = "";
}

async function applyPastedCode() {
  const msg = $("bd-code-msg");
  const code = $("bd-code-in").value.trim();
  if (!code) return;
  msg.className = "bd-msg";
  msg.textContent = I18n.t("common.checking");
  let spec;
  try {
    spec = await deckOfCode(code);
  } catch (e) {
    msg.className = "bd-msg bad";
    msg.textContent = I18n.t("builder.codeFailed", { why: errText(e) });
    return;
  }
  // 解開了才動 draft。名字留著——碼裡沒有名字，而玩家正在編的這副有名字，
  // 把它清成空白等於替玩家做了他沒要求的事。
  draft.character = spec.character;
  draft.skills = spec.skills || [];
  draft.pages = (spec.pages || []).map((p) => [p[0], p[1]]);
  closePasteCode();
  renderBuilder();
  runValidate();
  $("bd-code-msg").className = "bd-msg ok";
  $("bd-code-msg").textContent = I18n.t("builder.codeApplied");
}

function draftSpec() {
  return {
    name: $("bd-name").value.trim() || I18n.t("builder.untitled"),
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
    msg.textContent = I18n.t("builder.unfilled", { n: empty });
    $("bd-hp").textContent = "";
    $("bd-save").disabled = true;
    $("bd-code").disabled = true;
    return;
  }
  msg.className = "bd-msg";
  msg.textContent = I18n.t("common.checking");
  validateTimer = setTimeout(async () => {
    try {
      const r = await api("/api/deck/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(draftSpec()),
      });
      if (r.ok) {
        msg.className = "bd-msg ok";
        msg.textContent = I18n.t("builder.legal");
        $("bd-hp").textContent = I18n.t("common.hp", { hp: r.hp });
        $("bd-save").disabled = false;
        // 碼編得出來的條件就是牌組合法——伺服器編碼前會再驗一次，所以這裡
        // 照著同一個答案開關，不另外判斷（deck-code〈編不出碼時不留死入口〉）
        $("bd-code").disabled = false;
      } else {
        msg.className = "bd-msg bad";
        msg.textContent = reasonsText(r.errors);
        $("bd-hp").textContent = "";
        $("bd-save").disabled = true;
        $("bd-code").disabled = true;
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
  $("io-code").value = "";
  $("io-code-msg").textContent = "";
  $("deckio").classList.remove("hidden");
}

/* 單副短碼帶進來：解得開就存成一副新的自訂牌組。

   這裡比下面的整批匯入嚴格（deck-management〈匯出與匯入〉）：短碼是定長編碼，
   表達不了沒填完的牌組，所以沒有「半成品要搬家」那種需要照顧的情境，解不開就是
   解不開。嚴格的是伺服器——這裡只是把它的理由照當前語言說出來。 */
async function importDeckCode() {
  const msg = $("io-code-msg");
  const code = $("io-code").value.trim();
  if (!code) return;
  msg.className = "hint";
  msg.textContent = I18n.t("common.checking");
  let spec;
  try {
    spec = await deckOfCode(code);
  } catch (e) {
    msg.className = "hint bad";
    msg.textContent = I18n.t("deckio.codeFailed", { why: errText(e) });
    return;
  }
  // 碼裡沒有名字（design 決策 2），由這裡命名——與「打完存起來」同一條路
  const saved = {
    id: newDeckId(),
    name: I18n.t("deck.savedName", { ch: charName(spec.character) }),
    character: spec.character,
    skills: spec.skills || [],
    pages: spec.pages || [],
  };
  putDeck(saved);
  fillDeckSelects();
  $("io-text").value = JSON.stringify(Object.values(customDecks()), null, 2);
  $("io-code").value = "";
  msg.className = "hint ok";
  msg.textContent = I18n.t("deckio.codeAdded", { name: saved.name });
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
    showImportReport({ fatal: I18n.t("deckio.notJson", { why: e.message }) });
    return;
  }
  if (data === null || typeof data !== "object") {
    showImportReport({ fatal: I18n.t("deckio.notADeck") });
    return;
  }
  const list = Array.isArray(data) ? data : [data];
  if (!list.length) {
    showImportReport({ fatal: I18n.t("deckio.empty") });
    return;
  }

  const existing = customDecks();
  const report = { added: [], existed: [], renumbered: [], rejected: [] };
  let n = 0;
  for (let i = 0; i < list.length; i++) {
    const spec = list[i];
    const where = I18n.t("deckio.nth", { n: i + 1 });
    const shape = DeckImport.checkDeckShape(spec, META);
    if (!shape.ok) {
      report.rejected.push(I18n.t("deckio.rejectLine",
                                  { where, why: reasonText(shape.issue) }));
      continue;
    }
    const incoming = {
      id: typeof spec.id === "string" && spec.id ? spec.id : "",
      name: spec.name || I18n.t("deckio.importedName"),
      character: spec.character,
      skills: spec.skills || [],
      pages: spec.pages,
    };
    const clash = incoming.id && existing[incoming.id];
    if (clash && DeckImport.sameDeckContent(clash, incoming)) {
      /* 備份還原：已經有了，什麼都不必做。名字不同也算同一副（內容才是身分），
         但要講出檔案裡的名字，否則報告會出現兩個一模一樣的名稱、看不出發生什麼事。 */
      report.existed.push(clash.name === incoming.name ? clash.name
        : I18n.t("deckio.alsoCalled", { name: clash.name, incoming: incoming.name }));
      continue;
    }
    let id = incoming.id;
    if (!id || existing[id]) {
      id = newDeckId(n++);
      if (clash) {
        report.renumbered.push(I18n.t("deckio.idClash",
                                      { name: incoming.name, clash: clash.name }));
      }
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
  const names = (list) => list.join(I18n.t("common.listSep"));
  if (added.length) {
    line("ok", I18n.t("deckio.added",
                      { n: added.length, names: names(added.map((d) => d.name)) }));
  }
  if (existed.length) {
    line("", I18n.t("deckio.existed", { n: existed.length, names: names(existed) }));
  }
  for (const r of renumbered) line("", I18n.t("deckio.renumberedLine", { what: r }));
  for (const r of rejected) line("bad", I18n.t("deckio.rejectedLine", { what: r }));
  if (!added.length && !existed.length && !rejected.length) {
    line("bad", I18n.t("deckio.nothingRead"));
  }

  /* 規則上不合法的要點名——它們存進來了，但開不了局。
     合法性要問伺服器，所以這段是非同步補上的。 */
  if (added.length) {
    Promise.all(added.map((d) => deckStatusOf("custom:" + d.id))).then((sts) => {
      const bad = added.filter((d, i) => sts[i] && sts[i].ok === false);
      if (bad.length) {
        line("bad", I18n.t("deckio.illegalAfterImport", {
          n: bad.length, names: names(bad.map((d) => d.name)),
        }));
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

/* 預設牌組的名字在資料裡只有日文（`ブラゴの記憶`），而它的形狀是固定的「某某の記憶」。
   與其另存三份名字，不如拿角色譯名當場組出來：角色名三語都有，組出來的名字就自動
   跟著卡片文本走，不會出現「Brago」配「ブラゴの記憶」那種半套。
   自訂牌組不走這裡——那是玩家自己打的字，照原樣留著。 */
function presetDeckName(d) {
  const ch = d.character ? tx(d.character.name, d.character.name_ja) : "";
  return ch ? I18n.t("deck.presetName", { ch }) : d.name;
}

/* 預設牌組與自訂牌組攤成同一種形狀。value 用牌組選單的值，和 deckStatus 的鍵一致。 */
function allDeckEntries() {
  const presets = (META?.decks || []).map((d) => ({
    value: d.id, id: d.id, preset: true, name: presetDeckName(d),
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
      tag.textContent = I18n.t("decks.presetTag");
      tag.title = I18n.t("decks.presetTagTitle");
      nm.appendChild(tag);
    }
    main.appendChild(nm);
  }
  const meta = document.createElement("div");
  meta.className = "deck-meta";
  const chname = e.ch ? tx(e.ch.name, e.ch.name_ja) : I18n.t("decks.noCharacter");
  meta.innerHTML = `<span>${esc(chname)}</span>`
    + `<span>${esc(I18n.t("decks.pageCount", { n: e.pages }))}</span>`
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
    tag.textContent = I18n.t("side." + side);
    line.appendChild(tag);
    const body = document.createElement("span");
    if (sk) {
      body.innerHTML = `<b>${esc(tx(sk.name, sk.name_ja))}</b>`
        + `${esc(I18n.t("common.gap"))}${esc(tx(sk.text, sk.text_ja))}`;
    } else {
      body.textContent = I18n.t("decks.noSkill");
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
      cell.textContent = I18n.t("decks.cannotVerify");
      cell.className = "deck-status warn";
      cell.title = reasonsText(st.errors);
      return;
    }
    if (st.ok) {
      cell.textContent = I18n.t("common.hp", { hp: st.hp });
      cell.className = "deck-status";
      cell.title = "";
    } else {
      const why = reasonsText(st.errors) || I18n.t("reason.illegal");
      cell.textContent = I18n.t("decks.illegal", { why });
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
    const b = btn(I18n.t("decks.inUse"), "ghost", () => {});
    b.disabled = true;
  } else {
    btn(I18n.t("decks.use"), "primary", () => chooseDeck(e.value), I18n.t("decks.useTitle"));
  }
  btn(e.preset ? I18n.t("decks.copyToEdit") : I18n.t("decks.edit"), "ghost",
      () => editFromList(e));
  btn(I18n.t("decks.copy"), "ghost", () => copyDeck(e.value));

  if (e.preset) return acts;      // 預設牌組不提供改名與刪除
  btn(I18n.t("decks.rename"), "ghost",
      () => { renamingId = e.id; pendingDelete = null; renderDeckList(); });

  const zone = document.createElement("span");
  zone.setAttribute("data-del-zone", "");    // 點這個區域以外的地方＝取消確認
  if (pendingDelete === e.id) {
    const yes = document.createElement("button");
    yes.className = "danger";
    yes.textContent = I18n.t("decks.confirmDelete");
    yes.onclick = () => {
      dropDeck(e.id);
      pendingDelete = null;
      $("dk-msg").textContent = I18n.t("decks.deleted", { name: e.name });
      fillDeckSelects();          // 刪掉的若正被選用，這裡會退回第一副存在的牌組
      renderDeckList();
    };
    const no = document.createElement("button");
    no.className = "ghost";
    no.textContent = I18n.t("common.cancel");
    no.onclick = () => { pendingDelete = null; renderDeckList(); };
    zone.append(yes, no);
  } else {
    const b = document.createElement("button");
    b.className = "ghost";
    b.textContent = I18n.t("decks.delete");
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
  input.setAttribute("aria-label", I18n.t("builder.namePlaceholder"));
  let done = false;
  const save = () => {
    if (done) return;
    done = true;
    const spec = customDecks()[e.id];
    const name = input.value.trim();
    if (spec && name && name !== spec.name) {
      putDeck({ ...spec, name });
      $("dk-msg").textContent = I18n.t("decks.renamed", { name });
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
      if (!spec) throw issueError("custom_deck_missing");
      base = { name: spec.name, character: spec.character,
               skills: spec.skills || [], pages: spec.pages };
    } else {
      const d = await api("/api/deck/" + encodeURIComponent(value));
      base = { name: presetDeckName(d), character: d.character,
               skills: d.skills, pages: d.pages };
    }
    const copy = { id: newDeckId(0), name: I18n.t("decks.copySuffix", { name: base.name }),
                   character: base.character, skills: base.skills, pages: base.pages };
    if (open) { openBuilder(copy, from || "decks"); return; }
    putDeck(copy);
    $(where).textContent = I18n.t("decks.copied", { name: copy.name });
    fillDeckSelects();
    renderDeckList();
  } catch (err) {
    $(where).textContent = I18n.t("decks.copyFailed", { why: errText(err) });
  }
}

// ---------- 教學對局 ----------
/* 教學是疊在一場真對局上的一層：牌組、種子與指定出牌在 /tutorial/script.json，
 * 講解文本在 /i18n/tutorial/<lang>.json，規則權威仍然只有引擎（design 決策 1）。
 *
 * 每一則講解綁一個事件，不綁「第 N 則」。事件串的長度會隨卡片資料改動，綁序號的
 * 腳本會在某天安靜地把「這就是 SET 登錄」指到一次直接傷害上；綁事件的那天會對不上，
 * 而對不上是測得出來的（tests/test_tutorial_match.py）。
 *
 * 文本裡一個數字都沒有：值一律從錨點事件取。唯一自己算的是 R1 那句拆解，算完要跟
 * 伺服器給的合計對上（tutBreakdown）。 */

const TUT_ANCHOR_KEYS = ["kind", "source", "actor", "target", "attacker"];

//: beat 的 at → 要標示的元素 id。"pick" 另外處理（它指的是當下那張候選卡）。
const TUT_SPOTS = {
  "bars": ["opp-bar", "you-bar"],
  "you-bar": ["you-bar"],
  "opp-bar": ["opp-bar"],
  "you-heart": ["heart-you"],
  "you-set": ["set-you"],
  "roundinfo": ["roundinfo"],
  "hand": ["hand"],
  "atk-you": ["atk-you"],
  "atk-opp": ["atk-opp"],
  "atk-both": ["atk-you", "atk-opp"],
  "you-page": ["you-page"],
  "opp-page": ["opp-page"],
};

let TUT = null;         // 腳本本身。不隨語言變，載一次就夠
const tutText = {};     // 語言 → 講解文本
let tut = null;         // 進行中的教學；不在教學中時是 null

const inTutorial = () => tut !== null;
const tutT = () => tutText[I18n.lang()] || {};
/* 這一回合該出哪一組；引導已結束或不在教學中時是 undefined */
const tutPickFor = (round) =>
  (inTutorial() ? TUT.guidedPicks[String(round)] : undefined);
/* 講解正等著玩家按「下一步」：這期間選牌的入口一律不受理，否則一按數字鍵就把
   briefing 跳過去了，而那正是這一回合要教的東西。 */
const tutBlocking = () => inTutorial() && !!tut.current;

async function loadTutorialData(lang) {
  if (!TUT) TUT = await api("/tutorial/script.json");
  if (!tutText[lang]) tutText[lang] = await api(`/i18n/tutorial/${lang}.json`);
}

function tutMatches(beat, ev) {
  if (beat.on !== "event" || beat.round !== ev.round) return false;
  return TUT_ANCHOR_KEYS.every((k) => !(k in beat) || beat[k] === ev[k]);
}

/* 走一條點分隔的取值路徑；純數字的段落當陣列索引（"atks.0"）。 */
function tutDig(obj, path) {
  return path.split(".").reduce(
    (cur, part) => (cur == null ? cur : cur[/^\d+$/.test(part) ? Number(part) : part]), obj);
}

/* R1 那句「這個合計是怎麼來的」。拆解項不在事件裡，所以在這裡算。
 * 注意卡面的 atk 已經含了金色化，原始值沒有送出來——所以講的是「已含 +1」，
 * 不是「3＋5 再各加 1」。最後那一刀是對手魔物能力在開打前扣的（如布拉葛的
 * 「異なる強さ」），以差額呈現：合計是伺服器算的，這裡只負責把它拆開給人看。 */
function tutBreakdown(cand) {
  const nums = META.rule_numbers || {};
  const p = cand.page;
  const consec = p.consecutive ? (nums.consecutiveBonus || 0) : 0;
  const subtotal = p.left.atk + p.right.atk + consec;
  return { a: p.left.atk, b: p.right.atk, golden: nums.goldenAtkBonus || 0,
           consec, subtotal, cut: subtotal - p.atk, total: p.atk };
}

function tutFill(text, beat, src) {
  const vals = { ...(META.rule_numbers || {}), guidedRounds: TUT.guidedRounds };
  const base = beat && beat.on === "event" ? src : src && src.snap;
  for (const [name, path] of Object.entries((beat && beat.values) || {})) {
    vals[name] = tutDig(base, path);
  }
  if (beat && beat.derive === "atkBreakdown" && src.cand) Object.assign(vals, tutBreakdown(src.cand));
  return String(text).replace(/\{(\w+)\}/g, (whole, name) => {
    if (Object.prototype.hasOwnProperty.call(vals, name)) return String(vals[name]);
    // i18n-exempt: 主控台訊息，玩家看不到
    console.error(`[tutorial] 講解用了沒有值的佔位符 {${name}}`);
    return whole;
  });
}

function tutSpotEls(at) {
  if (at === "pick") {
    const el = $("hand").querySelector(".cand.tut-pick");
    return el ? [el] : [];
  }
  return (TUT_SPOTS[at] || []).map((id) => $(id)).filter(Boolean);
}

function tutClearSpot() {
  for (const el of document.querySelectorAll(".coach-spot")) el.classList.remove("coach-spot");
}

const rectOverlap = (a, b) => (
  Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
  Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top))
);

/* 浮層不能蓋住它正在指的東西。三個落點各量一次重疊面積，取不重疊的；都重疊就取最少的。 */
function tutPlace(at) {
  const box = $("coach");
  const targets = tutSpotEls(at).map((el) => el.getBoundingClientRect());
  // 沒有指涉對象的那一則是開場白，擺中間：此時場上還是空的，而擺下面會蓋住自己的資訊列
  if (!targets.length) { box.dataset.zone = "middle"; return; }
  let best = "bottom", least = Infinity;
  for (const zone of ["bottom", "top", "middle"]) {
    box.dataset.zone = zone;
    const r = box.getBoundingClientRect();
    const overlap = targets.reduce((sum, t) => sum + rectOverlap(r, t), 0);
    if (overlap < least) { least = overlap; best = zone; }
    if (overlap === 0) break;
  }
  box.dataset.zone = best;
}

/* 顯示一則講解，等玩家按下一步。回傳的 Promise 在那之前不 resolve——
   演出因此停住，而「跳過」跳的是演出，不是這裡（design 決策 6）。 */
function tutShow(beat, src) {
  return new Promise((resolve) => {
    tut.current = { beat, src };          // 切語言要能原地重畫同一則
    tutRender();
    tut.resolve = () => {
      if (tut) { tut.resolve = null; tut.current = null; }
      tutClearSpot();
      $("coach").classList.add("hidden");
      resolve();
    };
  });
}

function tutRender() {
  if (!inTutorial() || !tut.current) return;
  const { beat, src } = tut.current;
  const text = (tutT().beats || {})[beat.id];
  $("coach-text").textContent = text ? tutFill(text, beat, src) : `\u27e6${beat.id}\u27e7`;
  $("coach-next").textContent = tutT().next || "";
  $("coach-end").textContent = tutT().end || "";
  $("coach").classList.remove("hidden");
  tutClearSpot();
  for (const el of tutSpotEls(beat.at)) el.classList.add("coach-spot");
  tutPlace(beat.at);
}

/* 該回合選牌之前要講的那幾則。引導結束後只剩 handoff 那一則。 */
async function tutPickBeats(snap) {
  if (!inTutorial() || snap.over) return;
  const want = TUT.guidedPicks[String(snap.round)];
  const cand = want === undefined ? null
    : (snap.candidates || []).find((c) => c.index === want) || null;
  for (const beat of TUT.beats) {
    if (beat.on !== "pick" || beat.round !== snap.round || tut.done.has(beat.id)) continue;
    tut.done.add(beat.id);
    if (beat.note) {                      // 不擋操作的提示：講完就擺著，玩家照樣選牌
      const text = (tutT().beats || {})[beat.id];
      if (text) toast(tutFill(text, beat, { snap, cand }), "fx");
      continue;
    }
    await tutShow(beat, { snap, cand });
    if (!inTutorial()) return;            // 期間按了「不用教了」
  }
}

/* 演出到某個事件時要講的那幾則。 */
async function tutEventBeats(ev) {
  if (!inTutorial()) return;
  for (const beat of TUT.beats) {
    if (tut.done.has(beat.id) || !tutMatches(beat, ev)) continue;
    tut.done.add(beat.id);
    await tutShow(beat, ev);
    if (!inTutorial()) return;
  }
  tutNote(ev);
}

/* 引導結束之後，教練只在「教學沒教過、而介面也解釋不了」的事情第一次發生時出聲：
 * 会心與回避。其餘（SET 發動、角色能力、效果被跳過）一般對局本來就會吐浮動提示
 * 與對戰紀錄，再講一次只是噪音。提示自行消失，不擋操作（design 決策 9）。 */
function tutNote(ev) {
  if (!inTutorial() || ev.kind !== "attack") return;
  const key = ev.crit ? "crit" : ev.evaded ? "evaded" : null;
  if (!key || tut.noted.has(key)) return;
  tut.noted.add(key);
  const text = (tutT().notes || {})[key];
  if (text) toast(text, "fx");
}

function tutStop() {
  const resume = tut && tut.resolve;
  tut = null;
  tutClearSpot();
  $("coach").classList.add("hidden");
  if (resume) resume();                   // 解開正在等的那一則，演出才繼續得下去
  if (state.snapshot && !state.playing) renderHand(state.snapshot);  // 解除指定出牌
}

async function startTutorial() {
  $("start-hint").textContent = "";
  try {
    await loadTutorialData(I18n.lang());
    const data = await api("/api/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ deck: TUT.deck, opponent_deck: TUT.opponentDeck, seed: TUT.seed }),
    });
    tut = { done: new Set(), noted: new Set(), resolve: null, current: null, released: false };
    state.matchId = data.match_id;
    bootAtStart = META && META.boot_id;
    state.maxHp = [data.snapshot.you.hp, data.snapshot.opponent.hp];
    clearLog();
    $("start").classList.add("hidden");
    $("battle").classList.remove("hidden");
    $("result").classList.add("hidden");
    state.slots = [null, null, null];
    applySnapshot(data.snapshot, { resetBoard: true });
    // 不 await：第一則講解會停在那裡等玩家按「下一步」，呼叫端不該被綁著
    tutPickBeats(data.snapshot).catch((err) => console.error("[tutorial]", err));
  } catch (e) {
    tut = null;
    $("start-hint").textContent = errText(e);
  }
}

// ---------- 連線對戰 ----------

/* 連線對戰的畫面層。傳輸層在 `frontend/online.js`（design 決策 9）：這裡只管畫面與
   操作，不碰 WebSocket 的生命週期，也不自己去重事件。

   對戰畫面本身整個共用——同一個 #battle、同一套演出、同一份對戰紀錄。真正的差別只有
   四處：出牌送去哪裡（`pick` 的分流）、對手怎麼稱呼（`opponentName`）、哪一側是自己
   （`state.seat`，由快照的 viewer 帶來），以及多出來的那一條連線狀態條。 */

const NICK_KEY = "golden.nick.v1";
const ONLINE_POLL_MS = 4000;      // 牌桌列表與線上人數的輪詢間隔

let onlinePoll = null;            // 大廳的輪詢
let choicePoll = null;            // 等對手決定再戰時的輪詢
let onlineChain = Promise.resolve();   // 推送一則一則演，不讓兩批事件交錯
let onlineTab = "tables";
let tableRows = [];               // 最後一次拿到的牌桌狀態，換語言時重畫用
let onlineCount = 0;
let onDeckBad = false;            // 選中的牌組規則上打不動
let waitFor = null;               // 正在等什麼：{ code, token, table, text, showCode }
let linkState = null;             // null（還沒連）／"open"／"lost"
let waitNote = "";                // 等待畫面上那一行自己的話
let linkNote = "";                // 連線狀態條上那句會自己消失的話
let linkNoteTimer = null;

/* 推送進來的事情排隊處理。

   兩批事件在演出途中重疊的話，盤面會被演成一半的樣子——而且不會報錯，只會「怪怪的」。
   `playEvents` 本來就是一個 await 接一個，所以接成一條鏈就夠了，不必另外做鎖。 */
function queueOnline(fn) {
  onlineChain = onlineChain.then(fn).catch((e) => console.error("[online]", e));
  return onlineChain;
}

const SCREENS = ["start", "online", "waiting", "battle", "builder", "decks"];
function showScreen(id) {
  for (const s of SCREENS) $(s).classList.toggle("hidden", s !== id);
}

/* 動態換掉一個靜態文字的鍵。

   只設 textContent 是不夠的：換語言時 `applyStaticText` 會照 data-t 把它寫回去，
   於是那句話會在切語言之後默默變回另一個意思。兩邊都設才撐得過一次語言切換。 */
function setStaticKey(el, key) {
  if (!el) return;
  el.dataset.t = key;
  el.textContent = I18n.t(key);
}

// ---------- 大廳 ----------

/* 開始畫面上那顆按鈕的字。人數掛在按鈕上，進去之前就看得到現在有沒有人——
   所以它不用 data-t（那條路只會寫死一句話），由這裡維護。 */
function renderOnlineBtn() {
  $("online-btn").textContent = onlineCount > 0
    ? I18n.t("start.onlineWith", { n: onlineCount }) : I18n.t("start.online");
}

function openOnline() {
  $("start-hint").textContent = "";
  $("on-msg").textContent = "";
  syncOnlineDeck();
  $("on-nick").value = localStorage.getItem(NICK_KEY) || "";
  showScreen("online");
  showOnlineTab(onlineTab);
  pollLobby();
  startLobbyPoll();
}

function closeOnline() {
  stopLobbyPoll();
  showScreen("start");
}

/* 牌組清單只有一份（`fillDeckSelects`）。這裡複製 #your-deck 的選項而不是自己再生一次：
   自訂牌組、HP、能力說明全都掛在那些 option 上，生兩次必然有一邊先過時。 */
function syncOnlineDeck() {
  const sel = $("on-deck");
  const keep = sel.value;
  sel.innerHTML = $("your-deck").innerHTML;
  const has = Array.from(sel.options).some((o) => o.value === keep);
  sel.value = has ? keep : $("your-deck").value;
  renderFaces("on-deck", "on-faces");
  syncOnlineNote();
}

/* 選中那副牌組打不打得動。和開始畫面同一條路（`deckStatusOf`），但擋的不是一顆按鈕
   而是三個入口（開房、加入、入座），所以結果記在旗標上，由 `onlineReady` 統一問。 */
function syncOnlineNote() {
  const value = $("on-deck").value;
  const note = $("on-note");
  note.className = "hint deck-note";
  note.textContent = "";
  note.title = "";
  onDeckBad = false;
  if (!value || !value.startsWith("custom:")) return;   // 預設牌組一定合法
  note.textContent = I18n.t("common.checking");
  deckStatusOf(value).then((st) => {
    if ($("on-deck").value !== value) return;           // 期間又換過，這個結果已經過期
    if (st.unknown) {
      note.className = "hint deck-note warn";
      note.textContent = I18n.t("start.cannotVerify");
      return;                                            // 問不到就別擋人，伺服器還會再驗一次
    }
    if (st.ok) { note.textContent = I18n.t("common.hp", { hp: st.hp }); return; }
    const why = reasonsText(st.errors) || I18n.t("reason.illegal");
    note.className = "hint deck-note bad";
    note.textContent = I18n.t("start.deckNotPlayable", { why });
    note.title = why;
    onDeckBad = true;
  });
}

function onlineReady() {
  if (onDeckBad) { $("on-msg").textContent = I18n.t("online.pickDeckFirst"); return false; }
  return true;
}

/* 暱稱順手記起來：連線對戰多半是同一群人一玩好幾局，每次重打一次名字很煩。
   送出去的是去掉前後空白後的值，空的就送 null——伺服器那邊會再清一次控制字元。 */
function nickname() {
  const v = ($("on-nick").value || "").trim();
  localStorage.setItem(NICK_KEY, v);
  return v || null;
}

function showOnlineTab(which) {
  onlineTab = which;
  for (const [id, key] of [["on-tab-tables", "tables"], ["on-tab-code", "code"]]) {
    const on = key === which;
    $(id).classList.toggle("on", on);
    $(id).setAttribute("aria-selected", on ? "true" : "false");
  }
  // off 而不是 hidden：收起來的分頁照樣佔位，否則切換時底下的按鈕會跳（見 .on-panes）
  $("on-tables").classList.toggle("off", which !== "tables");
  $("on-code").classList.toggle("off", which !== "code");
}

function startLobbyPoll() {
  stopLobbyPoll();
  onlinePoll = setInterval(pollLobby, ONLINE_POLL_MS);
}
function stopLobbyPoll() {
  if (onlinePoll) { clearInterval(onlinePoll); onlinePoll = null; }
}

/* 牌桌與線上人數都是看板：問不到就讓它停在上一次的樣子。這裡不報錯——大廳每隔幾秒
   就問一次，一次失敗跳一行紅字只會讓人以為壞了。 */
async function pollLobby() {
  try {
    const [t, o] = await Promise.all([Online.tables(), Online.online()]);
    renderTables(t.tables || []);
    onlineCount = o.count || 0;
    renderOnlineCount();
    renderOnlineBtn();
  } catch (e) {
    console.warn("[online] lobby", e);
  }
}

function renderOnlineCount() {
  $("online-count").textContent = onlineCount > 0
    ? I18n.t("online.count", { n: onlineCount }) : I18n.t("online.countNone");
}

function renderTables(list) {
  tableRows = list;
  const box = $("table-list");
  box.innerHTML = "";
  for (const t of list) box.appendChild(tableRowEl(t));
}

/* 一列牌桌。暱稱是別人輸入的，所以整列都走 textContent，一個 innerHTML 都不用
   （design 決策 8：暱稱當敵意資料）。 */
function tableRowEl(t) {
  const nick = (i) => (t.nicknames || [])[i] || I18n.t("online.someone");
  const row = document.createElement("div");
  row.className = "tablerow " + t.status;
  row.dataset.table = t.table;

  const name = document.createElement("span");
  name.className = "tnum";
  name.textContent = I18n.t("online.tableName", { n: t.table });

  const what = document.createElement("span");
  what.className = "twho";
  if (t.status === "waiting") {
    what.textContent = I18n.t("online.tableWaiting",
                              { who: nick(0), sec: t.waiting_seconds ?? 0 });
  } else if (t.status === "playing") {
    what.textContent = I18n.t("online.tablePlaying", { a: nick(0), b: nick(1) });
  } else if (t.status === "choosing") {
    what.textContent = I18n.t("online.tableChoosing");
  } else {
    what.textContent = I18n.t("online.tableEmpty");
  }

  const btn = document.createElement("button");
  btn.type = "button";
  if (t.status === "empty" || t.status === "waiting") {
    btn.className = "primary";
    btn.textContent = t.status === "empty"
      ? I18n.t("online.sit") : I18n.t("online.sitOpposite");
    btn.onclick = () => sitDown(t.table, t.status);
  } else {
    btn.className = "ghost";
    btn.textContent = I18n.t("online.tableFull");
    btn.disabled = true;
  }

  row.append(name, what, btn);
  return row;
}

/* 入座。`expect` 送的是**按下去的那一刻畫面上寫著什麼**——兩個人幾乎同時點同一張空桌
   時，後到的那個該收到「這桌被佔走了」，而不是莫名其妙變成加入者（spec〈入座〉）。
   被拒絕時立刻重問一次：畫面上那個「空桌」已經是舊的，讓它馬上變成真正的狀態。 */
async function sitDown(number, expect) {
  if (!onlineReady()) return;
  $("on-msg").textContent = "";
  try {
    const data = await Online.sit(number, {
      ...deckBody($("on-deck").value), nickname: nickname(), expect,
    });
    enterRoom({
      code: data.code, token: data.token, table: number, seat: data.seat, deck: data.your_deck,
      status: data.status, snapshot: data.snapshot,
      text: I18n.t("online.waitingTable", { n: number }),
    });
  } catch (e) {
    $("on-msg").textContent = errText(e);
    pollLobby();
  }
}

async function createRoom() {
  if (!onlineReady()) return;
  $("on-msg").textContent = "";
  try {
    const data = await Online.createRoom({
      ...deckBody($("on-deck").value), nickname: nickname(),
    });
    enterRoom({
      code: data.code, token: data.token, table: null, seat: 0, deck: data.your_deck,
      status: data.status, snapshot: null,
      text: I18n.t("online.waitingHost"), showCode: true,
    });
  } catch (e) {
    $("on-msg").textContent = errText(e);
  }
}

async function joinByCode() {
  if (!onlineReady()) return;
  const code = ($("on-join-code").value || "").trim().toUpperCase();
  if (!code) { $("on-msg").textContent = I18n.t("online.needCode"); return; }
  $("on-msg").textContent = "";
  try {
    const data = await Online.joinRoom(code, {
      ...deckBody($("on-deck").value), nickname: nickname(),
    });
    enterRoom({
      code: data.code, token: data.token, table: null, seat: 1, deck: data.your_deck,
      status: data.status, snapshot: data.snapshot,
    });
  } catch (e) {
    $("on-msg").textContent = errText(e);
  }
}

// ---------- 房間 ----------

/* 進一間房的唯一入口：開房、加入、入座、再戰換房，四條路都走這裡。

   先連線再看狀態：已經開局的話（加入者、兩邊都再戰）直接進對戰畫面，否則停在等待畫面
   等推送把人帶進去。暱稱另外問一次房間資訊——那是資訊列上要寫的字。 */
function enterRoom({ code, token, table, seat, status, snapshot, text, deck,
                    showCode = false }) {
  stopLobbyPoll();
  rememberMyDeck(deck);
  state.room = { code, token, table, seat, nicknames: [], unresponsive: [false, false], status };
  state.seat = seat;
  waitFor = { code, token, table, text: text || "", showCode };
  linkState = null;
  waitNote = "";
  setLinkNote("");
  Online.connect({ code, token, seat, nextSeq: 1, handlers: ONLINE_HANDLERS });
  if (status === "playing" && snapshot) openOnlineBattle(snapshot);
  else showWaiting();
  refreshRoomInfo();
}

const inOnlineBattle = () => !!state.room && !$("battle").classList.contains("hidden");

function openOnlineBattle(snap) {
  if (!snap || !state.room) return;
  waitFor = null;
  stopLobbyPoll();
  // playEvents 用 matchId 判斷「還在同一局」。連線對戰沒有 match_id，房號就是那個身分：
  // 換房（再戰）或離開時它會變，正在演的那一段才停得下來。
  state.matchId = "room:" + state.room.code;
  state.maxHp = [snap.you.hp, snap.opponent.hp];
  state.slots = [null, null, null];
  state.skip = false;
  clearLog();
  resetResultButtons();
  $("result").classList.add("hidden");
  showScreen("battle");
  applySnapshot(snap, { resetBoard: true });
  renderLink();
}

function showWaiting() {
  $("wait-what").textContent = waitFor ? waitFor.text : "";
  const showCode = !!(waitFor && waitFor.showCode);
  $("wait-code").classList.toggle("hidden", !showCode);
  $("wait-code-text").textContent = showCode ? waitFor.code : "";
  showScreen("waiting");
  renderWaitMsg();
}

/* 等待畫面上的那一行。連線狀態排在自己的話前面：等對手的時候，「還沒連上」和
   「在等人」看起來一模一樣——都是什麼都沒發生——所以連線這件事得說出來。 */
function renderWaitMsg() {
  if ($("waiting").classList.contains("hidden")) return;
  if (linkState === "lost") { $("wait-msg").textContent = I18n.t("online.linkLost"); return; }
  if (linkState !== "open") { $("wait-msg").textContent = I18n.t("online.connecting"); return; }
  $("wait-msg").textContent = waitNote;
}

/* 暱稱與「沒有回應」只有這個端點報。開局時問一次，之後由推送維護——
   暱稱在一間房裡不會變，所以不必輪詢。 */
async function refreshRoomInfo() {
  const room = state.room;
  if (!room) return;
  try {
    const info = await Online.roomInfo(room.code);
    if (state.room !== room) return;      // 期間換過房間了，這份資訊屬於上一間
    room.nicknames = info.nicknames || [];
    room.unresponsive = info.unresponsive || [false, false];
    room.status = info.status;
    room.table = info.table;
    if (state.board) renderBars();        // 資訊列上寫的就是暱稱
    renderLink();
  } catch (e) {
    console.warn("[online] room info", e);   // 問不到就先用預設稱呼，不值得擋住開局
  }
}

// ---------- 連線狀態條 ----------

function setLinkNote(text, ms = 0) {
  if (linkNoteTimer) { clearTimeout(linkNoteTimer); linkNoteTimer = null; }
  linkNote = text;
  if (text && ms) {
    linkNoteTimer = setTimeout(() => { linkNoteTimer = null; linkNote = ""; renderLink(); }, ms);
  }
}

/* 連線狀態條。它是 position: fixed 的——版面每一塊區域都是固定高度，長在版面裡會把
   寬螢幕的對戰紀錄擠到重新開始滾動（style.css 的 .linkbar 註解記過這個坑）。

   三件事共用這一條：連線斷了、對手沒有回應、以及一句會自己消失的話（連上了、再等等）。
   優先序就是這個順序——斷線的時候「對手沒有回應」沒有意義，那是我自己看不到而已。 */
function renderLink() {
  const bar = $("link");
  if (!inOnlineBattle()) { bar.classList.add("hidden"); return; }
  const text = $("link-text");
  const btns = $("link-btns");
  const quiet = !!(state.room.unresponsive || [])[1 - state.seat]
    && state.room.status === "playing";

  if (linkState === "lost") {
    text.textContent = I18n.t("online.linkLost");
    btns.classList.add("hidden");
  } else if (quiet) {
    text.textContent = I18n.t("online.opponentQuiet");
    btns.classList.remove("hidden");
  } else if (linkNote) {
    text.textContent = linkNote;
    btns.classList.add("hidden");
  } else {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
}

/* 對手沒有回應時的兩個選擇。判定本身不判負——判負只在還在的那一方主動選擇結束時
   發生（spec〈對手沒有回應〉），所以這兩顆按鈕是唯一的觸發點。 */
async function absentChoice(action) {
  if (!state.room) return;
  try {
    await Online.absent(state.room.code, action);
    if (action === "keep_waiting") setLinkNote(I18n.t("online.keptWaiting"), 3000);
  } catch (e) {
    setLinkNote(errText(e), 4000);
  }
  renderLink();
}

// ---------- 推送 ----------

const ONLINE_HANDLERS = {
  onLink: (what) => {
    if (what === "lost") { linkState = "lost"; setLinkNote(""); }
    else if (linkState === "lost") { linkState = "open"; setLinkNote(I18n.t("online.linkBack"), 2500); }
    else linkState = "open";
    renderLink();
    renderWaitMsg();
  },

  onWelcome: (msg) => queueOnline(async () => {
    if (!state.room) return;
    state.room.status = msg.status;
    if (msg.status === "playing" && msg.snapshot) {
      // 已經在打了：這是重連（或換房之後連上新的那一間）。畫面開著就只補快照，
      // 重開一次會把對戰紀錄清掉——那是玩家唯一能回頭看的東西。
      if (!inOnlineBattle()) openOnlineBattle(msg.snapshot);
      else if (!state.playing) applySnapshot(msg.snapshot);
    }
    refreshRoomInfo();
  }),

  // 對手加入了。等的人正盯著等待畫面，他不會自己重新整理——只能從這裡把他帶進對戰。
  onStart: (msg) => queueOnline(async () => {
    if (!state.room) return;
    state.room.status = msg.status;
    await refreshRoomInfo();
    openOnlineBattle(msg.snapshot);
  }),

  onUpdate: ({ events, snapshot, status }) => queueOnline(async () => {
    if (!state.room) return;
    if (status) state.room.status = status;
    if (events && events.length) await playEvents(events);
    if (snapshot) applySnapshot(snapshot);
    renderLink();
  }),

  // 對手出手了，還沒結算。自己還沒出牌的話，這是「在等的是你」。
  onOpponentPicked: ({ snapshot }) => queueOnline(async () => {
    if (!state.room || state.playing) return;
    if (snapshot) applySnapshot(snapshot);
  }),

  onRoom: (msg) => queueOnline(async () => {
    if (!state.room) return;
    state.room.status = msg.status;
    state.room.unresponsive = msg.unresponsive || [false, false];
    renderLink();
  }),

  onMoved: (msg) => queueOnline(async () => moveToNewRoom(msg)),

  onClosed: (msg) => queueOnline(async () => roomClosed(msg)),

  onWarn: (e) => console.warn("[online]", e),
};

/* 牌桌再戰：同一張桌子開了**新的**一間房，房號與 token 都換了（design 決策 5）。
   舊房間的連線是唯一知道新房號的地方——所以這則推送不能漏接，漏了就只剩一個人在等。 */
function moveToNewRoom(msg) {
  stopChoicePoll();
  resetResultButtons();
  $("result").classList.add("hidden");
  enterRoom({
    code: msg.code, token: msg.token, table: msg.table, seat: msg.seat,
    status: "waiting", snapshot: null,
    text: I18n.t("online.waitingTable", { n: msg.table }),
  });
  waitNote = I18n.t("online.newRound");
  renderWaitMsg();
}

/* 房間沒了。牌桌上多半是對手選了離開（或沒選又不在），朋友房則是建房者關掉了它。
   沒有什麼好等的，退回大廳並把理由寫在那裡——留在原畫面只會讓人對著一間不存在的房
   按按鈕。 */
function roomClosed(msg) {
  /* 伺服器要關機了（換版、重啟）。退回大廳沒有意義——大廳第一件事就是去問牌桌，而那個
     伺服器正在消失。回開始畫面，並且說清楚是伺服器重啟，不是對手離開或自己的網路壞了。 */
  if (msg && msg.reason === "server_restart") {
    leaveOnline({ back: "start", note: I18n.t("online.serverRestarted") });
    return;
  }
  const onTable = !!state.room && state.room.table !== null;
  const why = (msg && msg.reason === "room_gone" && onTable)
    ? I18n.t("online.opponentLeftTable") : I18n.t("online.roomClosed");
  leaveOnline({ back: "online", note: why });
}

// ---------- 結算之後 ----------

function resetResultButtons() {
  $("rematch-btn").classList.add("hidden");
  $("leavetable-btn").classList.add("hidden");
  $("result-wait").classList.add("hidden");
  $("result-wait").textContent = "";
}

/* 牌桌的「選太久算離開」只在有人來看的時候才補算（`tables.refresh` 不開背景任務），
   所以先按下再戰的那一方得自己去看——否則兩個人會一起等一件沒有人會觸發的事。 */
function startChoicePoll() {
  stopChoicePoll();
  choicePoll = setInterval(() => { Online.tables().catch(() => {}); }, ONLINE_POLL_MS);
}
function stopChoicePoll() {
  if (choicePoll) { clearInterval(choicePoll); choicePoll = null; }
}

async function chooseAfterMatch(action) {
  const room = state.room;
  if (!room || room.table === null) return;
  try {
    await Online.choose(room.table, action, room.token);
  } catch (e) {
    $("result-wait").textContent = errText(e);
    $("result-wait").classList.remove("hidden");
    return;
  }
  if (action === "leave") { leaveOnline({ back: "online" }); return; }
  // 再戰已經記下了。對手也按了的話「moved」會立刻到，不然就在這裡等。
  $("rematch-btn").classList.add("hidden");
  $("leavetable-btn").classList.add("hidden");
  $("result-wait").textContent = I18n.t("online.waitingChoice");
  $("result-wait").classList.remove("hidden");
  startChoicePoll();
}

// ---------- 離開 ----------

/* 離開連線對戰。

   對局中離開就是棄權（spec〈棄權〉），所以要先告訴伺服器再斷線——只把 WebSocket 關掉
   的話，對手得一路等到「沒有回應」判定才知道發生了什麼事。等待中離開則不算棄權：
   那一局根本還沒開始（任務 5.7），走的是關房／離座那條路，由呼叫端負責。 */
async function leaveOnline({ forfeit = false, back = "start", note = "" } = {}) {
  const room = state.room;
  if (forfeit && room && room.status === "playing") {
    try { await Online.forfeit(room.code); } catch (e) { console.warn("[online] forfeit", e); }
  }
  Online.stop();
  stopChoicePoll();
  state.room = null;
  state.seat = 0;
  state.matchId = null;
  waitFor = null;
  linkState = null;
  setLinkNote("");
  $("link").classList.add("hidden");
  resetResultButtons();
  if (back === "online") {
    openOnline();
    $("on-msg").textContent = note;
    return;
  }
  goHome();
}

/* 等待中不等了。開桌者離座要讓牌桌立刻空出來，朋友房則是把房間關掉——
   兩者都不是棄權，對手也還不存在。 */
async function cancelWaiting({ back = "online" } = {}) {
  const w = waitFor;
  if (!w) { leaveOnline({ back }); return; }
  try {
    if (w.table !== null) await Online.leaveTable(w.table, w.token);
    else await Online.closeRoom(w.code, w.token);
  } catch (e) {
    waitNote = errText(e);                    // 關不掉也還是要放人走，房間會自己過期
    renderWaitMsg();
  }
  leaveOnline({ back });
}

async function copyRoomCode() {
  const code = $("wait-code-text").textContent;
  try {
    await navigator.clipboard.writeText(code);
    waitNote = I18n.t("online.copied");
    renderWaitMsg();
  } catch (e) {
    // 沒有剪貼簿權限（http、或使用者拒絕）：房號本來就看得見，幫他選起來就好
    const r = document.createRange();
    r.selectNodeContents($("wait-code-text"));
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
  }
}

// ---------- 綁定 ----------

$("start-btn").onclick = startMatch;
$("tutorial-btn").onclick = startTutorial;
$("coach-next").onclick = () => { if (tut && tut.resolve) tut.resolve(); };
/* 「不用教了」：收掉教練、解除指定出牌，但這一局繼續打。整個離開走左上角字標。 */
$("coach-end").onclick = () => { const note = tutT().done; tutStop(); if (note) toast(note, "fx"); };
$("tut-again").onclick = () => { $("result").classList.add("hidden"); startTutorial(); };
$("tut-home").onclick = () => goHome();
/* 跳過＝「動畫我看過了」：連跳號一起停掉，數字直接到位。
   不只是設旗標——正在跑的那一格最長還要等 110ms 才會讀到它。 */
$("skip-btn").onclick = () => { state.skip = true; syncDisplay({ instant: true }); };

/* 主畫面上那一頁的「按住確定」。
 *
 * 用 pointer events 而不是 mousedown + touchstart：後者在觸控裝置上兩套都會觸發，
 * 得自己去重。pointerleave／pointercancel 都算放開——手指滑出那一頁就不是在按它了。 */
(() => {
  const slot = $("you-page");
  slot.addEventListener("pointerdown", (e) => {
    if (!previewing()) return;
    /* 擋選取現在有兩層：style.css 的全域 user-select: none 是主力，這一行是另一層。
       留著不是多餘——preventDefault 同時還擋掉別的預設行為，而下面 contextmenu 那段
       是 2027-01-01 回報「確定與詳情同時發生」修出來的，拿掉換不到什麼。 */
    e.preventDefault();
    slot.focus({ preventScroll: true });   // preventDefault 擋掉了預設的對焦，自己補
    holdStart();
  });
  for (const ev of ["pointerup", "pointercancel", "pointerleave"]) {
    slot.addEventListener(ev, holdEnd);
  }
  /* 這一頁上的長按屬於「確定」，不開卡片詳情：觸控裝置上長按通常就是 contextmenu，
     兩個手勢會撞在一起。用捕獲階段攔下來，否則卡片自己掛的 oncontextmenu
     先跑完才輪到這裡。

     觸控裝置上**不限**預覽期間。按住確定是 600ms（--hold-ms），而行動瀏覽器的長按
     選單差不多同時送達——常常是 commit() 跑完之後才到，那時 previewing() 已經是
     false，只看它就會漏掉，於是「確定」與「跳出詳情」同時發生，詳情還蓋在結算演出
     上面（使用者 2027-01-01 回報）。

     滑鼠那邊維持原樣：右鍵不是長按，不會跟確定撞在一起，場上那頁照樣右鍵得開。
     手機上這也不會讓卡片詳情變得不可達——同一組卡就在下方的候選列裡，長按那邊照樣開。 */
  slot.addEventListener("contextmenu", (e) => {
    if (!previewing() && !COARSE.matches) return;
    e.preventDefault();
    e.stopPropagation();
  }, true);
  /* 鍵盤不必按住：Enter／空白＝確定。 */
  slot.addEventListener("keydown", (e) => {
    if (!previewing()) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); commit(); }
  });
})();
$("save-deck-btn").onclick = saveMyDeck;
$("deck-code-btn").onclick = copyMyDeckCode;
$("bd-code").onclick = copyDraftCode;
$("bd-paste").onclick = openPasteCode;
$("bd-code-apply").onclick = applyPastedCode;
$("bd-code-cancel").onclick = closePasteCode;
$("again-btn").onclick = () => {
  $("result").classList.add("hidden");
  $("battle").classList.add("hidden");
  $("start").classList.remove("hidden");
  clearLog();
};
$("detail-close").onclick = hideCardDetail;

// 連線對戰
$("online-btn").onclick = openOnline;
$("on-back").onclick = closeOnline;
$("on-deck").onchange = () => { renderFaces("on-deck", "on-faces"); syncOnlineNote(); };
$("on-tab-tables").onclick = () => showOnlineTab("tables");
$("on-tab-code").onclick = () => showOnlineTab("code");
$("on-create").onclick = createRoom;
$("on-join").onclick = joinByCode;
// 房號是用手打的，大小寫無所謂——字母表裡本來就沒有小寫
$("on-join-code").oninput = () => {
  $("on-join-code").value = $("on-join-code").value.toUpperCase();
};
$("on-join-code").onkeydown = (e) => { if (e.key === "Enter") joinByCode(); };
$("wait-copy").onclick = copyRoomCode;
$("wait-cancel").onclick = () => cancelWaiting();
$("link-end").onclick = () => absentChoice("end");
$("link-wait").onclick = () => absentChoice("keep_waiting");
$("rematch-btn").onclick = () => chooseAfterMatch("rematch");
$("leavetable-btn").onclick = () => {
  if (state.room && state.room.table !== null) { chooseAfterMatch("leave"); return; }
  leaveOnline({ back: "start" });   // 朋友房：打完就是打完了，回開始畫面
};

/* 左上角標題＝回開始畫面。對戰還沒分出勝負時先問一次——誤點一下就丟掉整局，
   而重新開始是不可逆的（對局狀態只存在伺服器的記憶體裡，沒有「繼續上一局」）。 */
$("brand").onclick = () => {
  const inPlay = !$("battle").classList.contains("hidden") && !state.snapshot?.over;
  if (inPlay) { askLeave(); return; }
  // 等待對手時離開不是棄權，是關掉房間／離開牌桌——不先告訴伺服器的話，那張桌子會
  // 一直寫著「有人在等」，等到寬限時間到了才空出來（spec〈等待對手時離開不算棄權〉）。
  if (!$("waiting").classList.contains("hidden")) { cancelWaiting({ back: "start" }); return; }
  if (state.room) { leaveOnline(); return; }
  goHome();
};
$("brand-no").onclick = () => $("brand-confirm").classList.add("hidden");
$("brand-yes").onclick = () => {
  $("brand-confirm").classList.add("hidden");
  if (state.room) { leaveOnline({ forfeit: true }); return; }
  goHome();
};

/* 離開的問法。連線對戰裡離開就是棄權——這一局直接算輸，而且對手那邊會立刻結束；
   單人對戰只是丟掉一局還沒存起來的進度。代價不同，問法就不該是同一句
   （任務 5.7）。 */
function askLeave() {
  const what = $("brand-confirm").querySelector("[data-t]");
  if (state.room) setStaticKey(what, "online.leaveConfirm");
  else setStaticKey(what, "battle.leaveConfirm");
  $("brand-confirm").classList.remove("hidden");
}

function goHome() {
  const resume = tut && tut.resolve;
  /* 連線對戰的收尾在 leaveOnline（它會先棄權再斷線）。這裡只兜底：goHome 還有別的
     呼叫端（教學的「回開始畫面」），而一條還連著的 WebSocket 會在開始畫面上繼續
     收推送、繼續改盤面。 */
  if (state.room) { Online.stop(); state.room = null; state.seat = 0; }
  stopLobbyPoll();
  stopChoicePoll();
  $("online").classList.add("hidden");
  $("waiting").classList.add("hidden");
  $("link").classList.add("hidden");
  resetResultButtons();
  tut = null;
  tutClearSpot();
  $("coach").classList.add("hidden");
  state.matchId = null;
  state.playing = false;
  setPhase();
  state.skip = false;
  hideCardDetail();
  hideToast();
  $("picker").classList.add("hidden");
  $("deckio").classList.add("hidden");
  $("result").classList.add("hidden");
  $("battle").classList.add("hidden");
  $("builder").classList.add("hidden");
  $("decks").classList.add("hidden");
  clearLog();
  $("start").classList.remove("hidden");
  fillDeckSelects();
  if (resume) resume();   // 演出若正停在某一則講解上，放它走到 matchId 變了的那個 break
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
$("your-deck").onchange = () => { syncEditBtn(); syncStartBtn(); syncDeckFaces(); };
$("ai-deck").onchange = syncDeckFaces;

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
  $("bd-msg").textContent = I18n.t("builder.saved");
  fillDeckSelects();
  $("your-deck").value = "custom:" + spec.id;
};
$("io-close").onclick = () => $("deckio").classList.add("hidden");
$("io-import").onclick = importDecks;
$("io-code-add").onclick = importDeckCode;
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
$("dmg-close").onclick = hideDamageDetail;
$("dmg-detail").onclick = (e) => { if (e.target === $("dmg-detail")) hideDamageDetail(); };
$("menu-btn").onclick = toggleMenu;
/* 點選單以外的任何地方就收起來。選單是浮在版面上的，忘了關會擋住右上角那一塊。 */
document.addEventListener("click", (e) => {
  if (!e.target.closest?.("#topright") && !e.target.closest?.("#menu-btn")) closeMenu();
});
$("log-close").onclick = closeLog;
$("logwrap").onclick = (e) => { if (e.target === $("logwrap")) closeLog(); };
$("rules-btn").onclick = openRules;
$("rules-top").onclick = openRules;
$("rules-close").onclick = closeRules;
$("rules").onclick = (e) => { if (e.target === $("rules")) closeRules(); };
$("rules-body").addEventListener("scroll", markRulesToc);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    hideCardDetail();
    hideDamageDetail();
    closeRules();
    closeLog();
    closeMenu();
    $("picker").classList.add("hidden");
    $("deckio").classList.add("hidden");
    cancelPreview();      // 預覽中按 Esc＝我再想想，場上的頁留著
    return;
  }
  if (state.playing || tutBlocking()) return;
  const snap = state.snapshot;
  if (!snap || !snap.awaiting_you) return;
  const n = parseInt(e.key, 10);
  const cand = n >= 1 ? state.slotted[n - 1] : null;   // 數字鍵對應「視覺槽位」而非伺服器順序
  const el = $("hand").querySelector(`.cand[data-slot="${n - 1}"]`);
  if (cand && !(el && el.classList.contains("tut-locked"))) preview(cand.index, cand.page, el);
});
loadMeta().catch((e) => { $("start-hint").textContent = errText(e); });
