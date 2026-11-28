![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# TinyCharlie — Single-Wire 8×8 Charlieplex LED Controller

A compact **1×1 tile** Tiny Tapeout ASIC (`sky130A`) that drives up to **56 Charlieplexed LEDs** (`8 × 7`) over a **single UART wire**, with global 4-bit PWM brightness control, configurable baud rate, and adjustable scan speed.

> 🚀 **[Launch Live Browser Simulator (No Download!)](https://htmlpreview.github.io/?https://github.com/FreemanLima/tt_TinyCharlie/blob/main/sim/index.html)**
> 📄 **[Full Project Datasheet (`docs/info.md`)](docs/info.md)** · 🛠️ **[RTL Source (`src/project.v`)](src/project.v)** · 🧪 **[Cocotb Testbench (`test/test.py`)](test/test.py)**

---

## ✨ Features

- **56 Individually Addressable LEDs** on the 8 bidirectional pins (`uio[7:0]`), using true tri-state (`HIGH` / `LOW` / `Hi-Z`) Charlieplexing.
- **Single-Wire UART 8N1 Interface** on `ui[0]` — 1 byte per LED write or command, supporting zero-gap back-to-back frames and ±2%+ clock tolerance.
- **Global 4-Bit PWM Brightness** (`1/16` to `16/16` duty) + instant hardware (`ui[7]`) and software blanking.
- **Configurable Timing:** 8 selectable baud-rate dividers (`ui[3:1]`) and 8 scan-speed prescalers (`ui[6:4]`).
- **Glitch-Free Registered Outputs:** `uio_out` and `uio_oe` are both registered on `clk` so lines switch cleanly between anode, cathode, and Hi-Z.
- **Fits in 1×1 Tiny Tapeout Tile:** Verified through full LibreLane GDS hardening, precheck, and sky130 gate-level simulation (`gl_test`).

---

## 🏗️ Architecture

```mermaid
flowchart LR
    RX["ui[0] UART RX<br/>(8N1, LSB-first)"] --> UART["UART Receiver<br/>(bsel = ui[3:1])"]
    UART -->|"rx_valid + byte"| DEC["Command / LED<br/>Decoder"]
    DEC -->|"anode != cathode"| MAT["64-bit LED Matrix<br/>(56 active LEDs)"]
    DEC -->|"anode == cathode"| CFG["Global Intensity (4b)<br/>& Software OE"]
    SCAN["Scan & PWM Counter<br/>(scan = ui[6:4])"] -->|"phase [2:0]"| MUX["Row Mux &<br/>PWM Gate"]
    MAT --> MUX
    CFG --> MUX
    OE["ui[7] HW Enable"] --> MUX
    MUX -->|"registered"| IO["uio[7:0]<br/>(HIGH / LOW / Hi-Z)"]
    SCAN --> DBG["uo[2:0] phase<br/>uo[3] rx_valid"]
```

---

## 📌 Pinout

| Pin | Direction | Function | Description |
| :--- | :---: | :--- | :--- |
| `ui[0]` | Input | `RX` | UART 8N1 serial input (LSB-first, idle HIGH) |
| `ui[3:1]` | Input | `bsel[2:0]` | Baud divider: bit period = `16 × 2^bsel` clocks |
| `ui[6:4]` | Input | `scan[2:0]` | Scan prescaler: PWM step = `2^scan` clocks |
| `ui[7]` | Input | `OE` | Hardware output enable (`1` = active, `0` = all `uio` Hi-Z) |
| `uio[7:0]` | Bidir | `LED[7:0]` | 8 Charlieplex matrix lines (`HIGH`, `LOW`, or `Hi-Z`) |
| `uo[2:0]` | Output | `phase[2:0]` | Current active anode scan phase (debug) |
| `uo[3]` | Output | `rx_valid` | 1-clock pulse on each valid received byte (debug) |
| `uo[7:4]` | Output | — | Unused (tied to `0`) |

---

## 📡 1-Byte Serial Protocol

Each UART byte is formatted as `[ b7 b6 | b5 b4 b3 | b2 b1 b0 ]`:

### 1. LED Write (`anode != cathode` → 56 LEDs)
| Bits | Field | Description |
| :---: | :--- | :--- |
| `b[7:6]` | `state` | `00` = OFF, any non-zero (`01`, `10`, `11`) = ON |
| `b[5:3]` | `anode` | Anode line (`0..7`) |
| `b[2:0]` | `cathode` | Cathode line (`0..7`, must differ from `anode`) |

### 2. Commands (`anode == cathode` → 8 diagonal addresses)
Since an LED cannot connect a pin to itself, the 8 diagonal addresses (`b[5:3] == b[2:0]`) are repurposed as commands with 2-bit payload `data = b[7:6]`:

| `cmd` | Low 6 bits | Byte formula | Action |
| :---: | :---: | :--- | :--- |
| `0` | `0x00` | `(data << 6) \| 0x00` | Set global `intensity[1:0] = data` |
| `1` | `0x09` | `(data << 6) \| 0x09` | Set global `intensity[3:2] = data` *(default `7`)* |
| `2` | `0x12` | `(data << 6) \| 0x12` | Fill all LEDs (`data != 0` = all ON, `0` = clear all) |
| `3` | `0x1B` | `(en << 6) \| 0x1B` | Software output enable (`1` = ON, `0` = all Hi-Z) |
| `4..7` | `0x24..0x3F` | — | Reserved (ignored) |

---

## ⚡ Quick Start

### Recommended Clock & Pin Settings
| Clock | `ui[3:1]` (`bsel`) | UART Baud | `ui[6:4]` (`scan`) | Refresh Rate |
| :---: | :---: | :---: | :---: | :---: |
| **10 MHz** | `6` | 9,765 *(~9,600)* | `6` | 1.22 kHz |
| **10 MHz** | `5` | 19,531 *(~19,200)* | `6` | 1.22 kHz |
| **14.7456 MHz** | `3` | **115,200** *(exact)* | `6` | 1.80 kHz |

### Python / MicroPython Example (Tiny Tapeout Demo Board)

```python
def led(anode, cathode, on=True):
    assert anode != cathode
    return ((1 if on else 0) << 6) | (anode << 3) | cathode

def cmd(n, data):
    return ((data & 3) << 6) | (n << 3) | n

def set_intensity(level):  # 0 (1/16) .. 15 (16/16)
    return bytes([cmd(0, level & 3), cmd(1, (level >> 2) & 3)])

# Example frame: max brightness, clear all, light LED (2, 5)
uart.write(set_intensity(15) + bytes([cmd(2, 0), led(2, 5, True)]))
```

---

## 🧪 Running the Simulation Locally

The Cocotb testbench in [`test/test.py`](test/test.py) includes a virtual 8×8 Charlieplex electrical model and verifies all 56 LEDs, zero-gap back-to-back UART frames, ±2.3% baud drift, false-start/bad-stop rejection, all 16 PWM intensity levels, hardware/software Hi-Z blanking, and all 8 baud/scan settings.

```bash
# Linux / macOS / WSL (with Icarus Verilog + cocotb)
cd test && make

# Windows (with OSS CAD Suite on PATH + cocotb)
python test/run_sim.py
```

---

## 🔌 About Tiny Tapeout

[Tiny Tapeout](https://tinytapeout.com) is an educational project that makes it easier and cheaper than ever to get digital and analog designs manufactured on a real chip using open-source EDA tools ([LibreLane](https://www.zerotoasiccourse.com/terminology/librelane/)).
