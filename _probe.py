# -*- coding: utf-8 -*-
"""临时 CDP 探针（标准库 only）：headless Edge 验证终极任务四项 + 回归。用完即删。"""
import json, socket, base64, os, struct, subprocess, time, urllib.request, re

PORT = 9223
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
UDD = r"E:\WeatherMSN\_edge_tmp"
URL_FILE = "file:///E:/WeatherMSN/index.html"

def kill_edge():
    try:
        out = subprocess.check_output(
            'wmic process where "name=\'msedge.exe\'" get ProcessId,CommandLine',
            shell=True, stderr=subprocess.DEVNULL).decode("gbk", "ignore")
        for line in out.splitlines():
            if "_edge_tmp" in line:
                pid = line.strip().split()[-1]
                if pid.isdigit():
                    subprocess.call("taskkill /F /T /PID " + pid, shell=True,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def launch():
    kill_edge(); time.sleep(0.5)
    subprocess.Popen([EDGE, "--headless=new", "--remote-debugging-port=%d" % PORT,
                      "--user-data-dir=" + UDD, "--window-size=1280,720",
                      "--no-first-run", "--disable-gpu", "--hide-scrollbars", "about:blank"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/json" % PORT, timeout=1); return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("Edge 未就绪")

def get_page_ws():
    data = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json" % PORT, timeout=3).read())
    return [t for t in data if t.get("type") == "page"][-1]["webSocketDebuggerUrl"]

class WS:
    def __init__(self, url):
        m = re.match(r"ws://([^:/]+):(\d+)(/.*)", url)
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.s = socket.create_connection((host, port), timeout=40)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n") % (path, host, port, key)
        self.s.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            resp += self.s.recv(1)
        self.buf = b""; self.id = 0; self.events = []
    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk: raise RuntimeError("ws closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def send(self, obj):
        payload = json.dumps(obj).encode(); mask = os.urandom(4)
        header = bytearray([0x81]); ln = len(payload)
        if ln < 126: header.append(0x80 | ln)
        elif ln < 65536: header.append(0x80 | 126); header += struct.pack(">H", ln)
        else: header.append(0x80 | 127); header += struct.pack(">Q", ln)
        header += mask
        self.s.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
    def recv_msg(self):
        while True:
            b0, b1 = self._read(2); op = b0 & 0x0F; ln = b1 & 0x7F
            if ln == 126: ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127: ln = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(ln)
            if op == 9:
                self.s.sendall(bytes([0x8A, 0x80]) + os.urandom(4)); continue
            if op == 8: raise RuntimeError("ws close frame")
            return json.loads(payload.decode())
    def cmd(self, method, params=None, timeout=40):
        self.id += 1; mid = self.id
        self.send({"id": mid, "method": method, "params": params or {}})
        self.s.settimeout(timeout)
        while True:
            msg = self.recv_msg()
            if msg.get("id") == mid:
                if "error" in msg: raise RuntimeError(method + ": " + json.dumps(msg["error"]))
                return msg.get("result", {})
            self.events.append(msg)
    def evaluate(self, expr, timeout=40):
        r = self.cmd("Runtime.evaluate",
                     {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout=timeout)
        if "exceptionDetails" in r:
            return {"__error": json.dumps(r["exceptionDetails"])[:300]}
        return r.get("result", {}).get("value")

ERRORS = []; LOGS = []
def drain(ws):
    for ev in ws.events:
        m = ev.get("method")
        if m == "Runtime.exceptionThrown":
            d = ev["params"]["exceptionDetails"]
            ERRORS.append("EXC: " + (d.get("exception", {}).get("description", "") or d.get("text", ""))[:200])
        elif m == "Runtime.consoleAPICalled":
            t = ev["params"].get("type")
            parts = [str(a.get("value", a.get("description", ""))) for a in ev["params"].get("args", [])]
            txt = " ".join(parts)
            if t == "error": ERRORS.append("CON: " + txt[:200])
            else: LOGS.append(t + ": " + txt[:200])
        elif m == "Log.entryAdded":
            e = ev["params"]["entry"]
            if e.get("level") == "error": ERRORS.append("LOG: " + e.get("text", "")[:200])
    ws.events = []

def is_expected(e):
    el = e.lower()
    return any(k in el for k in ("favicon", "cors", "cross-origin", "access to fetch",
        "failed to load resource", "net::err", "err_failed", "err_name", "err_internet",
        "err_connection", "err_timed", "blocked by", "access-control-allow-origin",
        "has been blocked", "from origin 'null'"))

def real_errors():
    return [e for e in ERRORS if not is_expected(e)]

RESULTS = []
def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ("  | " + str(detail) if detail else ""), flush=True)

def set_viewport(ws, w, h):
    ws.cmd("Emulation.setDeviceMetricsOverride",
           {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": w < 600})

def reload(ws, wait=2.5):
    ws.cmd("Page.reload", {"ignoreCache": True}); time.sleep(wait); drain(ws)

def switch_city(ws, name):
    ws.evaluate("document.getElementById('selectTrigger').click()"); time.sleep(0.15)
    ws.evaluate("""(function(){var li=document.querySelectorAll('#selectOptions li');
        for(var i=0;i<li.length;i++){if(li[i].textContent.indexOf(%s)===0){li[i].click();return true;}}return false;})()""" % json.dumps(name))
    time.sleep(0.5); drain(ws)

def set_compare(ws, slot, name):
    ws.evaluate("""(function(){var s=document.getElementById('compareCity%d');
        s.value=%s;s.dispatchEvent(new Event('change',{bubbles:true}));})()""" % (slot, json.dumps(name)))
    time.sleep(0.45); drain(ws)

def goto_tab(ws, page):
    ws.evaluate("document.getElementById('tab-%s').click()" % page); time.sleep(0.45); drain(ws)

OVERLAP_JS = """(function(){
  var main=document.querySelector('.hero-main'),big=document.getElementById('heroBigIcon'),
      tn=document.getElementById('heroTemp'),dg=document.getElementById('heroDeg'),
      tag=document.querySelector('.hero-city .current-tag'),sum=document.querySelector('.hero-summary');
  if(!main||!big||!tn)return null;
  var mr=main.getBoundingClientRect(); if(mr.width<10)return {skip:true};
  var br=big.getBoundingClientRect(),tr=tn.getBoundingClientRect(),
      dr=dg?dg.getBoundingClientRect():tr,cr=tag?tag.getBoundingClientRect():tr,
      sr=sum?sum.getBoundingClientRect():null;
  var textRight=Math.max(tr.right,dr.right,cr.right);
  return {horOverlap:textRight>br.left+1, vertOverlap:sr?(br.bottom>sr.top+1):false,
          textRight:Math.round(textRight-mr.left), iconLeft:Math.round(br.left-mr.left),
          iconBottom:Math.round(br.bottom-mr.top), sumTop:sr?Math.round(sr.top-mr.top):null,
          tempFont:getComputedStyle(document.querySelector('.hero-temp')).fontSize};})()"""

ALERT_OVERRIDE = "window.alert=function(){window.__alerted=true;};window.confirm=function(){window.__alerted=true;return true;};"

FETCH_MOCK = r"""
(function(){
  var orig=window.fetch; window.__fetchCalls=0;
  window.fetch=function(url){
    if(typeof url==='string'&&url.indexOf('open-meteo.com')>=0){
      window.__fetchCalls++;
      var isAir=url.indexOf('air-quality')>=0;
      var data=isAir
        ?{current:{us_aqi:42,pm2_5:12,pm10:24,ozone:30,nitrogen_dioxide:11,sulphur_dioxide:6,carbon_monoxide:0.4}}
        :{current:{temperature_2m:21.5,apparent_temperature:20,relative_humidity_2m:55,surface_pressure:1012,visibility:12000,uv_index:3,wind_speed_10m:6,wind_direction_10m:120,weather_code:1,dew_point_2m:11},
          hourly:{time:['00:00'],temperature_2m:[20],precipitation_probability:[5],weather_code:[1],uv_index:[2],wind_speed_10m:[6],relative_humidity_2m:[55],visibility:[12000],cloud_cover:[20],surface_pressure:[1012],apparent_temperature:[19],precipitation:[0]},
          daily:{time:['2026-11-28'],temperature_2m_max:[23],temperature_2m_min:[13],weather_code:[1],precipitation_probability_max:[10],sunrise:['2026-11-28T06:30'],sunset:['2026-11-28T17:00']}};
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve(data);}});
    }
    return orig.apply(this,arguments);
  };
})();
"""

def main():
    launch(); ws = WS(get_page_ws())
    ws.cmd("Runtime.enable"); ws.cmd("Page.enable"); ws.cmd("Log.enable")
    ws.cmd("Page.addScriptToEvaluateOnNewDocument", {"source": ALERT_OVERRIDE})
    # ===== 阶段一：file:// 真实跨域 → 自动刷新静默失败，沿用本地 data.js =====
    ws.cmd("Page.navigate", {"url": URL_FILE}); time.sleep(3.5); drain(ws)

    info = ws.evaluate("""(function(){var big=document.getElementById('heroBigIcon'),
        svg=big?big.querySelector('svg'):null,cs=big?getComputedStyle(big):null;
        return {hasData:Array.isArray(window.WEATHER_DATA)&&window.WEATHER_DATA.length,
          cityCount:window.WEATHER_DATA?window.WEATHER_DATA.length:0,
          iconW:cs?cs.width:null,iconH:cs?cs.height:null,iconDisplay:cs?cs.display:null,
          svgW:svg?getComputedStyle(svg).width:null,svgInline:svg?svg.getAttribute('style'):null,
          svgViewBox:svg?svg.getAttribute('viewBox'):null,
          metaSource:window.WEATHER_META?window.WEATHER_META.source:null,
          colsClass:document.querySelector('#page-index .index-cols').className};})()""")
    print("INFO", json.dumps(info, ensure_ascii=False), flush=True)
    check("B0 数据就绪", info.get("hasData"), "cityCount=%s" % info.get("cityCount"))
    check("B1 图标容器锁死140", info.get("iconW") == "140px" and info.get("iconH") == "140px", "%s x %s" % (info.get("iconW"), info.get("iconH")))
    check("B2 容器flex居中", info.get("iconDisplay") == "flex", info.get("iconDisplay"))
    check("B3 svg填满140", info.get("svgW") == "140px", info.get("svgW"))
    check("B4 svg无内联style", not info.get("svgInline"), "style=%s" % info.get("svgInline"))
    check("B5 viewBox标准", info.get("svgViewBox") == "0 0 24 24", info.get("svgViewBox"))
    check("B6 初始cols-1", "cols-1" in (info.get("colsClass") or ""), info.get("colsClass"))
    check("A0 file://静默失败沿用本地", info.get("metaSource") != "Open-Meteo（前端实时）" and info.get("hasData"),
          "source=%s" % info.get("metaSource"))
    check("A1 无UI弹窗", ws.evaluate("window.__alerted===true") is not True)

    names = ws.evaluate("window.WEATHER_DATA.map(function(c){return c.name;})")
    # 模块一：多城图标恒 140 + 无内联样式
    sizes = {}
    for nm in ["北京", "三亚", "成都", "昆明", "哈尔滨", "漠河", "广州", "拉萨"]:
        if nm not in names: continue
        switch_city(ws, nm)
        sizes[nm] = ws.evaluate("""(function(){var b=document.getElementById('heroBigIcon'),cs=getComputedStyle(b),svg=b.querySelector('svg');
            return {w:cs.width,h:cs.height,svg:svg?getComputedStyle(svg).width:null,inline:svg?svg.getAttribute('style'):null};})()""")
    print("SIZES", json.dumps(sizes, ensure_ascii=False), flush=True)
    check("H0 多城图标恒140", sizes and all(v["w"] == "140px" and v["h"] == "140px" and v["svg"] == "140px" for v in sizes.values()), {k: v["w"] for k, v in sizes.items()})
    check("H1 多城svg无内联样式", all(not v["inline"] for v in sizes.values()))

    # 1280 全城横扫重叠
    bad = []
    for nm in names:
        switch_city(ws, nm)
        o = ws.evaluate(OVERLAP_JS)
        if o and not o.get("skip") and (o.get("horOverlap") or o.get("vertOverlap")):
            bad.append((nm, o))
    check("H2 1280全城无重叠", not bad, "bad=%s" % bad[:6])

    # 模块三：cols-N
    goto_tab(ws, "index")
    cur = ws.evaluate("document.getElementById('titleCurrent').textContent")
    others = ws.evaluate("""(function(){var c=document.getElementById('titleCurrent').textContent;
        return window.WEATHER_DATA.map(function(x){return x.name;}).filter(function(n){return n!==c;}).slice(0,3);})()""")
    w1 = ws.evaluate("""(function(){var col=document.getElementById('indexCurrentCards'),cols=document.querySelector('#page-index .index-cols');
        var cr=col.getBoundingClientRect(),pr=cols.getBoundingClientRect();
        return {cls:cols.className,ratio:+(cr.width/pr.width).toFixed(3),parentW:Math.round(pr.width)};})()""")
    print("W1", json.dumps(w1, ensure_ascii=False), flush=True)
    check("F1 cols-1约60%居中", "cols-1" in w1["cls"] and 0.55 <= w1["ratio"] <= 0.65, w1)
    set_compare(ws, 1, others[0])
    w2 = ws.evaluate("""(function(){var cols=document.querySelector('#page-index .index-cols');
        var a=document.getElementById('indexCurrentCards').getBoundingClientRect(),b=document.getElementById('indexCompare1').getBoundingClientRect();
        return {cls:cols.className,a:Math.round(a.width),b:Math.round(b.width),gap:Math.round(b.left-a.right)};})()""")
    check("F2 cols-2均分", "cols-2" in w2["cls"] and abs(w2["a"] - w2["b"]) <= 2 and w2["gap"] >= 18, w2)
    set_compare(ws, 2, others[1])
    w3 = ws.evaluate("""(function(){var cols=document.querySelector('#page-index .index-cols');
        var w=[0,1,2].map(function(i){var el=i===0?document.getElementById('indexCurrentCards'):document.getElementById('indexCompare'+i);return Math.round(el.getBoundingClientRect().width);});
        return {cls:cols.className,w:w};})()""")
    check("F3 cols-3均分", "cols-3" in w3["cls"] and max(w3["w"]) - min(w3["w"]) <= 2, w3)
    set_compare(ws, 3, others[2])
    w4 = ws.evaluate("""(function(){var cols=document.querySelector('#page-index .index-cols'),pr=cols.getBoundingClientRect();
        var w=[0,1,2,3].map(function(i){var el=i===0?document.getElementById('indexCurrentCards'):document.getElementById('indexCompare'+i);return Math.round(el.getBoundingClientRect().width);});
        var last=document.getElementById('indexCompare3').getBoundingClientRect();
        return {cls:cols.className,w:w,parentW:Math.round(pr.width),overflow:+(last.right-pr.right).toFixed(1),full:document.getElementById('page-index').classList.contains('is-comparing-full')};})()""")
    print("W4", json.dumps(w4, ensure_ascii=False), flush=True)
    check("F4 cols-4均分无溢出", "cols-4" in w4["cls"] and max(w4["w"]) - min(w4["w"]) <= 2 and w4["overflow"] <= 1 and w4["full"], w4)
    check("F5 容器吃满宽度", w4["parentW"] >= 1100, "parentW=%s" % w4["parentW"])
    tr = ws.evaluate("getComputedStyle(document.getElementById('indexCurrentCards')).transition")
    check("F6 列宽过渡0.4s", "width" in tr and "0.4s" in tr, tr)
    set_compare(ws, 1, cur)
    dup = ws.evaluate("""(function(){return {v:document.getElementById('compareCity1').value,cls:document.querySelector('#page-index .index-cols').className};})()""")
    check("F7 重复当前城自动清空", dup["v"] == "" and "cols-3" in dup["cls"], dup)

    # 多视口：图标尺寸 + 重叠（每视口抽 12 城含最宽温度）
    sample = ["北京", "三亚", "漠河", "哈尔滨", "广州", "成都", "昆明", "拉萨", "乌鲁木齐", "重庆", "上海", "林芝"]
    sample = [s for s in sample if s in names]
    for w, h, label in [(1920, 1080, "1920"), (1440, 900, "1440"), (1081, 800, "1081"), (390, 844, "390"), (320, 700, "320")]:
        set_viewport(ws, w, h); reload(ws, 3.0 if w < 600 else 2.2); goto_tab(ws, "live")
        iw = ws.evaluate("getComputedStyle(document.getElementById('heroBigIcon')).width")
        expect = "80px" if w <= 560 else "140px"
        check("V-%s 图标%s" % (label, expect), iw == expect, iw)
        badv = []
        for nm in sample:
            switch_city(ws, nm)
            oo = ws.evaluate(OVERLAP_JS)
            if oo and not oo.get("skip") and (oo.get("horOverlap") or oo.get("vertOverlap")):
                badv.append((nm, oo))
        check("V-%s 抽样无重叠" % label, not badv, "bad=%s" % badv[:4])

    # 回归
    set_viewport(ws, 1280, 720); reload(ws, 2.2)
    th = ws.evaluate("(function(){document.getElementById('themeToggle').click();return document.documentElement.dataset.theme;})()")
    check("R0 主题切换", th in ("light", "dark"), th)
    ws.evaluate("document.getElementById('themeToggle').click()")
    goto_tab(ws, "chart")
    ht = ws.evaluate("!!document.getElementById('hourlyTrack')")
    check("R1 图表页小时轨道", ht, ht)
    set_viewport(ws, 390, 844); reload(ws, 3.0); goto_tab(ws, "index")
    set_compare(ws, 1, others[0])
    mob = ws.evaluate("""(function(){var cols=document.querySelector('#page-index .index-cols');
        var a=document.getElementById('indexCurrentCards').getBoundingClientRect(),b=document.getElementById('indexCompare1').getBoundingClientRect();
        return {dir:getComputedStyle(cols).flexDirection,stacked:b.top>a.bottom-2,aW:Math.round(a.width),parentW:Math.round(cols.getBoundingClientRect().width)};})()""")
    check("R2 移动端指数单列堆叠", mob["dir"] == "column" and mob["stacked"] and abs(mob["aW"] - mob["parentW"]) <= 2, mob)

    # ===== 阶段二：注入 fetch mock → 自动刷新成功路径 =====
    set_viewport(ws, 1280, 720)
    ws.cmd("Page.addScriptToEvaluateOnNewDocument", {"source": FETCH_MOCK})
    LOGS.clear()
    reload(ws, 3.5)
    succ = ws.evaluate("""(function(){return {source:window.WEATHER_META?window.WEATHER_META.source:null,
        calls:window.__fetchCalls||0,count:window.WEATHER_DATA?window.WEATHER_DATA.length:0,
        alerted:window.__alerted===true};})()""")
    print("SUCC", json.dumps(succ, ensure_ascii=False), flush=True)
    check("A2 自动刷新成功覆盖全局", succ.get("source") == "Open-Meteo（前端实时）" and succ.get("calls", 0) > 0 and succ.get("count", 0) > 0, succ)
    check("A3 console输出自动刷新成功", any("自动刷新成功" in l for l in LOGS), [l for l in LOGS if "刷新" in l][:3])
    check("A4 成功路径无弹窗", not succ.get("alerted"))

    drain(ws)
    re = real_errors()
    check("C0 零真实控制台错误", not re, re[:8])

    print("\n==== SUMMARY ====", flush=True)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("%d/%d passed" % (passed, len(RESULTS)), flush=True)
    for n, ok, d in RESULTS:
        if not ok: print("  FAILED:", n, d, flush=True)
    ws.s.close(); kill_edge()
    return passed, len(RESULTS)

if __name__ == "__main__":
    main()