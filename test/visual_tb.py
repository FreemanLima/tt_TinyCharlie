"""Cocotb backend + live web UI (LED matrix + real-time logic analyzer + UART decoder)."""
from collections import deque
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
<title>TinyCharlie — Live Verilog Simulator & Logic Analyzer</title>
<style>
  :root {
    --bg: #0d1117; --panel: #161b22; --border: #30363d;
    --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: system-ui, -apple-system, sans-serif;
    background: var(--bg); color: var(--text);
    display: flex; justify-content: center; padding: 18px;
  }
  .wrap { max-width: 1120px; width: 100%; display: grid; gap: 14px; }
  header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
  h1 { margin: 0; font-size: 1.3rem; }
  .badge { font-size: 0.78rem; padding: 3px 10px; border-radius: 999px; background: #1f6feb33; color: var(--accent); border: 1px solid #1f6feb66; }
  .top-grid { display: grid; grid-template-columns: auto 1fr; gap: 14px; align-items: start; }
  @media (max-width: 860px) { .top-grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 14px;
  }
  .card h2 {
    margin: 0 0 10px 0; font-size: 0.85rem; color: var(--muted);
    text-transform: uppercase; letter-spacing: 0.05em;
    display: flex; justify-content: space-between; align-items: center;
  }
  .grid {
    display: grid; grid-template-columns: 28px repeat(8, 42px);
    gap: 5px; align-items: center; justify-items: center; user-select: none;
  }
  .hdr { font-size: 0.72rem; color: var(--muted); font-family: monospace; }
  .hdr.active-ph { color: #7ee787; font-weight: bold; }
  .led {
    width: 36px; height: 36px; border-radius: 50%;
    border: 2px solid #30363d; background: #1c2128;
    cursor: pointer; transition: transform 0.08s;
    display: flex; align-items: center; justify-content: center;
    font-size: 0.62rem; color: rgba(255,255,255,0.4); font-family: monospace;
  }
  .led:hover { transform: scale(1.08); border-color: #6e7681; }
  .led.diag {
    background: transparent; border: 1px dashed #21262d; cursor: default;
    color: #30363d; font-size: 0.68rem;
  }
  .led.diag:hover { transform: none; border-color: #21262d; }
  .controls { display: grid; gap: 12px; }
  .row { display: flex; gap: 7px; flex-wrap: wrap; align-items: center; }
  button {
    background: #21262d; color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 11px; font-size: 0.82rem; cursor: pointer;
  }
  button:hover { background: #30363d; }
  button.active { background: #1f6feb; border-color: #58a6ff; }
  button.warn { border-color: #f8514966; color: #ff7b72; }
  input[type=range] { flex: 1; accent-color: #ff5533; }
  input[type=text] {
    background: #0d1117; color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 5px 8px; font-family: monospace; font-size: 0.82rem; width: 90px;
  }
  .pins {
    display: grid; grid-template-columns: 48px repeat(8, 1fr); gap: 3px;
    font-family: monospace; font-size: 0.72rem; text-align: center;
  }
  .pin { padding: 2px 0; border-radius: 4px; }
  .pin.H { background: #23863655; color: #7ee787; font-weight: bold; }
  .pin.L { background: #1f6feb55; color: #79c0ff; font-weight: bold; }
  .pin.Z { background: #21262d; color: #484f58; }
  .wave-wrap { width: 100%; overflow-x: auto; }
  canvas { display: block; width: 100%; height: 310px; background: #0d1117; border: 1px solid var(--border); border-radius: 8px; }
  .uart-table {
    width: 100%; border-collapse: collapse; font-family: monospace; font-size: 0.78rem;
  }
  .uart-table th, .uart-table td {
    text-align: left; padding: 5px 8px; border-bottom: 1px solid #21262d;
  }
  .uart-table th { color: var(--muted); font-weight: 600; }
  .uart-box { max-height: 155px; overflow-y: auto; background: #0d1117; border: 1px solid var(--border); border-radius: 8px; }
  .tag { padding: 1px 6px; border-radius: 4px; font-size: 0.72rem; }
  .tag.led { background: #23863644; color: #7ee787; }
  .tag.cmd { background: #d2992244; color: #e3b341; }
  .stat { font-size: 0.78rem; color: var(--muted); font-family: monospace; }
  .legend { font-size: 0.72rem; color: var(--muted); font-family: monospace; display: flex; gap: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>TinyCharlie — Live Verilog Simulator &amp; Logic Analyzer</h1>
    <span class="badge" id="status">Connecting...</span>
  </header>

  <div class="top-grid">
    <div class="card">
      <h2>8×8 Charlieplex Matrix (56 LEDs) <span class="stat" id="phNow">Phase 0</span></h2>
      <div class="grid" id="grid"></div>
      <div class="stat" style="margin-top:10px" id="stats">Click any LED to send a UART byte</div>
    </div>

    <div class="controls">
      <div class="card">
        <h2>Simulation Speed &amp; Stepping</h2>
        <div class="row" style="margin-bottom:8px">
          <button id="spdFast" class="active" onclick="setSpeed('fast')">Fast (Normal)</button>
          <button id="spdSlow" onclick="setSpeed('slow')">Slow (Readable)</button>
          <button id="spdUltra" onclick="setSpeed('ultra')">Ultra-Slow (1 clk)</button>
          <button id="spdPause" onclick="setSpeed('pause')">Pause</button>
        </div>
        <div class="row">
          <span class="stat">Manual Step:</span>
          <button onclick="stepClks(1)">+1 clk</button>
          <button onclick="stepClks(16)">+16 clks (1 bit / slot)</button>
          <button onclick="stepClks(128)">+128 clks (1 frame)</button>
        </div>
      </div>

      <div class="card">
        <h2>Matrix Controls &amp; Custom UART Byte</h2>
        <div class="row" style="margin-bottom:8px">
          <label for="intensity" style="font-size:0.82rem;min-width:94px">Intensity: <b id="ival">7</b>/15</label>
          <input id="intensity" type="range" min="0" max="15" value="7" />
        </div>
        <div class="row" style="margin-bottom:8px">
          <button onclick="sendBytes([0x52])">Fill All</button>
          <button onclick="sendBytes([0x12])">Clear</button>
          <button id="swBtn" class="active" onclick="toggleSw()">SW Enable: ON</button>
          <button id="hwBtn" class="active" onclick="toggleHw()">HW ui[7]: ON</button>
        </div>
        <div class="row" style="margin-bottom:8px">
          <span class="stat">Demos:</span>
          <button id="demoChase" onclick="toggleDemo('chase')">Chase</button>
          <button id="demoHeart" onclick="toggleDemo('heart')">Heart</button>
          <button id="demoRain" onclick="toggleDemo('rain')">Sparkle</button>
          <button class="warn" onclick="stopDemo()">Stop</button>
        </div>
        <div class="row">
          <span class="stat">Send Raw Hex:</span>
          <input id="rawHex" type="text" value="0x55" placeholder="0x55" />
          <button onclick="sendRaw()">Send Byte</button>
        </div>
      </div>

      <div class="card">
        <h2>Live uio[7:0] Tri-State Scan (H / L / Hi-Z)</h2>
        <div class="pins" id="pins"></div>
      </div>
    </div>
  </div>

  <div class="card">
    <h2>
      <span>Real-Time Signals (Last 240 Clocks)</span>
      <span class="legend">
        <span style="color:#f0883e">■ ui[0] UART RX</span>
        <span style="color:#d2a8ff">■ uo[3] rx_valid</span>
        <span style="color:#7ee787">■ HIGH</span>
        <span style="color:#79c0ff">■ LOW</span>
        <span style="color:#6e7681">┄ Hi-Z</span>
      </span>
    </h2>
    <div class="wave-wrap">
      <canvas id="wave" width="1060" height="310"></canvas>
    </div>
  </div>

  <div class="card">
    <h2>UART Messages (8N1 LSB-First → ui[0])</h2>
    <div class="uart-box">
      <table class="uart-table">
        <thead>
          <tr><th>Cycle</th><th>Hex</th><th>Binary [7:6 | 5:3 | 2:0]</th><th>Wire (Start · D0..D7 · Stop)</th><th>Type</th><th>Decoded Meaning</th></tr>
        </thead>
        <tbody id="uartBody"></tbody>
      </table>
    </div>
  </div>
</div>

<script>
const grid = document.getElementById('grid');
const pinsEl = document.getElementById('pins');
const uartBody = document.getElementById('uartBody');
const canvas = document.getElementById('wave');
const ctx = canvas.getContext('2d');

const ledEls = Array.from({length: 8}, () => Array(8).fill(null));
const rowHdrs = [];
const ledState = Array.from({length: 8}, () => Array(8).fill(false));
let swEn = true, hwEn = true, curSpeed = 'fast', demoTimer = null, demoKind = null, demoStep = 0;

// Build 8x8 matrix
grid.appendChild(Object.assign(document.createElement('div'), {className:'hdr', textContent:'A\\C'}));
for (let c = 0; c < 8; c++) {
  grid.appendChild(Object.assign(document.createElement('div'), {className:'hdr', textContent:'C'+c}));
}
for (let a = 0; a < 8; a++) {
  const rh = Object.assign(document.createElement('div'), {className:'hdr', textContent:'A'+a});
  grid.appendChild(rh);
  rowHdrs.push(rh);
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
        sendBytes([b]);
      };
    }
    grid.appendChild(d);
    ledEls[a][c] = d;
  }
}

async function postApi(payload) {
  await fetch('/api/send', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
}

async function sendBytes(bytes) {
  if (bytes.includes(0x52)) for (let a=0;a<8;a++) for (let c=0;c<8;c++) if (a!==c) ledState[a][c]=true;
  if (bytes.includes(0x12)) for (let a=0;a<8;a++) for (let c=0;c<8;c++) ledState[a][c]=false;
  await postApi({bytes});
}

function sendRaw() {
  const txt = document.getElementById('rawHex').value.trim();
  const val = parseInt(txt, txt.startsWith('0x') || txt.startsWith('0X') ? 16 : 16);
  if (!isNaN(val)) sendBytes([val & 0xFF]);
}

function setSpeed(mode) {
  curSpeed = mode;
  ['Fast','Slow','Ultra','Pause'].forEach(k => {
    document.getElementById('spd'+k).classList.toggle('active', k.toLowerCase() === mode);
  });
  postApi({speed: mode});
}

function stepClks(n) {
  setSpeed('pause');
  postApi({step: n});
}

document.getElementById('intensity').oninput = (e) => {
  const v = parseInt(e.target.value, 10);
  document.getElementById('ival').textContent = v;
  sendBytes([((v & 3) << 6) | 0x00, (((v >> 2) & 3) << 6) | 0x09]);
};

function toggleSw() {
  swEn = !swEn;
  const btn = document.getElementById('swBtn');
  btn.textContent = `SW Enable: ${swEn ? 'ON' : 'OFF'}`;
  btn.classList.toggle('active', swEn);
  sendBytes([swEn ? 0x5B : 0x1B]);
}

function toggleHw() {
  hwEn = !hwEn;
  const btn = document.getElementById('hwBtn');
  btn.textContent = `HW ui[7]: ${hwEn ? 'ON' : 'OFF'}`;
  btn.classList.toggle('active', hwEn);
  postApi({hw_oe: hwEn ? 1 : 0});
}

const ALL_LEDS = [];
for (let a = 0; a < 8; a++) for (let c = 0; c < 8; c++) if (a !== c) ALL_LEDS.push([a, c]);
const HEART = [[1,2],[1,5],[2,1],[2,3],[2,4],[2,6],[3,1],[3,6],[4,2],[4,5],[5,3],[5,4]];

function stopDemo() {
  if (demoTimer) clearInterval(demoTimer);
  demoTimer = null; demoKind = null;
  ['demoChase','demoHeart','demoRain'].forEach(id => document.getElementById(id).classList.remove('active'));
}

function toggleDemo(kind) {
  if (demoKind === kind) { stopDemo(); return; }
  stopDemo();
  demoKind = kind; demoStep = 0;
  document.getElementById({chase:'demoChase', heart:'demoHeart', rain:'demoRain'}[kind]).classList.add('active');
  if (kind === 'heart') {
    sendBytes([0x12, ...HEART.map(([a,c]) => (1<<6)|(a<<3)|c)]);
    demoTimer = setInterval(() => {
      const lvl = [3,5,8,11,14,15,14,11,8,5][demoStep++ % 10];
      document.getElementById('intensity').value = lvl;
      document.getElementById('ival').textContent = lvl;
      sendBytes([((lvl&3)<<6)|0x00, (((lvl>>2)&3)<<6)|0x09]);
    }, 200);
  } else if (kind === 'chase') {
    sendBytes([0x12]);
    demoTimer = setInterval(() => {
      const prev = ALL_LEDS[(demoStep + 55) % 56];
      const cur = ALL_LEDS[demoStep % 56];
      demoStep++;
      sendBytes([(prev[0]<<3)|prev[1], (1<<6)|(cur[0]<<3)|cur[1]]);
    }, 120);
  } else if (kind === 'rain') {
    sendBytes([0x12]);
    demoTimer = setInterval(() => {
      const [a, c] = ALL_LEDS[Math.floor(Math.random() * 56)];
      const on = Math.random() > 0.45 ? 1 : 0;
      sendBytes([(on<<6)|(a<<3)|c]);
    }, 140);
  }
}

function drawWaves(wave) {
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  if (!wave || wave.length < 2) return;

  const left = 84, right = W - 12, plotW = right - left;
  const rows = [
    {label: 'ui[0] RX', type: 'bit', idx: 1, color: '#f0883e'},
    {label: 'uo[3] val', type: 'bit', idx: 2, color: '#d2a8ff'},
    {label: 'phase', type: 'bus', idx: 3, color: '#58a6ff'},
    ...Array.from({length: 8}, (_, p) => ({label: `uio[${p}]`, type: 'tri', pin: p}))
  ];
  const rowH = (H - 14) / rows.length;
  const n = wave.length;
  const dx = plotW / Math.max(n - 1, 1);

  ctx.font = '11px monospace';
  rows.forEach((r, ri) => {
    const yTop = 8 + ri * rowH + 3;
    const yBot = 8 + (ri + 1) * rowH - 5;
    const yMid = (yTop + yBot) / 2;

    // Row separator + label
    ctx.strokeStyle = '#1c2128';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(left, yBot + 4); ctx.lineTo(right, yBot + 4); ctx.stroke();
    ctx.fillStyle = r.color || '#8b949e';
    ctx.fillText(r.label, 8, yMid + 4);

    if (r.type === 'bit') {
      ctx.strokeStyle = r.color;
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const x = left + i * dx;
        const y = wave[i][r.idx] ? yTop : yBot;
        if (i === 0) ctx.moveTo(x, y);
        else {
          const prevY = wave[i - 1][r.idx] ? yTop : yBot;
          if (prevY !== y) ctx.lineTo(x, prevY);
          ctx.lineTo(x, y);
        }
      }
      ctx.stroke();
    } else if (r.type === 'bus') {
      let start = 0;
      for (let i = 1; i <= n; i++) {
        if (i === n || wave[i][3] !== wave[start][3]) {
          const x0 = left + start * dx, x1 = left + i * dx;
          ctx.strokeStyle = '#58a6ff88';
          ctx.lineWidth = 1.2;
          ctx.strokeRect(x0, yTop, Math.max(x1 - x0, 1), yBot - yTop);
          if (x1 - x0 > 14) {
            ctx.fillStyle = '#79c0ff';
            ctx.fillText('P' + wave[start][3], x0 + 3, yMid + 4);
          }
          start = i;
        }
      }
    } else if (r.type === 'tri') {
      for (let i = 0; i < n - 1; i++) {
        const oe = (wave[i][5] >> r.pin) & 1;
        const out = (wave[i][4] >> r.pin) & 1;
        const x0 = left + i * dx, x1 = left + (i + 1) * dx;
        ctx.beginPath();
        if (!oe) {
          ctx.strokeStyle = '#484f58';
          ctx.lineWidth = 1.2;
          ctx.setLineDash([2, 2]);
          ctx.moveTo(x0, yMid); ctx.lineTo(x1, yMid);
        } else if (out) {
          ctx.strokeStyle = '#7ee787';
          ctx.lineWidth = 2.0;
          ctx.setLineDash([]);
          ctx.moveTo(x0, yTop); ctx.lineTo(x1, yTop);
        } else {
          ctx.strokeStyle = '#79c0ff';
          ctx.lineWidth = 2.0;
          ctx.setLineDash([]);
          ctx.moveTo(x0, yBot); ctx.lineTo(x1, yBot);
        }
        ctx.stroke();
      }
      ctx.setLineDash([]);
    }
  });
}

async function poll() {
  try {
    const r = await fetch('/api/state');
    const s = await r.json();

    // Highlight active scan phase row
    document.getElementById('phNow').textContent = `Phase ${s.cur_phase}`;
    rowHdrs.forEach((h, idx) => h.classList.toggle('active-ph', idx === s.cur_phase));

    let litCount = 0;
    for (let a = 0; a < 8; a++) {
      for (let c = 0; c < 8; c++) {
        if (a === c) continue;
        const duty = s.lit[a][c] / 16.0;
        const instant = s.instant[a][c];
        const el = ledEls[a][c];
        if (duty > 0 || instant) {
          if (duty > 0) litCount++;
          const d = Math.max(duty, instant ? 0.9 : 0);
          const alpha = 0.25 + 0.75 * d;
          const glow = Math.round(4 + 18 * d);
          el.style.background = `rgba(255, 68, 34, ${alpha.toFixed(2)})`;
          el.style.borderColor = instant && curSpeed !== 'fast' ? '#7ee787' : `rgba(255, 160, 120, ${alpha.toFixed(2)})`;
          el.style.boxShadow = `0 0 ${glow}px rgba(255, 68, 34, ${(0.85 * d).toFixed(2)})`;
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
      `Lit: ${litCount}/56 · Valid UART bytes: ${s.rx_count} · Cycle: ${s.cycles} · TX queue: ${s.tx_pending} bits`;

    // Live tri-state table
    let html = '<div class="hdr">Phase</div>';
    for (let p = 0; p < 8; p++) html += `<div class="hdr">uio${p}</div>`;
    for (let ph = 0; ph < 8; ph++) {
      html += `<div class="hdr${ph===s.cur_phase?' active-ph':''}">P${ph}</div>`;
      for (let p = 0; p < 8; p++) {
        const st = s.phases[ph][p];
        html += `<div class="pin ${st}">${st}</div>`;
      }
    }
    pinsEl.innerHTML = html;

    // Draw real-time oscilloscope
    drawWaves(s.wave);

    // Render decoded UART message log
    uartBody.innerHTML = s.uart_msgs.map(m => `
      <tr>
        <td>${m.cycle}</td>
        <td><b>${m.hex}</b></td>
        <td>${m.bin}</td>
        <td>${m.wire}</td>
        <td><span class="tag ${m.kind}">${m.kind.toUpperCase()}</span></td>
        <td>${m.desc}</td>
      </tr>
    `).join('');

    document.getElementById('status').textContent = `Live · ${s.speed.toUpperCase()} · Icarus Verilog + Cocotb`;
  } catch (e) {
    document.getElementById('status').textContent = 'Disconnected';
  }
}

setInterval(poll, 75);
poll();
</script>
</body>
</html>
"""

cmd_queue = queue.Queue()
shared_lock = threading.Lock()
shared_state = {
    "lit": [[0] * 8 for _ in range(8)],
    "instant": [[0] * 8 for _ in range(8)],
    "phases": [["Z"] * 8 for _ in range(8)],
    "cur_phase": 0,
    "rx_count": 0,
    "cycles": 0,
    "tx_pending": 0,
    "speed": "fast",
    "wave": [],
    "uart_msgs": [],
}
stop_event = threading.Event()


def decode_uart_byte(b, cycle):
    d = (b >> 6) & 3
    a = (b >> 3) & 7
    c = b & 7
    bits_lsb = "".join(str((b >> i) & 1) for i in range(8))
    wire = f"0 · {bits_lsb} · 1"
    bin_fmt = f"{d:02b} | {a:03b} | {c:03b}"
    if a != c:
        kind = "led"
        desc = f"LED(A{a}, C{c}) → {'ON' if d else 'OFF'}"
    else:
        kind = "cmd"
        if a == 0:
            desc = f"CMD 0: intensity[1:0] = {d}"
        elif a == 1:
            desc = f"CMD 1: intensity[3:2] = {d}"
        elif a == 2:
            desc = f"CMD 2: {'Fill all ON' if d else 'Clear all'}"
        elif a == 3:
            desc = f"CMD 3: SW Enable = {'ON' if (d & 1) else 'OFF (Hi-Z)'}"
        else:
            desc = f"CMD {a}: Reserved (ignored)"
    return {
        "cycle": cycle,
        "hex": f"0x{b:02X}",
        "bin": bin_fmt,
        "wire": wire,
        "kind": kind,
        "desc": desc,
    }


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
            if "speed" in data:
                cmd_queue.put(("speed", str(data["speed"])))
            if "step" in data:
                cmd_queue.put(("step", int(data["step"])))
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
    speed = "fast"
    step_budget = 0

    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = make_ui(rx=1, oe=hw_oe)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)

    rx_count = 0
    cycles = 14
    tx_queue = deque()          # elements: [bit_val, remaining_clks]
    wave = deque(maxlen=240)    # [cycle, rx, rx_valid, phase, uio_out, uio_oe]
    uart_msgs = deque(maxlen=20)
    frame_hist = deque(maxlen=128)  # list of (a, lows) per clock for sliding 128-clk PWM window
    phases = [["Z"] * 8 for _ in range(8)]
    instant = [[0] * 8 for _ in range(8)]
    cur_phase = 0

    async def step_one_clock():
        nonlocal rx_count, cycles, cur_phase, instant
        if tx_queue:
            rx_bit = tx_queue[0][0]
            tx_queue[0][1] -= 1
            if tx_queue[0][1] <= 0:
                tx_queue.popleft()
        else:
            rx_bit = 1

        dut.ui_in.value = make_ui(rx=rx_bit, oe=hw_oe)
        await ClockCycles(dut.clk, 1)
        cycles += 1

        uo = int(dut.uo_out.value)
        oe = int(dut.uio_oe.value)
        out = int(dut.uio_out.value)
        rx_val = (uo >> 3) & 1
        cur_phase = uo & 7
        if rx_val:
            rx_count += 1

        wave.append([cycles, rx_bit, rx_val, cur_phase, out, oe])

        highs = [p for p in range(8) if ((oe >> p) & 1) and ((out >> p) & 1)]
        lows = [p for p in range(8) if ((oe >> p) & 1) and not ((out >> p) & 1)]
        instant = [[0] * 8 for _ in range(8)]
        if highs:
            a = highs[0]
            frame_hist.append((a, lows))
            for c in lows:
                instant[a][c] = 1
            phases[a] = ["H" if p == a else ("L" if p in lows else "Z") for p in range(8)]
        else:
            frame_hist.append((-1, ()))
            phases[cur_phase] = ["Z"] * 8

    def publish_state():
        lit = [[0] * 8 for _ in range(8)]
        for a, lows in frame_hist:
            if a >= 0:
                for c in lows:
                    lit[a][c] += 1
        with shared_lock:
            shared_state["lit"] = lit
            shared_state["instant"] = instant
            shared_state["phases"] = [row[:] for row in phases]
            shared_state["cur_phase"] = cur_phase
            shared_state["rx_count"] = rx_count
            shared_state["cycles"] = cycles
            shared_state["tx_pending"] = len(tx_queue)
            shared_state["speed"] = speed
            shared_state["wave"] = list(wave)
            shared_state["uart_msgs"] = list(uart_msgs)

    try:
        while not stop_event.is_set():
            while True:
                try:
                    kind, val = cmd_queue.get_nowait()
                except queue.Empty:
                    break
                if kind == "hw_oe":
                    hw_oe = val
                elif kind == "speed":
                    speed = val
                elif kind == "step":
                    step_budget += val
                elif kind == "byte":
                    uart_msgs.appendleft(decode_uart_byte(val, cycles))
                    for bit in [0] + [(val >> i) & 1 for i in range(8)] + [1]:
                        tx_queue.append([bit, 16])
                    tx_queue.append([1, 4])

            if speed == "fast":
                # Run enough clocks to drain any queued bytes + 1 full 128-clock frame
                clks = 128
                if tx_queue:
                    clks = sum(item[1] for item in tx_queue) + 128
                for _ in range(clks):
                    await step_one_clock()
                publish_state()
                time.sleep(0.025)
            elif speed == "slow":
                for _ in range(8):
                    await step_one_clock()
                publish_state()
                time.sleep(0.08)
            elif speed == "ultra":
                await step_one_clock()
                publish_state()
                time.sleep(0.12)
            else:  # pause
                if step_budget > 0:
                    run_n = min(step_budget, 128)
                    step_budget -= run_n
                    for _ in range(run_n):
                        await step_one_clock()
                publish_state()
                time.sleep(0.05)
    finally:
        server.shutdown()
