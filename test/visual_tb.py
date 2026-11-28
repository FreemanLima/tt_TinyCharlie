"""Cocotb backend + local web UI for interactive visual simulation of tt_um_charlieplex."""
import json
import os
import queue
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

PORT = int(os.environ.get("CHARLIE_PORT", "8765"))
OPEN_BROWSER = os.environ.get("CHARLIE_NO_BROWSER", "0") != "1"

HTML_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>TinyCharlie — Live Verilog Simulator</title>
<style>
  :root {
    --bg: #0d1117; --panel: #161b22; --border: #30363d;
    --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: system-ui, -apple-system, sans-serif;
    background: var(--bg); color: var(--text);
    display: flex; justify-content: center; padding: 20px;
  }
  .wrap { max-width: 980px; width: 100%; display: grid; gap: 16px; }
  header { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0; font-size: 1.35rem; }
  .badge { font-size: 0.8rem; padding: 3px 10px; border-radius: 999px; background: #1f6feb33; color: var(--accent); border: 1px solid #1f6feb66; }
  .main { display: grid; grid-template-columns: auto 1fr; gap: 16px; align-items: start; }
  @media (max-width: 780px) { .main { grid-template-columns: 1fr; } }
  .card {
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px;
  }
  .card h2 { margin: 0 0 12px 0; font-size: 0.95rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
  .grid {
    display: grid; grid-template-columns: 28px repeat(8, 46px);
    gap: 6px; align-items: center; justify-items: center; user-select: none;
  }
  .hdr { font-size: 0.75rem; color: var(--muted); font-family: monospace; }
  .led {
    width: 40px; height: 40px; border-radius: 50%;
    border: 2px solid #30363d; background: #1c2128;
    cursor: pointer; transition: transform 0.08s;
    display: flex; align-items: center; justify-content: center;
    font-size: 0.65rem; color: rgba(255,255,255,0.45); font-family: monospace;
  }
  .led:hover { transform: scale(1.08); border-color: #6e7681; }
  .led.diag {
    background: transparent; border: 1px dashed #21262d; cursor: default;
    color: #30363d; font-size: 0.7rem;
  }
  .led.diag:hover { transform: none; border-color: #21262d; }
  .controls { display: grid; gap: 14px; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  button {
    background: #21262d; color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 7px 12px; font-size: 0.85rem; cursor: pointer;
  }
  button:hover { background: #30363d; }
  button.active { background: #1f6feb; border-color: #58a6ff; }
  button.warn { border-color: #f8514966; color: #ff7b72; }
  input[type=range] { flex: 1; accent-color: #ff5533; }
  .pins {
    display: grid; grid-template-columns: 52px repeat(8, 1fr); gap: 4px;
    font-family: monospace; font-size: 0.75rem; text-align: center;
  }
  .pin { padding: 3px 0; border-radius: 4px; }
  .pin.H { background: #23863655; color: #7ee787; font-weight: bold; }
  .pin.L { background: #1f6feb55; color: #79c0ff; font-weight: bold; }
  .pin.Z { background: #21262d; color: #484f58; }
  .log {
    font-family: monospace; font-size: 0.78rem; color: var(--muted);
    background: #0d1117; border: 1px solid var(--border); border-radius: 8px;
    padding: 8px 10px; height: 76px; overflow-y: auto; line-height: 1.45;
  }
  .stat { font-size: 0.8rem; color: var(--muted); font-family: monospace; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>TinyCharlie — Live Verilog Simulator</h1>
    <span class="badge" id="status">Connected · Icarus Verilog + Cocotb</span>
  </header>

  <div class="main">
    <div class="card">
      <h2>8×8 Charlieplex Matrix (56 LEDs)</h2>
      <div class="grid" id="grid"></div>
      <div class="stat" style="margin-top:12px" id="stats">Click any LED to send a UART byte to ui[0]</div>
    </div>

    <div class="controls">
      <div class="card">
        <h2>Controls</h2>
        <div class="row" style="margin-bottom:10px">
          <label for="intensity" style="font-size:0.85rem;min-width:98px">Intensity: <b id="ival">7</b>/15</label>
          <input id="intensity" type="range" min="0" max="15" value="7" />
        </div>
        <div class="row" style="margin-bottom:10px">
          <button onclick="sendBytes([0x52], 'Fill all ON')">Fill All</button>
          <button onclick="sendBytes([0x12], 'Clear all')">Clear</button>
          <button id="swBtn" class="active" onclick="toggleSw()">SW Enable: ON</button>
          <button id="hwBtn" class="active" onclick="toggleHw()">HW ui[7]: ON</button>
        </div>
        <div class="row">
          <span style="font-size:0.8rem;color:var(--muted)">Demos:</span>
          <button id="demoChase" onclick="toggleDemo('chase')">Chase</button>
          <button id="demoHeart" onclick="toggleDemo('heart')">Heart</button>
          <button id="demoRain" onclick="toggleDemo('rain')">Sparkle</button>
          <button class="warn" onclick="stopDemo()">Stop</button>
        </div>
      </div>

      <div class="card">
        <h2>Live uio[7:0] Tri-State Scan (H / L / Hi-Z)</h2>
        <div class="pins" id="pins"></div>
      </div>

      <div class="card">
        <h2>UART TX Log (8N1 → ui[0])</h2>
        <div class="log" id="log"></div>
      </div>
    </div>
  </div>
</div>

<script>
const grid = document.getElementById('grid');
const pinsEl = document.getElementById('pins');
const logEl = document.getElementById('log');
const ledEls = Array.from({length: 8}, () => Array(8).fill(null));
const ledState = Array.from({length: 8}, () => Array(8).fill(false));
let swEn = true, hwEn = true, demoTimer = null, demoKind = null, demoStep = 0;

// Build 8x8 matrix (rows = anode, cols = cathode)
grid.appendChild(Object.assign(document.createElement('div'), {className:'hdr', textContent:'A\\C'}));
for (let c = 0; c < 8; c++) {
  grid.appendChild(Object.assign(document.createElement('div'), {className:'hdr', textContent:'C'+c}));
}
for (let a = 0; a < 8; a++) {
  grid.appendChild(Object.assign(document.createElement('div'), {className:'hdr', textContent:'A'+a}));
  for (let c = 0; c < 8; c++) {
    const d = document.createElement('div');
    if (a === c) {
      d.className = 'led diag';
      d.textContent = '—';
      d.title = `Diagonal (${a},${c}) = Command ${a}`;
    } else {
      d.className = 'led';
      d.textContent = `${a},${c}`;
      d.title = `LED Anode ${a} → Cathode ${c}`;
      d.onclick = () => {
        stopDemo();
        const next = !ledState[a][c];
        ledState[a][c] = next;
        const b = ((next ? 1 : 0) << 6) | (a << 3) | c;
        sendBytes([b], `LED(${a},${c}) ${next ? 'ON' : 'OFF'}`);
      };
    }
    grid.appendChild(d);
    ledEls[a][c] = d;
  }
}

function logMsg(msg) {
  const line = document.createElement('div');
  line.textContent = msg;
  logEl.prepend(line);
  while (logEl.children.length > 30) logEl.lastChild.remove();
}

async function sendBytes(bytes, label) {
  const hex = bytes.map(b => '0x' + b.toString(16).toUpperCase().padStart(2, '0')).join(' ');
  logMsg(`${hex}  (${label})`);
  if (bytes.includes(0x52)) for (let a=0;a<8;a++) for (let c=0;c<8;c++) if (a!==c) ledState[a][c]=true;
  if (bytes.includes(0x12)) for (let a=0;a<8;a++) for (let c=0;c<8;c++) ledState[a][c]=false;
  await fetch('/api/send', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({bytes})
  });
}

document.getElementById('intensity').oninput = (e) => {
  const v = parseInt(e.target.value, 10);
  document.getElementById('ival').textContent = v;
  const b0 = ((v & 3) << 6) | 0x00;
  const b1 = (((v >> 2) & 3) << 6) | 0x09;
  sendBytes([b0, b1], `Intensity ${v}/15`);
};

function toggleSw() {
  swEn = !swEn;
  const btn = document.getElementById('swBtn');
  btn.textContent = `SW Enable: ${swEn ? 'ON' : 'OFF'}`;
  btn.classList.toggle('active', swEn);
  sendBytes([swEn ? 0x5B : 0x1B], `SW Enable ${swEn ? 'ON' : 'OFF'}`);
}

async function toggleHw() {
  hwEn = !hwEn;
  const btn = document.getElementById('hwBtn');
  btn.textContent = `HW ui[7]: ${hwEn ? 'ON' : 'OFF'}`;
  btn.classList.toggle('active', hwEn);
  logMsg(`ui[7] = ${hwEn ? 1 : 0}`);
  await fetch('/api/send', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({hw_oe: hwEn ? 1 : 0})
  });
}

const ALL_LEDS = [];
for (let a = 0; a < 8; a++) for (let c = 0; c < 8; c++) if (a !== c) ALL_LEDS.push([a, c]);

const HEART = [
  [1,2],[1,5],[2,1],[2,3],[2,4],[2,6],[3,1],[3,6],
  [4,2],[4,5],[5,3],[5,4]
];

function stopDemo() {
  if (demoTimer) clearInterval(demoTimer);
  demoTimer = null; demoKind = null;
  ['demoChase','demoHeart','demoRain'].forEach(id => document.getElementById(id).classList.remove('active'));
}

function toggleDemo(kind) {
  if (demoKind === kind) { stopDemo(); return; }
  stopDemo();
  demoKind = kind; demoStep = 0;
  const map = {chase:'demoChase', heart:'demoHeart', rain:'demoRain'};
  document.getElementById(map[kind]).classList.add('active');
  if (kind === 'heart') {
    const bytes = [0x12, ...HEART.map(([a,c]) => (1<<6)|(a<<3)|c)];
    sendBytes(bytes, 'Heart pattern');
    demoTimer = setInterval(() => {
      const lvl = [3,5,8,11,14,15,14,11,8,5][demoStep++ % 10];
      document.getElementById('intensity').value = lvl;
      document.getElementById('ival').textContent = lvl;
      sendBytes([((lvl&3)<<6)|0x00, (((lvl>>2)&3)<<6)|0x09], `Pulse ${lvl}/15`);
    }, 180);
  } else if (kind === 'chase') {
    sendBytes([0x12], 'Chase start');
    demoTimer = setInterval(() => {
      const prev = ALL_LEDS[(demoStep + 55) % 56];
      const cur = ALL_LEDS[demoStep % 56];
      demoStep++;
      sendBytes([((0<<6)|(prev[0]<<3)|prev[1]), ((1<<6)|(cur[0]<<3)|cur[1])], `Chase (${cur[0]},${cur[1]})`);
    }, 110);
  } else if (kind === 'rain') {
    sendBytes([0x12], 'Sparkle start');
    demoTimer = setInterval(() => {
      const [a, c] = ALL_LEDS[Math.floor(Math.random() * 56)];
      const on = Math.random() > 0.45 ? 1 : 0;
      sendBytes([(on<<6)|(a<<3)|c], `Sparkle (${a},${c}) ${on?'ON':'OFF'}`);
    }, 130);
  }
}

async function poll() {
  try {
    const r = await fetch('/api/state');
    const s = await r.json();
    let litCount = 0;
    for (let a = 0; a < 8; a++) {
      for (let c = 0; c < 8; c++) {
        if (a === c) continue;
        const duty = s.lit[a][c] / 16.0;
        const el = ledEls[a][c];
        if (duty > 0) {
          litCount++;
          const alpha = 0.25 + 0.75 * duty;
          const glow = Math.round(4 + 18 * duty);
          el.style.background = `rgba(255, 68, 34, ${alpha.toFixed(2)})`;
          el.style.borderColor = `rgba(255, 160, 120, ${alpha.toFixed(2)})`;
          el.style.boxShadow = `0 0 ${glow}px rgba(255, 68, 34, ${(0.85 * duty).toFixed(2)})`;
          el.style.color = '#fff';
        } else {
          el.style.background = '#1c2128';
          el.style.borderColor = '#30363d';
          el.style.boxShadow = 'none';
          el.style.color = 'rgba(255,255,255,0.35)';
        }
      }
    }
    document.getElementById('stats').textContent =
      `Lit LEDs: ${litCount}/56  ·  Valid UART bytes (uo[3]): ${s.rx_count}  ·  Sim cycles: ${s.cycles}`;

    // Render live tri-state pin table
    let html = '<div class="hdr">Phase</div>';
    for (let p = 0; p < 8; p++) html += `<div class="hdr">uio${p}</div>`;
    for (let ph = 0; ph < 8; ph++) {
      html += `<div class="hdr">P${ph}</div>`;
      for (let p = 0; p < 8; p++) {
        const st = s.phases[ph][p];
        html += `<div class="pin ${st}">${st}</div>`;
      }
    }
    pinsEl.innerHTML = html;
    document.getElementById('status').textContent = 'Live · Icarus Verilog + Cocotb';
  } catch (e) {
    document.getElementById('status').textContent = 'Disconnected';
  }
}

setInterval(poll, 80);
poll();
</script>
</body>
</html>
"""

cmd_queue = queue.Queue()
shared_lock = threading.Lock()
shared_state = {
    "lit": [[0] * 8 for _ in range(8)],
    "phases": [["Z"] * 8 for _ in range(8)],
    "rx_count": 0,
    "cycles": 0,
}
stop_event = threading.Event()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/state":
            with shared_lock:
                body = json.dumps(shared_state).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/api/send":
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length) or b"{}")
            if "hw_oe" in data:
                cmd_queue.put(("hw_oe", int(data["hw_oe"]) & 1))
            for b in data.get("bytes", []):
                cmd_queue.put(("byte", int(b) & 0xFF))
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)


def make_ui(rx=1, oe=1):
    # bsel=0 (16 clks/bit), scan=0 (1 clk/step) for snappy simulation
    return ((oe & 1) << 7) | (rx & 1)


@cocotb.test()
async def visual_simulator(dut):
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    url = f"http://127.0.0.1:{PORT}"
    print(f"\n=== TinyCharlie Visual Simulator running at {url} (Ctrl+C to stop) ===\n", flush=True)
    if OPEN_BROWSER:
        webbrowser.open(url)

    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    hw_oe = 1
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = make_ui(rx=1, oe=hw_oe)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)

    rx_count = 0
    cycles = 14

    async def step_clock():
        nonlocal rx_count, cycles
        await ClockCycles(dut.clk, 1)
        cycles += 1
        if (int(dut.uo_out.value) >> 3) & 1:
            rx_count += 1

    try:
        while not stop_event.is_set():
            # Drain queued UI commands and bit-bang real UART 8N1 into ui[0]
            while True:
                try:
                    kind, val = cmd_queue.get_nowait()
                except queue.Empty:
                    break
                if kind == "hw_oe":
                    hw_oe = val
                    dut.ui_in.value = make_ui(rx=1, oe=hw_oe)
                elif kind == "byte":
                    for bit in [0] + [(val >> i) & 1 for i in range(8)] + [1]:
                        dut.ui_in.value = make_ui(rx=bit, oe=hw_oe)
                        for _ in range(16):
                            await step_clock()
                    for _ in range(4):
                        await step_clock()

            # Simulate 1 full 8-phase frame (128 clocks) and sample real uio_out / uio_oe
            lit = [[0] * 8 for _ in range(8)]
            phases = [["Z"] * 8 for _ in range(8)]
            seen_active = [False] * 8

            for _ in range(128):
                await step_clock()
                oe = int(dut.uio_oe.value)
                out = int(dut.uio_out.value)
                ph = int(dut.uo_out.value) & 7

                highs = [p for p in range(8) if ((oe >> p) & 1) and ((out >> p) & 1)]
                lows = [p for p in range(8) if ((oe >> p) & 1) and not ((out >> p) & 1)]
                if highs:
                    a = highs[0]
                    for c in lows:
                        lit[a][c] += 1
                    if not seen_active[a]:
                        seen_active[a] = True
                        phases[a] = [
                            "H" if p == a else ("L" if p in lows else "Z")
                            for p in range(8)
                        ]
                elif not seen_active[ph]:
                    phases[ph] = ["Z"] * 8

            with shared_lock:
                shared_state["lit"] = lit
                shared_state["phases"] = phases
                shared_state["rx_count"] = rx_count
                shared_state["cycles"] = cycles

            time.sleep(0.025)
    finally:
        server.shutdown()
