/* 連線對戰的傳輸層。

   `app.js` 已經 2862 行，而連線對戰要加的東西——WebSocket 的生命週期、重連與序號、
   補齊缺口——自成一塊，跟畫面沒有關係（add-online-play design 決策 9）。這個檔不碰
   DOM，也不知道對戰畫面長什麼樣子：它只把「伺服器說了什麼」翻成幾個回呼。

   指令走 HTTP POST，推送走 WebSocket。token 走標頭（HTTP）與連上後的第一個訊息
   （WebSocket），兩條路都不經過 URL——URL 會進通道的存取記錄、進瀏覽器歷史。

   事件依序號去重。同一則事件可能從兩條路到達：自己出牌的 HTTP 回應，以及推送給房裡
   每一條連線的那一份。伺服器刻意不去判斷「哪一條連線是剛剛出手的那個人」——那種判斷
   要在每個呼叫點做一次，而那正是漏推的來源。去重放在這裡，一個地方。 */

const Online = (() => {
  // 重連的退避。最後一格會一直沿用——人可能把筆電闔上一小時再打開。
  const BACKOFF_MS = [400, 800, 1600, 3200, 6400, 10000];

  let sock = null;
  let session = null;     // { code, token, seat, nextSeq, handlers }
  let wanted = false;     // 我們還想連著嗎（主動離開時為 false，才不會一直重連）
  let tries = 0;
  let timer = null;

  const H = (name, ...args) => {
    const fn = session && session.handlers && session.handlers[name];
    if (fn) fn(...args);
  };

  function wsUrl(code) {
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    return `${scheme}//${location.host}/api/room/${encodeURIComponent(code)}/ws`;
  }

  /** 房間的 HTTP 指令。帶 token 的標頭由這裡統一補上，呼叫端不必記得。 */
  async function call(path, { method = "POST", body, token } = {}) {
    const headers = { "Content-Type": "application/json" };
    const t = token || (session && session.token);
    if (t) headers["X-Room-Token"] = t;
    const r = await fetch(path, {
      method, headers, cache: "no-cache",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const err = new Error(data && data.detail ? data.detail.code : `HTTP ${r.status}`);
      err.issue = data && data.detail;
      err.status = r.status;
      throw err;
    }
    return data;
  }

  /** 把一批事件交給 app，先丟掉已經演過的。 */
  function feed(events, snapshot, status) {
    const fresh = (events || []).filter((e) => e.seq >= session.nextSeq);
    if (fresh.length) session.nextSeq = fresh[fresh.length - 1].seq + 1;
    H("onUpdate", { events: fresh, snapshot, status });
  }

  /** 重連之後把斷線期間漏掉的事件補回來。

      補的是「我知道的下一個序號」到伺服器現在為止。走的是 events?since=N 這條獨立的
      路，而不是請推送重送一次——兩條路共用同一個視角過濾，各走各的才驗得出一致。 */
  async function catchUp(nextSeqFromServer) {
    if (!session || nextSeqFromServer <= session.nextSeq) return;
    try {
      const data = await call(
        `/api/room/${encodeURIComponent(session.code)}/events?since=${session.nextSeq - 1}`,
        { method: "GET" });
      feed(data.events, null, data.status);
    } catch (e) {
      // 補不回來就讓畫面停在 welcome 給的快照上：快照是落定狀態，少演幾段動畫不影響
      // 可以繼續打。這比卡在「正在補」好。
      H("onWarn", e);
    }
  }

  /** 把一個 HTTP 回應裡的事件交給同一個去重出口。

      自己出牌的回應與推給房裡每一條連線的那一份帶著同一批事件。呼叫端把回應丟進來，
      去重照樣只有這一處——`feed` 認序號，重複的那一份自然被濾掉。 */
  function absorb(data) {
    if (!session || !data) return;
    feed(data.events, data.snapshot, data.status);
  }

  function scheduleReconnect() {
    if (!wanted || timer) return;
    const wait = BACKOFF_MS[Math.min(tries, BACKOFF_MS.length - 1)];
    tries += 1;
    timer = setTimeout(() => { timer = null; open(); }, wait);
  }

  function open() {
    if (!wanted || !session) return;
    let ws;
    try {
      ws = new WebSocket(wsUrl(session.code));
    } catch (e) {
      scheduleReconnect();
      return;
    }
    sock = ws;

    ws.onopen = () => { ws.send(JSON.stringify({ token: session.token })); };

    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      switch (msg.type) {
        case "welcome":
          tries = 0;
          session.seat = msg.seat;
          H("onLink", "open");
          H("onWelcome", msg);
          catchUp(msg.next_seq);
          break;
        case "update":
          feed(msg.events, msg.snapshot, msg.status);
          break;
        case "start":
          H("onStart", msg);
          break;
        case "opponent_picked":
          H("onOpponentPicked", msg);
          break;
        case "room":
          H("onRoom", msg);
          break;
        case "moved":
          // 牌桌再戰：同一張桌子開了新的一間房，身分也換了。
          H("onMoved", msg);
          break;
        case "closed":
          wanted = false;
          H("onClosed", msg);
          break;
        case "ping":
          break;   // 心跳，只是讓中介知道這條連線還活著
        default:
          break;
      }
    };

    ws.onclose = () => {
      if (sock === ws) sock = null;
      if (!wanted) return;
      H("onLink", "lost");
      scheduleReconnect();
    };

    ws.onerror = () => { try { ws.close(); } catch (e) { /* onclose 會接手 */ } };
  }

  /** 連上一間房。`nextSeq` 讓換房（再戰）之後從頭算起。 */
  function connect({ code, token, seat = null, nextSeq = 1, handlers = {} }) {
    stop();
    session = { code, token, seat, nextSeq, handlers };
    wanted = true;
    tries = 0;
    open();
  }

  /** 主動離開。之後不再重連——重連是為了「連線斷了但人還在」，不是為了追回已經走掉的人。 */
  function stop() {
    wanted = false;
    if (timer) { clearTimeout(timer); timer = null; }
    if (sock) { try { sock.close(); } catch (e) { /* 已經關了 */ } sock = null; }
    session = null;
  }

  const here = () => session;

  return {
    connect, stop, call, here, absorb,
    // 房間
    createRoom: (body) => call("/api/room", { body }),
    joinRoom: (code, body) => call(`/api/room/${encodeURIComponent(code)}/join`, { body }),
    roomInfo: (code) => call(`/api/room/${encodeURIComponent(code)}`, { method: "GET" }),
    pick: (code, page) => call(`/api/room/${encodeURIComponent(code)}/pick`, { body: { page } }),
    forfeit: (code) => call(`/api/room/${encodeURIComponent(code)}/forfeit`, { body: {} }),
    absent: (code, action) => call(`/api/room/${encodeURIComponent(code)}/absent`,
                                   { body: { action } }),
    closeRoom: (code, token) => call(`/api/room/${encodeURIComponent(code)}/close`,
                                     { body: {}, token }),
    // 牌桌
    tables: () => call("/api/tables", { method: "GET" }),
    sit: (n, body) => call(`/api/tables/${n}/sit`, { body }),
    leaveTable: (n, token) => call(`/api/tables/${n}/leave`, { body: {}, token }),
    choose: (n, action, token) => call(`/api/tables/${n}/choose`,
                                       { body: { action }, token }),
    // 人數
    online: () => call("/api/online", { method: "GET" }),
  };
})();
