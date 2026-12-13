"use strict";

const $ = (id) => document.getElementById(id);
const api = (path, opts) => fetch(path, opts).then(async (r) => {
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
});

let state = { matchId: null, snapshot: null, maxHp: [1, 1] };

// ---------- 開始畫面 ----------

async function loadMeta() {
  const meta = await api("/api/meta");
  $("version").textContent = "v: " + meta.version;
  for (const sel of [$("your-deck"), $("ai-deck")]) {
    sel.innerHTML = "";
    for (const d of meta.decks) {
      const o = document.createElement("option");
      o.value = d.id;
      o.textContent = `${d.name}（${d.pages}頁 / HP${d.hp}）`;
      sel.appendChild(o);
    }
  }
  if (meta.decks.length > 1) $("ai-deck").selectedIndex = 1;
  if (!meta.assets_installed) {
    $("start-hint").textContent = "（卡圖尚未安裝，將以卡面文字呈現）";
  }
}

async function startMatch() {
  $("start-hint").textContent = "";
  try {
    const data = await api("/api/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ deck: $("your-deck").value, opponent_deck: $("ai-deck").value }),
    });
    state.matchId = data.match_id;
    applySnapshot(data.snapshot, []);
    state.maxHp = [data.snapshot.you.hp, data.snapshot.opponent.hp];
    $("start").classList.add("hidden");
    $("battle").classList.remove("hidden");
    $("result").classList.add("hidden");
  } catch (e) {
    $("start-hint").textContent = "開局失敗：" + e.message;
  }
}

// ---------- 卡片渲染 ----------

function cardEl(c) {
  const el = document.createElement("div");
  el.className = `card ${c.rarity} ${c.color}`;
  const art = document.createElement("div");
  art.className = "art";
  if (c.image) {
    const img = new Image();
    img.onload = () => { art.style.backgroundImage = `url(${c.image})`; art.textContent = ""; };
    img.onerror = () => {};
    img.src = c.image;
  }
  art.textContent = c.attribute || "";
  el.innerHTML = `<div class="atk">${c.atk}</div>`;
  el.appendChild(art);
  const banner = document.createElement("div");
  banner.className = "banner";
  banner.textContent = c.name;
  el.appendChild(banner);
  const eff = document.createElement("div");
  eff.className = "eff";
  eff.textContent = c.effect || "";
  el.appendChild(eff);
  const meta = document.createElement("div");
  meta.className = "meta";
  meta.innerHTML = `<span>${c.number}</span><span>${c.rarity.toUpperCase()}</span>`;
  el.appendChild(meta);
  return el;
}

function pageEl(page) {
  const wrap = document.createElement("div");
  wrap.style.display = "flex";
  wrap.style.gap = "6px";
  if (!page) {
    wrap.innerHTML = `<div class="card c"><div class="eff">（無頁面）</div></div>`;
    return wrap;
  }
  wrap.appendChild(cardEl(page.left));
  wrap.appendChild(cardEl(page.right));
  return wrap;
}

// ---------- 玩家資訊列 ----------

function hpBar(side, p, maxHp) {
  const pct = Math.max(0, Math.min(100, (p.hp / maxHp) * 100));
  return `<div class="pname">${p.name}</div>
    <div class="hpwrap">
      <div class="hpbar"><div class="hpfill" style="width:${pct}%"></div></div>
      <div class="hpnum">HP ${p.hp} / ${maxHp}</div>
    </div>
    <span class="stat heart">心 ${p.heart}</span>
    ${p.shield ? `<span class="stat shield">盾 ${p.shield}</span>` : ""}
    ${p.has_set ? `<span class="stat set">SET</span>` : ""}`;
}

function firstTag(snap, idx) {
  const isFirst = snap.first === idx;
  return `<span class="firsttag ${isFirst ? "first" : "second"}">${isFirst ? "先攻" : "後攻"}</span>`;
}

// ---------- 套用快照 ----------

function applySnapshot(snap, events) {
  state.snapshot = snap;
  const oppBar = $("opp-bar");
  const youBar = $("you-bar");
  oppBar.innerHTML = hpBar("opp", snap.opponent, state.maxHp[1] || snap.opponent.hp) + firstTag(snap, snap.opponent.index);
  youBar.innerHTML = hpBar("you", snap.you, state.maxHp[0] || snap.you.hp) + firstTag(snap, snap.you.index);

  $("roundinfo").textContent = `第 ${snap.round} / ${snap.max_rounds} 回合`;
  const oppSlot = $("opp-page"); oppSlot.innerHTML = ""; oppSlot.appendChild(pageEl(snap.opponent.current_page));
  const youSlot = $("you-page"); youSlot.innerHTML = ""; youSlot.appendChild(pageEl(snap.you.current_page));

  renderHand(snap);
  if (events && events.length) renderLog(events);

  if (snap.over) showResult(snap);
}

function renderHand(snap) {
  const hand = $("hand");
  hand.innerHTML = "";
  if (!snap.awaiting_you) {
    hand.innerHTML = `<span class="hint">結算中…</span>`;
    return;
  }
  for (const cand of snap.candidates) {
    const c = document.createElement("div");
    c.className = "cand";
    c.appendChild(cardEl(cand.page.left));
    c.appendChild(cardEl(cand.page.right));
    c.onclick = () => pick(cand.index);
    hand.appendChild(c);
  }
}

// ---------- 事件日誌 ----------

function describe(ev) {
  const who = (i) => (i === state.snapshot.you.index ? "你" : "AI");
  switch (ev.kind) {
    case "round_start": return `── 第 ${ev.round} 回合開始（${who(ev.first)}先攻）`;
    case "reveal": return `雙方開牌`;
    case "effect_applied": return `${ev.source}：效果發動`;
    case "effect_skipped": return null;
    case "set_registered": return { cls: "set", t: `${ev.source}：登錄 SET` };
    case "set_fired": return { cls: "set", t: `${ev.source}：SET 發動！` };
    case "attack": return { cls: "dmg", t: `${who(ev.attacker)} 攻擊 ${ev.damage}（盾擋 ${ev.shield}）` };
    case "direct_damage": return { cls: "dmg", t: `${who(ev.target)} 受到直接傷害 ${ev.value}` };
    case "heal": return { cls: "heal", t: `${who(ev.target)} 回復 ${ev.value}` };
    case "luck": return `幸運判定：${ev.lucky ? "幸運" : "不幸"}`;
    case "game_over": return ev.draw ? "平手！" : `${who(ev.winner)} 獲勝！`;
    default: return null;
  }
}

function renderLog(events) {
  const log = $("log");
  for (const ev of events) {
    const d = describe(ev);
    if (!d) continue;
    const line = document.createElement("div");
    if (typeof d === "string") { line.textContent = d; }
    else { line.textContent = d.t; line.classList.add(d.cls); }
    log.appendChild(line);
  }
  log.scrollTop = log.scrollHeight;
}

// ---------- 動作 ----------

async function pick(pageIndex) {
  $("hand").innerHTML = `<span class="hint">結算中…</span>`;
  try {
    const data = await api(`/api/pick/${state.matchId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page: pageIndex }),
    });
    applySnapshot(data.snapshot, data.events);
  } catch (e) {
    renderLog([{ kind: "custom" }]);
    $("log").insertAdjacentHTML("beforeend", `<div class="dmg">錯誤：${e.message}</div>`);
    renderHand(state.snapshot);
  }
}

function showResult(snap) {
  const box = $("result").querySelector(".result-box");
  box.className = "result-box " + (snap.draw ? "draw" : snap.you_won ? "win" : "lose");
  $("result-title").textContent = snap.draw ? "平手" : snap.you_won ? "勝利！" : "敗北…";
  $("result-sub").textContent = `你 HP ${snap.you.hp}　/　AI HP ${snap.opponent.hp}（第 ${snap.round} 回合）`;
  $("result").classList.remove("hidden");
}

// ---------- 綁定 ----------

$("start-btn").onclick = startMatch;
$("again-btn").onclick = () => {
  $("result").classList.add("hidden");
  $("battle").classList.add("hidden");
  $("start").classList.remove("hidden");
  $("log").innerHTML = "";
};
loadMeta().catch((e) => { $("start-hint").textContent = "載入失敗：" + e.message; });
