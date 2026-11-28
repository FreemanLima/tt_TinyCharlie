import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

BIT = 16  # ui[3:1]=0 -> 16 clocks per bit; ui[6:4]=0 -> PWM step = 1 clock


async def send(dut, byte):
    for b in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
        dut.ui_in.value = (int(dut.ui_in.value) & ~1) | b
        await ClockCycles(dut.clk, BIT)
    await ClockCycles(dut.clk, BIT)


def led(a, c, level):
    return (level << 6) | (a << 3) | c


def cmd(n, data):
    return (data << 6) | (n << 3) | n


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = 0x81  # output enabled, RX idle
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)


async def measure(dut, frames=4):
    """Return on-count per (phase, pin) over `frames` frames (128 clocks each)."""
    cnt = [[0] * 8 for _ in range(8)]
    total = [0] * 8
    for _ in range(frames * 128):
        await ClockCycles(dut.clk, 1)
        oe = int(dut.uio_oe.value)
        out = int(dut.uio_out.value)
        assert out & (out - 1) == 0 and out != 0, "exactly one line is driven high"
        ph = out.bit_length() - 1
        total[ph] += 1
        for p in range(8):
            if oe >> p & 1:
                cnt[ph][p] += 1
                if p != ph:
                    assert not (out >> p & 1)
    return cnt, total


@cocotb.test()
async def test_brightness_levels(dut):
    await reset(dut)
    await send(dut, cmd(0, 3))  # intensity low bits = 3
    await send(dut, cmd(1, 3))  # intensity high bits = 3 -> 15
    await send(dut, led(2, 5, 3))
    await send(dut, led(2, 6, 2))
    await send(dut, led(2, 7, 1))
    cnt, total = await measure(dut)
    t = total[2]
    dut._log.info(f"slot clocks {t}, counts {cnt[2]}")
    assert cnt[2][5] == t           # full
    assert cnt[2][6] == t // 4      # 4/16
    assert cnt[2][7] == t // 16     # 1/16
    for p in (0, 1, 3, 4):
        assert cnt[2][p] == 0       # Hi-Z
    for ph in (0, 1, 3, 4, 5, 6, 7):
        assert sum(cnt[ph]) == cnt[ph][ph]


@cocotb.test()
async def test_global_intensity_and_commands(dut):
    await reset(dut)
    await send(dut, cmd(2, 3))  # fill all full
    await send(dut, cmd(0, 3))
    await send(dut, cmd(1, 3))
    cnt, total = await measure(dut)
    for a in range(8):
        for c in range(8):
            if a != c:
                assert cnt[a][c] == total[a], (a, c)

    await send(dut, cmd(0, 3))
    await send(dut, cmd(1, 0))  # intensity 3 -> 4/16
    cnt, total = await measure(dut)
    assert cnt[0][1] == total[0] // 4

    await send(dut, cmd(3, 0))  # disable -> all Hi-Z
    await ClockCycles(dut.clk, 3)
    cnt, total = await measure(dut)
    assert sum(sum(r) for r in cnt) == 0
    await send(dut, cmd(3, 1))

    await send(dut, cmd(2, 0))  # clear
    cnt, total = await measure(dut)
    for ph in range(8):
        assert sum(cnt[ph]) == cnt[ph][ph]


@cocotb.test()
async def test_bad_frames_ignored(dut):
    await reset(dut)
    await send(dut, cmd(2, 0))
    # byte with bad stop bit must be ignored
    for b in [0] + [(led(1, 2, 3) >> i) & 1 for i in range(8)] + [0]:
        dut.ui_in.value = (int(dut.ui_in.value) & ~1) | b
        await ClockCycles(dut.clk, BIT)
    dut.ui_in.value = int(dut.ui_in.value) | 1
    await ClockCycles(dut.clk, 4 * BIT)
    cnt, total = await measure(dut)
    assert cnt[1][2] == 0
