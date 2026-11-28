import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles


def led(a, c, on):
    return ((1 if on else 0) << 6) | (a << 3) | c


def cmd(n, data):
    return ((data & 3) << 6) | (n << 3) | n


def make_ui(rx=1, bsel=0, scan=0, oe=1):
    return ((oe & 1) << 7) | ((scan & 7) << 4) | ((bsel & 7) << 1) | (rx & 1)


async def set_rx(dut, val):
    dut.ui_in.value = (int(dut.ui_in.value) & ~1) | (val & 1)


async def send(dut, byte, bit_clks=16, gap_clks=0):
    """Send 1 UART 8N1 byte (LSB first). gap_clks=0 tests back-to-back frames."""
    for b in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
        await set_rx(dut, b)
        await ClockCycles(dut.clk, bit_clks)
    if gap_clks:
        await ClockCycles(dut.clk, gap_clks)


async def reset(dut, bsel=0, scan=0, oe=1):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = make_ui(rx=1, bsel=bsel, scan=scan, oe=oe)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)


async def measure_matrix(dut, frames=1, scan=0):
    """
    Virtual 8x8 charlieplex LED electrical model.
    Checks every clock cycle that:
      - at most one pin is driven HIGH (no short/fight)
      - LED (a, c) is lit iff pin a is driven HIGH and pin c is driven LOW
    Returns (lit[a][c], driven_pins_total).
    """
    step = 1 << scan
    clks = frames * 8 * 16 * step
    lit = [[0] * 8 for _ in range(8)]
    oe_total = 0

    for _ in range(clks):
        await ClockCycles(dut.clk, 1)
        oe = int(dut.uio_oe.value)
        out = int(dut.uio_out.value)
        oe_total += bin(oe).count("1")

        highs = [p for p in range(8) if ((oe >> p) & 1) and ((out >> p) & 1)]
        lows = [p for p in range(8) if ((oe >> p) & 1) and not ((out >> p) & 1)]

        assert len(highs) <= 1, f"Multiple pins driven HIGH simultaneously: {highs}"
        if highs:
            a = highs[0]
            for c in lows:
                lit[a][c] += 1
        else:
            assert len(lows) == 0, f"Cathodes driven LOW with no anode HIGH: {lows}"

    return lit, oe_total


@cocotb.test()
async def test_all_56_leds(dut):
    """Verify every single one of the 56 LEDs turns on/off with zero crosstalk."""
    await reset(dut)
    await send(dut, cmd(0, 3))  # intensity = 15 (16/16)
    await send(dut, cmd(1, 3))
    await send(dut, cmd(2, 0))  # clear all

    for a in range(8):
        for c in range(8):
            if a == c:
                continue
            await send(dut, led(a, c, 1))
            await ClockCycles(dut.clk, 3)
            lit, _ = await measure_matrix(dut, frames=1)
            for ia in range(8):
                for ic in range(8):
                    if ia == ic:
                        assert lit[ia][ic] == 0
                    elif ia == a and ic == c:
                        assert lit[ia][ic] == 16, f"LED ({a},{c}) lit {lit[ia][ic]}/16"
                    else:
                        assert lit[ia][ic] == 0, f"Crosstalk on ({ia},{ic}) when ({a},{c}) on"
            await send(dut, led(a, c, 0))

    # All should be off again
    await ClockCycles(dut.clk, 3)
    lit, _ = await measure_matrix(dut, frames=1)
    assert sum(sum(r) for r in lit) == 0


@cocotb.test()
async def test_back_to_back_and_uart_robustness(dut):
    """Test zero-gap back-to-back bytes, +-2.3% baud drift, false start, bad stop."""
    await reset(dut)
    await send(dut, cmd(0, 3))
    await send(dut, cmd(1, 3))
    await send(dut, cmd(2, 0))

    # Back-to-back checkerboard pattern (no idle gap between bytes)
    expected = [[0] * 8 for _ in range(8)]
    for a in range(8):
        for c in range(8):
            if a != c and ((a + c) & 1):
                expected[a][c] = 16
                await send(dut, led(a, c, 1), bit_clks=16, gap_clks=0)
    await ClockCycles(dut.clk, 4)
    lit, _ = await measure_matrix(dut, frames=1)
    assert lit == expected

    # Clear and test +-2.3% baud-rate mismatch at bsel=3 (nominal 128 clks/bit)
    await send(dut, cmd(2, 0))
    dut.ui_in.value = make_ui(rx=1, bsel=3, scan=0, oe=1)
    await ClockCycles(dut.clk, 4)
    await send(dut, led(0, 7, 1), bit_clks=125, gap_clks=0)  # -2.3% fast
    await send(dut, led(7, 0, 1), bit_clks=131, gap_clks=0)  # +2.3% slow
    await ClockCycles(dut.clk, 4)
    lit, _ = await measure_matrix(dut, frames=1)
    assert lit[0][7] == 16 and lit[7][0] == 16

    # False start glitch (short low pulse < half bit = 64 clks) must be ignored
    await set_rx(dut, 0)
    await ClockCycles(dut.clk, 20)
    await set_rx(dut, 1)
    await ClockCycles(dut.clk, 128)
    # Next real byte must still decode cleanly
    await send(dut, led(3, 4, 1), bit_clks=128, gap_clks=0)
    await ClockCycles(dut.clk, 4)
    lit, _ = await measure_matrix(dut, frames=1)
    assert lit[3][4] == 16

    # Bad stop bit must be ignored
    for b in [0] + [(led(1, 2, 1) >> i) & 1 for i in range(8)] + [0]:
        await set_rx(dut, b)
        await ClockCycles(dut.clk, 128)
    await set_rx(dut, 1)
    await ClockCycles(dut.clk, 256)
    lit, _ = await measure_matrix(dut, frames=1)
    assert lit[1][2] == 0


@cocotb.test()
async def test_all_intensities_enables_and_commands(dut):
    """Verify all 16 PWM intensity levels, software/hardware OE, and reserved cmds."""
    await reset(dut)
    await send(dut, cmd(2, 1))  # fill all on

    for level in range(16):
        await send(dut, cmd(0, level & 3))
        await send(dut, cmd(1, (level >> 2) & 3))
        await ClockCycles(dut.clk, 3)
        lit, _ = await measure_matrix(dut, frames=1)
        for a in range(8):
            for c in range(8):
                if a != c:
                    assert lit[a][c] == level + 1, f"level {level}: ({a},{c})={lit[a][c]}"

    # Reserved commands (4..7) must not corrupt LED state or intensity (still 15)
    for rcmd in (4, 5, 6, 7):
        await send(dut, cmd(rcmd, 2))
    await ClockCycles(dut.clk, 3)
    lit, _ = await measure_matrix(dut, frames=1)
    assert lit[0][1] == 16

    # Software disable (cmd 3, data=0) -> all lines Hi-Z
    await send(dut, cmd(3, 0))
    await ClockCycles(dut.clk, 3)
    lit, oe_total = await measure_matrix(dut, frames=1)
    assert oe_total == 0
    await send(dut, cmd(3, 1))

    # Hardware disable (ui[7] = 0) -> all lines Hi-Z
    dut.ui_in.value = make_ui(rx=1, bsel=0, scan=0, oe=0)
    await ClockCycles(dut.clk, 3)
    lit, oe_total = await measure_matrix(dut, frames=1)
    assert oe_total == 0
    dut.ui_in.value = make_ui(rx=1, bsel=0, scan=0, oe=1)

    # Clear all
    await send(dut, cmd(2, 0))
    await ClockCycles(dut.clk, 3)
    lit, _ = await measure_matrix(dut, frames=1)
    assert sum(sum(r) for r in lit) == 0


@cocotb.test()
async def test_all_baud_and_scan_speeds(dut):
    """Verify all 8 baud-select settings (0..7) and scan speeds + uo_out debug."""
    await reset(dut)
    await send(dut, cmd(0, 3))
    await send(dut, cmd(1, 3))

    # Test every baud setting 0..7
    for bsel in range(8):
        dut.ui_in.value = make_ui(rx=1, bsel=bsel, scan=0, oe=1)
        await ClockCycles(dut.clk, 4)
        a = bsel
        c = (bsel + 1) & 7
        await send(dut, led(a, c, 1), bit_clks=16 << bsel, gap_clks=0)
        await ClockCycles(dut.clk, 4)
        lit, _ = await measure_matrix(dut, frames=1)
        assert lit[a][c] == 16, f"bsel={bsel} failed to light ({a},{c})"

    # Test scan speeds 0..4 and verify uo_out[2:0] phase advances at 16 * 2^scan
    for scan in range(5):
        dut.ui_in.value = make_ui(rx=1, bsel=0, scan=scan, oe=1)
        await ClockCycles(dut.clk, 4)
        # Wait for a phase transition, then count clocks until the next transition
        p0 = int(dut.uo_out.value) & 7
        while (int(dut.uo_out.value) & 7) == p0:
            await ClockCycles(dut.clk, 1)
        p1 = int(dut.uo_out.value) & 7
        assert p1 == (p0 + 1) & 7
        clks = 0
        while (int(dut.uo_out.value) & 7) == p1:
            await ClockCycles(dut.clk, 1)
            clks += 1
        expected = 16 * (1 << scan)
        assert clks == expected, f"scan={scan}: phase lasted {clks} clks, expected {expected}"
