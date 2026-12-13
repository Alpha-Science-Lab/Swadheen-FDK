#!/usr/bin/env python3
"""Web gamepad for the soccer bot.

Holds the Bluetooth (RFCOMM) link to the HC-05 and serves a controller page.
Open http://<this-computer-ip>:8000 on a phone or laptop on the same network.
"""
import argparse
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import json

MOVES = "FBLR"
COMMANDS = set("FBLRS+-?")
DEADMAN_S = 0.4  # stop the bot if the page stops refreshing a held direction
BEAT_S = 0.2


class Bot:
    def __init__(self, mac):
        self.mac = mac
        self.sock = None
        self.connected = False
        self.lock = threading.Lock()
        self.last_cmd = "S"
        self.last_seen = 0.0
        self.speed = None
        self.rx_lines = 0
        self.log = []

    def _say(self, text):
        self.log = (self.log + [text])[-6:]
        print(text, flush=True)

    def connect(self):
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        s.settimeout(10)
        try:
            s.connect((self.mac, 1))
        except OSError as e:
            s.close()
            msg = f"bluetooth connect failed: {e}"
            if not self.log or self.log[-1] != msg:
                self._say(msg)
            return
        s.settimeout(None)
        with self.lock:
            self.sock = s
            self.connected = True
        self._say("bluetooth connected")
        threading.Thread(target=self._reader, args=(s,), daemon=True).start()
        self.send("?")

    def _drop(self, s):
        with self.lock:
            if self.sock is s:
                self.sock = None
                self.connected = False
        try:
            s.close()
        except OSError:
            pass

    def _reader(self, s):
        buf = ""
        try:
            while True:
                data = s.recv(1024)
                if not data:
                    break
                buf += data.decode("utf-8", errors="ignore")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    self.rx_lines += 1
                    m = re.search(r"(\d{2,3})%", line)
                    if m:
                        self.speed = int(m.group(1))
                    self._say(f"bot: {line}")
        except OSError:
            pass
        self._drop(s)
        self._say("bluetooth disconnected")

    def send(self, cmd):
        with self.lock:
            s = self.sock
        if s is None:
            return False
        try:
            s.sendall(cmd.encode())
            return True
        except OSError:
            self._drop(s)
            return False

    def command(self, cmd):
        if cmd in MOVES + "S":
            changed = cmd != self.last_cmd or cmd == "S"
            self.last_seen = time.time()
            if changed:
                self.last_cmd = cmd
                return self.send(cmd)
            return self.connected
        return self.send(cmd)

    def maintain(self):
        while True:
            if not self.connected:
                self.connect()
            time.sleep(2)

    def watchdog(self):
        last_beat = 0.0
        while True:
            now = time.time()
            if self.last_cmd in MOVES:
                if now - self.last_seen > DEADMAN_S:
                    self.last_cmd = "S"
                    self.send("S")
                elif now - last_beat > BEAT_S:
                    last_beat = now
                    self.send(".")  # firmware halts if Bluetooth goes quiet
            time.sleep(0.05)


PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<title>Soccer Bot</title>
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;user-select:none;-webkit-user-select:none;touch-action:none}
html,body{margin:0;height:100%;background:#0b0e14;color:#e6e9ef;font-family:system-ui,sans-serif;overflow:hidden}
#app{height:100%;display:grid;grid-template-columns:1fr 1fr;grid-template-rows:auto 1fr;padding:env(safe-area-inset-top) 12px 12px}
header{grid-column:1/3;display:flex;justify-content:space-between;align-items:center;padding:8px 4px;font-size:14px}
#dot{display:inline-block;width:10px;height:10px;border-radius:50%;background:#e5484d;margin-right:6px}
#dot.on{background:#30a46c}
.pane{display:flex;align-items:center;justify-content:center}
#dpad{display:grid;grid-template-columns:repeat(3,min(22vmin,130px));grid-template-rows:repeat(3,min(22vmin,130px));gap:8px}
.btn{border:0;border-radius:18px;background:#1c2230;color:#e6e9ef;font-size:min(8vmin,44px);font-weight:700;box-shadow:0 4px 0 #0006;display:flex;align-items:center;justify-content:center}
.btn.on{background:#3e63dd;transform:translateY(3px);box-shadow:none}
#up{grid-area:1/2}#left{grid-area:2/1}#right{grid-area:2/3}#down{grid-area:3/2}
#mid{grid-area:2/2;background:#141925;border-radius:18px}
#right-pane{flex-direction:column;gap:14px}
#stop{width:min(36vmin,200px);height:min(36vmin,200px);border-radius:50%;background:#e5484d;font-size:min(7vmin,36px)}
#stop.on{background:#ff6369}
#speedrow{display:flex;align-items:center;gap:14px}
#speedrow .btn{width:min(16vmin,90px);height:min(16vmin,90px)}
#speed{min-width:90px;text-align:center;font-size:min(8vmin,40px);font-weight:700}
#state{font-size:15px;color:#8b93a7;height:20px}
@media (orientation:portrait){#app{grid-template-columns:1fr;grid-template-rows:auto 1fr 1fr}header{grid-column:1}}
</style></head><body>
<div id="app">
<header><span><span id="dot"></span><span id="link">connecting...</span></span><span id="state"></span></header>
<div class="pane"><div id="dpad">
<div class="btn" id="up" data-c="F">&#9650;</div>
<div class="btn" id="left" data-c="L">&#9664;</div>
<div id="mid"></div>
<div class="btn" id="right" data-c="R">&#9654;</div>
<div class="btn" id="down" data-c="B">&#9660;</div>
</div></div>
<div class="pane" id="right-pane">
<div class="btn" id="stop" data-c="S">STOP</div>
<div id="speedrow">
<div class="btn" id="minus" data-t="-">&minus;</div>
<div id="speed">--%</div>
<div class="btn" id="plus" data-t="+">+</div>
</div>
</div>
</div>
<script>
let held=null, timer=null;
const names={F:"FORWARD",B:"BACKWARD",L:"SPIN LEFT",R:"SPIN RIGHT",S:"STOPPED"};
const post=c=>fetch("/cmd?c="+encodeURIComponent(c),{method:"POST"}).catch(()=>{});
function setHeld(c,el){
  clearInterval(timer);
  document.querySelectorAll(".btn.on").forEach(e=>e.classList.remove("on"));
  held=c;
  document.getElementById("state").textContent=c?names[c]:"";
  if(!c)return;
  if(el)el.classList.add("on");
  if(navigator.vibrate)navigator.vibrate(15);
  post(c);
  if(c!=="S")timer=setInterval(()=>post(c),100);
}
function release(){ if(held&&held!=="S"){post("S");} setHeld(null); }
document.querySelectorAll("[data-c]").forEach(el=>{
  const c=el.dataset.c;
  el.addEventListener("pointerdown",e=>{e.preventDefault();el.setPointerCapture(e.pointerId);setHeld(c,el)});
  el.addEventListener("pointerup",release);
  el.addEventListener("pointercancel",release);
  el.addEventListener("lostpointercapture",release);
});
document.querySelectorAll("[data-t]").forEach(el=>{
  el.addEventListener("pointerdown",e=>{e.preventDefault();el.classList.add("on");post(el.dataset.t);if(navigator.vibrate)navigator.vibrate(10)});
  ["pointerup","pointercancel"].forEach(t=>el.addEventListener(t,()=>el.classList.remove("on")));
});
const keys={ArrowUp:"F",w:"F",ArrowDown:"B",s:"B",ArrowLeft:"L",a:"L",ArrowRight:"R",d:"R"};
const idOf={F:"up",B:"down",L:"left",R:"right"};
addEventListener("keydown",e=>{
  if(e.repeat)return;
  if(e.key===" "){e.preventDefault();setHeld("S",document.getElementById("stop"));return}
  if(e.key==="+"||e.key==="=")return post("+");
  if(e.key==="-")return post("-");
  const c=keys[e.key];
  if(c)setHeld(c,document.getElementById(idOf[c]));
});
addEventListener("keyup",e=>{ if(keys[e.key]&&held===keys[e.key])release(); if(e.key===" ")setHeld(null); });
addEventListener("blur",release);
document.addEventListener("visibilitychange",()=>{if(document.hidden)release()});
document.addEventListener("contextmenu",e=>e.preventDefault());
async function poll(){
  try{
    const s=await (await fetch("/status")).json();
    document.getElementById("dot").className=s.connected?"on":"";
    document.getElementById("link").textContent=s.connected?"bot connected":"bot offline";
    if(s.speed!==null)document.getElementById("speed").textContent=s.speed+"%";
  }catch(e){
    document.getElementById("dot").className="";
    document.getElementById("link").textContent="server offline";
  }
}
setInterval(poll,1000);poll();
</script></body></html>
"""


def make_handler(bot):
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code, body, ctype="application/json"):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                self._reply(200, PAGE, "text/html; charset=utf-8")
            elif path == "/status":
                self._reply(200, json.dumps({
                    "connected": bot.connected,
                    "speed": bot.speed,
                    "last": bot.last_cmd,
                    "rx_lines": bot.rx_lines,
                    "log": bot.log,
                }))
            else:
                self._reply(404, "{}")

        def do_POST(self):
            url = urlparse(self.path)
            if url.path != "/cmd":
                return self._reply(404, "{}")
            cmd = parse_qs(url.query).get("c", [""])[0]
            if cmd not in COMMANDS:
                return self._reply(400, '{"error":"bad command"}')
            ok = bot.command(cmd)
            self._reply(200, json.dumps({"ok": ok}))

        def log_message(self, *args):
            pass

    return Handler


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mac", default="00:25:09:E0:3D:9E")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()

    bot = Bot(args.mac)
    threading.Thread(target=bot.maintain, daemon=True).start()
    threading.Thread(target=bot.watchdog, daemon=True).start()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(bot))
    print(f"Open on phone/laptop: http://{lan_ip()}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bot.send("S")


if __name__ == "__main__":
    main()
