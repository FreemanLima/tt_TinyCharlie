/*
 * Single-wire 8x8 Charlieplex LED controller
 * SPDX-License-Identifier: Apache-2.0
 *
 * uio[7:0]  : the 8 charlieplex lines (each is driven high, driven low or Hi-Z)
 * ui[0]     : serial in (UART 8N1, LSB first, idle high)
 * ui[3:1]   : baud select, bit period = 16 << sel clocks
 * ui[6:4]   : scan speed, PWM step = 2^sel clocks
 * ui[7]     : output enable (1 = LEDs on, 0 = all lines Hi-Z)
 *
 * Byte format (LSB first on the wire):
 *   LED write:  b[7:6] != 0 -> on, 0 -> off, b[5:3] = anode line, b[2:0] = cathode line
 *               (anode != cathode -> 56 real LEDs)
 *   Command:    anode == cathode (8 diagonal codes), b[7:6] = data
 *               cmd 0: global intensity bits [1:0]
 *               cmd 1: global intensity bits [3:2]   (0..15, default 7)
 *               cmd 2: fill every LED (data != 0 -> all on, 0 -> clear)
 *               cmd 3: output enable = b6   (ANDed with ui[7])
 *               cmd 4-7: reserved
 *   Bit period = (16 << ui[3:1]) clocks; PWM step = 2^ui[6:4] clocks. */

`default_nettype none

module tt_um_charlieplex (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  // ---------------------------------------------------------------- UART RX
  reg [1:0]  rx_sync;
  reg        busy;
  reg [3:0]  bitn;       // 0 = start bit, 1..8 = data, 9 = stop
  reg [10:0] bcnt;
  reg [7:0]  shreg;
  reg        rx_valid;

  wire [2:0]  bsel   = ui_in[3:1];
  wire [10:0] period = (11'd16 << bsel) - 11'd1;
  wire [10:0] half   = (11'd8  << bsel) - 11'd1;

  always @(posedge clk) begin
    rx_sync  <= {rx_sync[0], ui_in[0]};
    rx_valid <= 1'b0;
    if (!rst_n) begin
      rx_sync <= 2'b11;
      busy    <= 1'b0;
    end else if (!busy) begin
      if (!rx_sync[1]) begin  // start edge
        busy <= 1'b1;
        bitn <= 4'd0;
        bcnt <= half;
      end
    end else if (bcnt != 0) begin
      bcnt <= bcnt - 11'd1;
    end else begin
      bcnt <= period;
      bitn <= bitn + 4'd1;
      if (bitn == 4'd0) begin
        if (rx_sync[1]) busy <= 1'b0;  // false start
      end else if (bitn == 4'd9) begin
        busy     <= 1'b0;
        rx_valid <= rx_sync[1];        // good stop bit
      end else begin
        shreg <= {rx_sync[1], shreg[7:1]};
      end
    end
  end

  // ------------------------------------------------------------ LED storage
  // 1 bit per cell, cell index = {anode, cathode}
  reg [63:0] mat;
  reg [3:0]  intensity;
  reg        en_cmd;

  wire [2:0] a_sel   = shreg[5:3];
  wire [2:0] c_sel   = shreg[2:0];
  wire       is_cmd  = (a_sel == c_sel);  // diagonal "cells" are commands
  wire       data    = |shreg[7:6];       // any non-zero data = on
  wire       do_fill = rx_valid && is_cmd && (a_sel == 3'd2);

  always @(posedge clk) begin
    if (!rst_n || do_fill) begin
      // reset clears, "fill" command fills (shares the same mux)
      mat <= {64{rst_n & data}};
    end else if (rx_valid && !is_cmd) begin
      mat[shreg[5:0]] <= data;
    end
    if (!rst_n) begin
      intensity <= 4'd7;
      en_cmd    <= 1'b1;
    end else if (rx_valid && is_cmd) begin
      case (a_sel)
        3'd0: intensity[1:0] <= shreg[7:6];
        3'd1: intensity[3:2] <= shreg[7:6];
        3'd3: en_cmd <= shreg[6];
        default: ;
      endcase
    end
  end
  // ------------------------------------------------------------------- scan
  reg [7:0] pre;
  reg [3:0] pwm;
  reg [2:0] phase;
  reg [7:0] out_q, oe_q;

  wire [7:0] mask = ~(8'hFF << ui_in[6:4]);
  wire       tick = ((pre & mask) == 8'd0);

  always @(posedge clk) begin
    if (!rst_n) begin
      pre   <= 8'd0;
      pwm   <= 4'd0;
      phase <= 3'd0;
    end else begin
      pre <= pre + 8'd1;
      if (tick) begin
        pwm <= pwm + 4'd1;
        if (pwm == 4'd15) phase <= phase + 3'd1;
      end
    end
  end

  wire [7:0] row = mat[{phase, 3'd0} +: 8];
  wire       on  = (pwm <= intensity) && en_cmd && ui_in[7];
  // registered outputs avoid glitches while lines change role
  always @(posedge clk) begin
    out_q <= 8'd1 << phase;
    oe_q  <= on ? (row | (8'd1 << phase)) : 8'd0;
  end
  assign uio_out = out_q;
  assign uio_oe  = oe_q;
  assign uo_out  = {4'd0, rx_valid, phase};

  wire _unused = &{ena, uio_in, 1'b0};

endmodule
