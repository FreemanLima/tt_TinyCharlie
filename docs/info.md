<!---
This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

This tile is a **single-wire (UART) 8-line Charlieplexed LED matrix controller** capable of independently driving up to **56 LEDs** (`8 × 7`) using the 8 bidirectional pins (`uio[7:0]`), with global 4-bit PWM brightness control and configurable baud rate and scan speed.

### Charlieplexing & Scanning
The controller continuously scans through 8 phases (`phase = 0..7`):
- In phase `a`, pin `uio[a]` is driven **HIGH** (anode).
- Any pin `uio[c]` (`c != a`) whose stored LED bit `(a, c)` is `1` is driven **LOW** (cathode).
- All other `uio` pins are set to **Hi-Z** (`uio_oe = 0`).
- Both `uio_out` and `uio_oe` are registered on `clk` so pins transition cleanly without combinational glitches.

### Global PWM Brightness
Each phase slot is divided into 16 PWM steps (`pwm = 0..15`). Outputs are active while `pwm <= intensity` (and both hardware and software enables are high):
- `intensity = 0` → `1/16` duty (dimmest)
- `intensity = 7` → `8/16` duty (power-on default)
- `intensity = 15` → `16/16` duty (full brightness)

To blank the entire matrix (all `uio[7:0]` Hi-Z), either pull `ui[7]` LOW or send Command 3 with `b6 = 0`.

### Configuration Pins (`ui[7:0]`)
- **`ui[0]` — UART RX:** Standard 8N1 serial input (1 start bit, 8 data bits LSB-first, 1 stop bit, idle HIGH). Invalid stop bits and short start glitches are ignored.
- **`ui[3:1]` — Baud Select (`bsel`):** Sets the UART bit period to `16 × 2^bsel` clock cycles (`baud = clk / (16 × 2^bsel)`).

| `ui[3:1]` | Clocks / bit | Baud @ 10 MHz | Baud @ 14.7456 MHz |
| :---: | :---: | :---: | :---: |
| `0` | 16 | 625,000 | 921,600 |
| `1` | 32 | 312,500 | 460,800 |
| `2` | 64 | 156,250 | 230,400 |
| `3` | 128 | 78,125 | **115,200** |
| `4` | 256 | 39,062 | 57,600 |
| `5` | 512 | 19,531 *(~19,200)* | 28,800 |
| `6` | 1024 | 9,765 *(~9,600)* | 14,400 |
| `7` | 2048 | 4,882 | 7,200 |

- **`ui[6:4]` — Scan Speed (`scan`):** Sets each PWM step to `2^scan` clock cycles. One full 8-phase frame takes `128 × 2^scan` clocks (`f_frame = clk / (128 × 2^scan)`).

| `ui[6:4]` | Clocks / frame | Frame rate @ 10 MHz |
| :---: | :---: | :---: |
| `0` | 128 | 78.1 kHz |
| `3` | 1,024 | 9.77 kHz |
| `5` | 4,096 | 2.44 kHz |
| `6` | 8,192 | 1.22 kHz *(recommended)* |
| `7` | 16,384 | 610 Hz |

- **`ui[7]` — Output Enable:** `1` = normal operation, `0` = all `uio[7:0]` forced Hi-Z.

### Serial Byte Protocol
Every operation is a single byte `[b7 b6 | b5 b4 b3 | b2 b1 b0]`:

- **LED Write (`b[5:3] != b[2:0]`, 56 LEDs):**
  - `b[7:6]`: `00` = LED OFF, any non-zero (`01`, `10`, `11`) = LED ON
  - `b[5:3]`: Anode line (`0..7`)
  - `b[2:0]`: Cathode line (`0..7`)
- **Commands (`b[5:3] == b[2:0]`, the 8 unused diagonal addresses):**
  - `cmd = b[5:3]`, `data = b[7:6]`:

| `cmd` | Low 6 bits (`b[5:0]`) | Action |
| :---: | :---: | :--- |
| `0` | `0x00` | Set global `intensity[1:0] = data` |
| `1` | `0x09` | Set global `intensity[3:2] = data` |
| `2` | `0x12` | Fill all LEDs (`data != 0` = all ON, `data == 0` = clear all) |
| `3` | `0x1B` | Software output enable = `b6` (`1` = ON, `0` = all Hi-Z) |
| `4..7` | `0x24..0x3F` | Reserved (ignored) |

### Debug Outputs (`uo[3:0]`)
- `uo[2:0]`: Current scan phase (`0..7`).
- `uo[3]`: Single-clock pulse whenever a valid UART byte is received.

## How to test

1. Set the project clock to **10 MHz** (or **14.7456 MHz** for exact standard UART baud rates like 115,200).
2. Configure the input pins:
   - At 10 MHz: `ui[3:1] = 6` (~9,600 baud), `ui[6:4] = 6` (1.22 kHz refresh), `ui[7] = 1` (output enable).
   - At 14.7456 MHz: `ui[3:1] = 3` (115,200 baud), `ui[6:4] = 6` (~1.8 kHz refresh), `ui[7] = 1`.
3. Hold `ui[0]` HIGH when idle, release reset (`rst_n = 1`), and send 8N1 UART bytes to `ui[0]`:
   - `0x41` — turn ON LED at anode `0`, cathode `1`
   - `0x01` — turn OFF LED at anode `0`, cathode `1`
   - `0x52` — turn ON all 56 LEDs
   - `0x12` — clear all 56 LEDs
   - `0xC0`, then `0xC9` — set global intensity to `15` (max)
   - `0x1B` — software blank (all `uio` pins Hi-Z); `0x5B` — re-enable

Example helper functions (Python / MicroPython on the Tiny Tapeout demo board):

```python
def led_byte(anode, cathode, on=True):
    assert anode != cathode
    return ((1 if on else 0) << 6) | (anode << 3) | cathode

def cmd_byte(cmd, data):
    return ((data & 3) << 6) | (cmd << 3) | cmd

def set_intensity(level):  # 0..15
    return bytes([cmd_byte(0, level & 3), cmd_byte(1, (level >> 2) & 3)])
```

## External hardware

- **8-line Charlieplexed LED matrix** (up to 56 LEDs) connected to `uio[7:0]`, with one current-limiting series resistor on each of the 8 lines. Note that current flows through two resistors in series (anode line + cathode line) and up to 7 cathodes may sink current from one active anode simultaneously, so size the resistors to stay within the Tiny Tapeout GPIO pin current limit.
- **Microcontroller or USB-UART adapter** (e.g., the Tiny Tapeout demo board RP2040, Arduino, or ESP32) wired to `ui[0]` (RX) and GND.
