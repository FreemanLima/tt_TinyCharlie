![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# TinyCharlie

Single-wire 8×8 (56-LED) Charlieplex matrix controller for **Tiny Tapeout** (`sky130A`, 1×1 tile).

**[Live Browser Simulator](https://htmlpreview.github.io/?https://github.com/FreemanLima/tt_TinyCharlie/blob/main/sim/index.html)** · **[3D GDS Viewer](https://freemanlima.github.io/tt_TinyCharlie/)** · **[Datasheet](docs/info.md)** · **[RTL](src/project.v)** · **[Testbench](test/test.py)**

---

## Overview

TinyCharlie drives up to **56 individually addressable LEDs** across the 8 bidirectional pins (`uio[7:0]`) using tri-state (`HIGH` / `LOW` / `Hi-Z`) Charlieplexing, controlled over a **single UART 8N1 input** (`ui[0]`).

Every LED write or control command fits in a single byte. The controller handles the 8-phase matrix scan, global 4-bit PWM dimming, and registered glitch-free output switching internally.

```mermaid
flowchart LR
    RX["ui[0] UART RX"] --> UART["UART 8N1<br/>bsel = ui[3:1]"]
    UART --> DEC["Byte Decoder"]
    DEC -->|"a != c"| MAT["56-LED State"]
    DEC -->|"a == c"| CFG["4-bit PWM & SW OE"]
    SCAN["Scan & PWM<br/>scan = ui[6:4]"] --> MUX["Row Mux"]
    MAT --> MUX
    CFG --> MUX
    OE["ui[7] HW OE"] --> MUX
    MUX --> IO["uio[7:0]<br/>H / L / Hi-Z"]
    SCAN --> DBG["uo[2:0] phase<br/>uo[3] rx_valid"]
```

---

## Pinout

| Pin | Dir | Name | Description |
| :--- | :---: | :--- | :--- |
| `ui[0]` | In | `rx` | UART 8N1 input (LSB-first, idle high) |
| `ui[3:1]` | In | `bsel` | Baud divider — bit period is `16 << bsel` clocks |
| `ui[6:4]` | In | `scan` | Scan prescaler — PWM step is `2^scan` clocks |
| `ui[7]` | In | `oe` | Hardware output enable (`0` forces all `uio` Hi-Z) |
| `uio[7:0]` | IO | `led[7:0]` | Charlieplex matrix lines (`HIGH`, `LOW`, or `Hi-Z`) |
| `uo[2:0]` | Out | `phase` | Active anode scan phase (`0..7`) |
| `uo[3]` | Out | `rx_valid` | Single-cycle pulse on valid UART byte |
| `uo[7:4]` | Out | — | Tied low |

---

## Serial Protocol

```
  7   6   5   4   3   2   1   0
+---+---+---+---+---+---+---+---+
| data  |   anode   |  cathode  |
+---+---+---+---+---+---+---+---+
```

- **LED write (`anode != cathode`, 56 LEDs):** `data != 0` turns the LED on; `data == 0` turns it off.
- **Commands (`anode == cathode`, 8 diagonal codes):** the 8 unused self-addressed slots act as commands with 2-bit payload `data`:

| `cmd` | Low 6 bits | Byte | Action |
| :---: | :---: | :--- | :--- |
| `0` | `0x00` | `(data << 6) \| 0x00` | Set `intensity[1:0]` |
| `1` | `0x09` | `(data << 6) \| 0x09` | Set `intensity[3:2]` (default `7`, range `0..15` → `1/16..16/16`) |
| `2` | `0x12` | `(data << 6) \| 0x12` | Fill all (`data != 0` = all on, `0` = clear) |
| `3` | `0x1B` | `(en << 6) \| 0x1B` | Software output enable (`1` = on, `0` = all Hi-Z) |
| `4..7` | `0x24..0x3F` | — | Reserved |

---

## Clock & Baud Settings

| `clk` | `ui[3:1]` (`bsel`) | Baud | `ui[6:4]` (`scan`) | Frame Rate |
| :--- | :---: | :--- | :---: | :--- |
| `10 MHz` | `6` | `9,765` (~9,600) | `6` | `1.22 kHz` |
| `10 MHz` | `5` | `19,531` (~19,200) | `6` | `1.22 kHz` |
| `14.7456 MHz` | `3` | `115,200` (exact) | `6` | `1.80 kHz` |

### MicroPython Example

```python
def led(a, c, on=True):
    assert a != c
    return ((1 if on else 0) << 6) | (a << 3) | c

def cmd(n, data):
    return ((data & 3) << 6) | (n << 3) | n

def intensity(level):  # 0..15
    return bytes([cmd(0, level & 3), cmd(1, (level >> 2) & 3)])

uart.write(intensity(15) + bytes([cmd(2, 0), led(2, 5, True)]))
```

---

## Simulation

- **Browser (no setup):** open the [live simulator](https://htmlpreview.github.io/?https://github.com/FreemanLima/tt_TinyCharlie/blob/main/sim/index.html) to toggle LEDs, inspect the 240-clock tri-state logic analyzer, decode UART frames, or single-step the clock.
- **Local RTL (Icarus Verilog + Cocotb):**
  ```bash
  # Automated test suite (all 56 LEDs, back-to-back UART, ±2.3% baud drift, all modes)
  cd test && make          # Linux / macOS / WSL
  python test/run_sim.py   # Windows

  # Live visual simulator backed directly by Icarus Verilog
  python test/visual_sim.py
  ```

Built for [Tiny Tapeout](https://tinytapeout.com) with [LibreLane](https://www.zerotoasiccourse.com/terminology/librelane/).
