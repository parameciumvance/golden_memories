"""對戰畫面截圖：自動開一場、打幾回合、拍下畫面。UI 改動的驗收用。

為什麼需要這個：卡牌對戰的版面是疊出來的——合計攻擊力的星芒疊在見開き交界、卡面自己的
攻擊力疊在卡圖角落、卡圖又被裁過。這些東西會不會互相蓋掉，只有看畫面才知道；
2026-12-19 照原作教學圖調版面時，光是「星芒蓋住卡號」就來回修了三次。

用法：
    .venv/bin/python tools/shot.py out.png              # 1440x1000，打 1 回合
    .venv/bin/python tools/shot.py out.png w=430 h=932  # 手機尺寸
    .venv/bin/python tools/shot.py out.png rounds=3 pick=1 deck=tio opp=wonrei
    .venv/bin/python tools/shot.py out.png 'probe=JSON.stringify(...)'   # 量版面，印出求值結果
    .venv/bin/python tools/shot.py out.png 'before=...'                  # 拍照前先跑一段（開彈窗等）
    .venv/bin/python tools/shot.py out.png start=0 'before=...'          # 不開局，拍開始畫面／牌組編輯器
    .venv/bin/python tools/shot.py out.png lang=ja                       # 釘住介面語言（不釘則跟瀏覽器，headless 是英文）
    .venv/bin/python tools/shot.py out.png seed=7 rounds=2               # 釘住種子，兩次才拍得到同一場

前置（都不需要 root）：
  1. 瀏覽器：`~/.cache/ms-playwright/.../chrome-headless-shell`（Playwright 裝過就有）。
     沒有的話在別處裝一份，或把 GOLDEN_CHROME 指到任何 Chrome/Chromium——一般的 Chrome
     也可以（一律帶 --headless=new）。CI 就是指到 runner 預裝的 google-chrome。
  2. 它缺的系統函式庫（libnss3／libnspr4／libasound2）本機沒裝，但不必 sudo：
         mkdir -p /tmp/chromelibs && cd /tmp/chromelibs
         apt-get download libnss3 libnspr4 libasound2t64
         for d in *.deb; do dpkg-deb -x "$d" root/; done
     然後把 GOLDEN_CHROME_LIBS 指到 `/tmp/chromelibs/root/usr/lib/x86_64-linux-gnu`。
  3. 中日文字型：容器沒有的話整頁會是方框。WSL 可直接借 Windows 的：
         cp /mnt/c/Windows/Fonts/msjh.ttc ~/.local/share/fonts/ && fc-cache -f
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import urllib.request

import websockets   # uvicorn 的相依，venv 裡本來就有

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHROME = pathlib.Path(os.environ.get("GOLDEN_CHROME") or (
    pathlib.Path.home() /
    ".cache/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-linux64/chrome-headless-shell"))
LIBS = os.environ.get("GOLDEN_CHROME_LIBS", "")
# 這一輪的後端埠與 DevTools 埠。不是常數：每次 open_app() 現抓（見 _free_ports），
# 只在它的 with 區塊裡有意義。
APP_PORT, CDP_PORT = 0, 0
# 前端記住語言的那個 localStorage 鍵（frontend/app.js 的 LANG_KEY）。
LANG_KEY = "golden.lang.v1"


def _free_ports(n: int) -> list[int]:
    """現抓 n 個互不相同的空閒本機埠。

    為什麼不寫死埠號：`pytest -n auto --dist loadfile` 會同時跑二十幾個測試檔，固定的一組
    埠必然互撞；開發機上也長期有別的 uvicorn 佔著號。先把 n 個 socket 都開好再一起關掉，
    抓到的號碼才不會自己跟自己重複。

    作業系統不保證關掉之後沒有別人搶走，但從取號到啟動只有毫秒，而且兩端都在本機。
    真的被搶走時 `wait_http` 會判定服務沒起來並丟 BrowserUnavailable——會停、不會默默
    量到別人的東西。
    """
    socks = []
    try:
        for _ in range(n):
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            socks.append(s)
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


def wait_http(url: str, timeout: float = 25, proc: subprocess.Popen | None = None) -> bool:
    """等某個本機服務起來。`proc` 一死就不再等——缺系統函式庫的 Chrome 是**立刻**死的，
    傻等 25 秒只是把「這台機器跑不了瀏覽器」拖成半分鐘（tests/ 會因此略過得很慢）。"""
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return True
        except Exception:
            if proc is not None and proc.poll() is not None:
                return False
            time.sleep(0.25)
    return False


class BrowserUnavailable(RuntimeError):
    """瀏覽器（或它缺的系統函式庫）在這台機器上沒準備好。

    與其他錯誤分開是為了讓 tests/ 分得出「環境沒裝」與「版面壞了」——前者該略過，
    後者該紅。CLI 那邊照樣印成一行人話，見 main()。
    """


class CDP:
    """DevTools 協定的最小客戶端：夠拍照與點按鈕，不值得為此裝 playwright。"""

    def __init__(self, ws):
        self.ws, self.n = ws, 0

    async def send(self, method: str, **params):
        self.n += 1
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def js(self, expr: str):
        r = await self.send("Runtime.evaluate", expression=expr, awaitPromise=True,
                            returnByValue=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(f"頁面擲出例外：{r['exceptionDetails'].get('text')}\n{expr[:120]}")
        return r["result"].get("value")


@contextlib.asynccontextmanager
async def another_tab(W: int = 1440, H: int = 1000, lang: str | None = None):
    """在同一個瀏覽器、同一台後端上再開一個分頁，交出第二個 CDP。

    連線對戰要兩個客戶端：一個分頁驗不出「推送有沒有到對手那邊」，而那正是整個連線
    對戰最容易壞的地方——自己這邊永遠看得到自己的動作，漏推只有對手會發現。

    必須在 `open_app` 的 with 區塊裡用：後端與瀏覽器都是它起的。
    """
    req = urllib.request.Request(f"http://localhost:{CDP_PORT}/json/new?about:blank", method="PUT")
    info = json.load(urllib.request.urlopen(req))
    async with websockets.connect(info["webSocketDebuggerUrl"],
                                  max_size=64 * 1024 * 1024) as ws:
        c = CDP(ws)
        await c.send("Page.enable")
        await c.send("Runtime.enable")
        await c.send("Emulation.setDeviceMetricsOverride", width=W, height=H,
                     deviceScaleFactor=1, mobile=False)
        if lang:
            await c.send("Page.addScriptToEvaluateOnNewDocument",
                         source=f"localStorage.setItem({json.dumps(LANG_KEY)}, "
                                f"{json.dumps(lang)});")
        await c.send("Page.navigate", url=f"http://localhost:{APP_PORT}/")
        await asyncio.sleep(1.6)
        try:
            yield c
        finally:
            with contextlib.suppress(Exception):
                urllib.request.urlopen(
                    f"http://localhost:{CDP_PORT}/json/close/{info['id']}").read()


@contextlib.asynccontextmanager
async def open_app(W: int = 1440, H: int = 1000, lang: str | None = None,
                   seed: int | None = None, before_load: str = ""):
    """起後端與瀏覽器、把頁面載好，交出一個 CDP。離開時一定收掉兩個行程。

    抽出來是為了讓 tests/ 也用得上同一條路徑（add-trilingual-ui 任務 8.1 的三語版面探測）：
    測試自己再寫一份啟動流程，量到的就不是這支工具量的那個畫面了。
    """
    if not CHROME.exists():
        raise BrowserUnavailable(
            f"找不到瀏覽器：{CHROME}（見本檔開頭的前置說明，或設 GOLDEN_CHROME）")

    global APP_PORT, CDP_PORT
    APP_PORT, CDP_PORT = _free_ports(2)
    # 後端用跑這支程式的那個直譯器起，不寫死 .venv：CI 是 pip 直接裝進 runner 的 Python，
    # 根本沒有 .venv。開發機上 sys.executable 就是 .venv/bin/python，行為不變。
    app = subprocess.Popen([sys.executable, "-m", "uvicorn", "golden.api.app:app",
                            "--port", str(APP_PORT), "--log-level", "error"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env = {**os.environ, **({"LD_LIBRARY_PATH": LIBS} if LIBS else {})}
    chrome = subprocess.Popen([str(CHROME), f"--remote-debugging-port={CDP_PORT}", "--no-sandbox",
                               # chrome-headless-shell 無論如何都是無頭的，所以少這個參數
                               # 在本機看不出來；一般的 Chrome 少了它會去開視窗，在沒有 X 的
                               # CI runner 上當場死掉。兩種 binary 共用同一組參數——分支判斷
                               # 等於「開發機跑的是另一組參數」，那正是要消滅的東西
                               # （chrome-headless-shell 收到它會忽略）。
                               "--headless=new",
                               "--disable-gpu", "--hide-scrollbars", f"--window-size={W},{H}",
                               # 背景分頁的計時器不要被節流。連線對戰要兩個分頁對著同一台
                               # 伺服器，而其中一個必然在背景——被節流的話，大廳輪詢與重連
                               # 退避會慢到讓測試看起來像壞了（見 another_tab）。
                               "--disable-background-timer-throttling",
                               "--disable-backgrounding-occluded-windows",
                               "--disable-renderer-backgrounding",
                               "about:blank"],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_http(f"http://localhost:{APP_PORT}/api/meta", proc=app):
            raise BrowserUnavailable("後端沒起來")
        if not wait_http(f"http://localhost:{CDP_PORT}/json/version", proc=chrome):
            raise BrowserUnavailable("瀏覽器沒起來（多半是缺系統函式庫，見本檔開頭，"
                                     "或設 GOLDEN_CHROME_LIBS）")
        tabs = json.load(urllib.request.urlopen(f"http://localhost:{CDP_PORT}/json/list"))
        ws_url = [t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"]
        async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
            c = CDP(ws)
            await c.send("Page.enable")
            await c.send("Runtime.enable")
            await c.send("Emulation.setDeviceMetricsOverride", width=W, height=H,
                         deviceScaleFactor=1, mobile=False)
            # lang=<code>：把介面語言釘住。不釘的話語言取決於瀏覽器的 navigator.languages
            # （headless 是英文），兩次截圖就會因語言不同而無法比對——
            # 而「換語言不改版面」正是要用截圖來驗的事（add-trilingual-ui 任務 8.1）。
            if lang:
                await c.send("Page.addScriptToEvaluateOnNewDocument",
                             source=f"localStorage.setItem({json.dumps(LANG_KEY)}, "
                                    f"{json.dumps(lang)});")
            # seed=<n>：釘住亂數種子，讓兩次截圖拍到同一場對戰。
            # 不釘的話 /api/new 每次都 secrets.randbelow(2**31)，連先後攻都不一樣——
            # 實測同條件兩次就差 6453 個像素，任何「畫面有沒有變」的比對都是假的。
            # 作法是包一層 fetch 而不是讓前端讀某個測試旗標：產品程式不該認得測試。
            if seed is not None:
                await c.send("Page.addScriptToEvaluateOnNewDocument", source=f"""
                    (() => {{
                      const real = window.fetch;
                      window.fetch = (input, init) => {{
                        const url = typeof input === "string" ? input : input?.url || "";
                        if (url.includes("/api/new") && init?.body) {{
                          try {{
                            const b = JSON.parse(init.body);
                            b.seed = {int(seed)};
                            init = {{ ...init, body: JSON.stringify(b) }};
                          }} catch (e) {{ /* 不是 JSON 就別碰 */ }}
                        }}
                        return real(input, init);
                      }};
                    }})();
                """)
            # before_load=<js>：在頁面載入**之前**跑。三份文本目錄在 loadMeta() 裡一次全載，
            # 所以要動它們（任務 8.1 的過長英文變異）只能趁 app.js 還沒跑的時候包 fetch——
            # 等到頁面載完再包就太遲了，那時目錄已經在記憶體裡。
            if before_load:
                await c.send("Page.addScriptToEvaluateOnNewDocument", source=before_load)
            await c.send("Page.navigate", url=f"http://localhost:{APP_PORT}/")
            await asyncio.sleep(1.6)
            yield c
    finally:
        for proc in (chrome, app):
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


# 選牌是兩步的：點候選只是把那一組畫到主畫面上預覽，要在主畫面的見開き上按住
# 才算確定（polish-battle-staging）。驅動程式一律走鍵盤那條路——長按得派一串
# pointer 事件再等滿 --hold-ms，而 Enter 進的是同一個 commit()。
# commit 先把候選列設為 busy，等 API 回來才會設 state.playing。同步檢查後者會誤判送出失敗。
CONFIRM_JS = ('(() => { document.getElementById("you-page").dispatchEvent('
              'new KeyboardEvent("keydown", {key: "Enter", bubbles: true}));'
              ' return !!document.querySelector("#hand.busy"); })()')


async def confirm_pick(c, settle: float = 0.2):
    """把預覽中的那一組送出去；點完候選要再呼叫它，這一回合才真的打出去。

    settle 是點候選與確定之間的空檔：preview() 要重畫主畫面那一頁，派得太急會在
    還沒進入預覽狀態時就按下 Enter，而 keydown 的處理常式會直接忽略它。
    """
    if settle:
        await asyncio.sleep(settle)
    return await c.js(CONFIRM_JS)


async def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    out = pathlib.Path(sys.argv[1])
    a = dict(x.split("=", 1) for x in sys.argv[2:] if "=" in x)
    W, H = int(a.get("w", 1440)), int(a.get("h", 1000))
    rounds, pick = int(a.get("rounds", 1)), int(a.get("pick", 0))
    async with open_app(W, H, a.get("lang"),
                        int(a["seed"]) if "seed" in a else None) as c:
        for key, sel in (("deck", "your-deck"), ("opp", "ai-deck")):
            if key in a:
                await c.js(f"(() => {{ const s = document.getElementById('{sel}');"
                           f" s.value = {json.dumps(a[key])}; return s.value; }})()")
        # start=0：不開局，停在開始畫面——拍牌組編輯器之類的非對戰畫面用，
        # 配 before=<js> 把畫面切過去。
        start = a.get("start", "1") != "0"
        if start:
            await c.js("document.getElementById('start-btn').click(); 0")
            await asyncio.sleep(1.4)
        for _ in range(rounds if start else 0):
            got = await c.js(
                "(() => { const c = document.querySelectorAll('#hand .cand');"
                f" if (!c.length) return 'no-cand'; c[Math.min({pick}, c.length - 1)].click();"
                " return 'ok'; })()")
            if got != "ok":
                print("選牌中止：", got)
                break
            if not await confirm_pick(c):
                print("選牌中止：按住確定沒生效（主畫面沒進入預覽？）")
                break
            # 套用結算快照、重畫候選列時才會解除 busy。回合長短隨卡片效果而變。
            async with asyncio.timeout(30):
                while await c.js('!!document.querySelector("#hand.busy")'):
                    await asyncio.sleep(0.1)
            await asyncio.sleep(0.5)      # 等新候選的卡圖與數值動畫就位
        # before=<js>：拍照前先執行一段，用來開彈窗／切狀態（probe 是拍完才跑的）
        if "before" in a:
            print("before:", await c.js(a["before"]))
            await asyncio.sleep(0.6)
        shot = await c.send("Page.captureScreenshot", format="png")
        out.write_bytes(base64.b64decode(shot["data"]))
        if start:
            print(await c.js(
                "JSON.stringify({round: document.getElementById('roundinfo').innerText,"
                " atkOpp: document.getElementById('atk-opp').innerText,"
                " atkYou: document.getElementById('atk-you').innerText})"))
        # probe=<js>：量版面用。疊出來的東西（星芒／卡圖裁切）用肉眼看截圖容易看走眼，
        # 直接問瀏覽器要 getBoundingClientRect 才有數字可對。
        if "probe" in a:
            print("probe:", await c.js(a["probe"]))
    print(f"寫出 {out}（{out.stat().st_size} bytes）")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except BrowserUnavailable as exc:
        raise SystemExit(str(exc))
