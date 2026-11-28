"""Launch the interactive TinyCharlie live Verilog visual simulator.

Usage:
    python test/visual_sim.py
"""
import os
import sys
from pathlib import Path
from cocotb_tools.runner import get_runner

here = Path(__file__).resolve().parent

# Automatically add a local OSS CAD Suite install (~/tools/oss-cad-suite) to PATH if present
oss_root = Path.home() / "tools" / "oss-cad-suite"
for candidate in (oss_root / "bin", oss_root / "lib"):
    if candidate.is_dir() and str(candidate) not in os.environ.get("PATH", ""):
        os.environ["PATH"] = str(candidate) + os.pathsep + os.environ.get("PATH", "")

build_dir = here / "sim_build" / "visual"
build_dir.mkdir(parents=True, exist_ok=True)

# Lightweight testbench without FST waveform dumping so the live UI can run indefinitely
tb_visual = build_dir / "tb_visual.v"
tb_visual.write_text(
    """`default_nettype none
`timescale 1ns / 1ps
module tb_visual ();
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  tt_um_charlieplex user_project (
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );
endmodule
""",
    encoding="utf-8",
)

if "--no-browser" in sys.argv:
    os.environ["CHARLIE_NO_BROWSER"] = "1"

runner = get_runner("icarus")
runner.build(
    sources=[here.parent / "src" / "project.v", tb_visual],
    hdl_toplevel="tb_visual",
    build_dir=build_dir,
    always=True,
)
runner.test(
    hdl_toplevel="tb_visual",
    test_module="visual_tb",
    test_dir=here,
    build_dir=build_dir,
)
