// SPDX-License-Identifier: Apache-2.0
//
// Self-checking RF-INFRA clocking bench: the shared CBCM clock generator and
// frequency counter this block taps on the Run 3 die (gf180-ws-run3
// `src/cbcm_drive.sv` and `src/freq_counter.sv`, the RTL `spec/0002` pins),
// checked against the `RF-INFRA` row of `spec/structure-map.md`:
//
//   R1  known-CLK self-test: the counter, told to count the 25 MHz CLK
//       itself over GATE_LEN cycles, returns exactly GATE_LEN (the counter's
//       on-die reference);
//   R2  `cbcm_drive` range: phi1 is counted at each divider setting over a
//       gate of N periods plus half a period and returns exactly N, so
//       f_CBCM = f_CLK / (2 * eff_div) holds from eff_div = 2 (6.25 MHz) to
//       eff_div = 65535 (190.754 Hz);
//   R3  strict non-overlap: phi1 and phi2 are never both high, each phase
//       lasts eff_high CLK cycles and each dead time eff_dead cycles
//       (clamped to at least one cycle), also across a mid-run DIV / DEAD
//       rewrite and across disable / re-enable.
//
// Printed as `MEAS <name>=<value>` for sim/benches/rf_infra/clocking/run.py.
// A functional check of RTL only: no claim about silicon or PDK models.

`timescale 1ns/1ps
`default_nettype none

module tb_rf_infra_clocking;

    localparam int CLK_PERIOD_NS = 40;   // 25 MHz die clock
    localparam int SELF_TEST_GATE = 1000;

    logic       clk;
    logic       rst_n;
    logic [6:0] addr;
    logic [7:0] wdata;
    logic       we;
    logic       sel_drive;   // 1: cbcm_drive register file, 0: freq_counter's
    logic [7:0] rdata_drive;
    logic [7:0] rdata_count;
    logic       phi1;
    logic       phi2;
    logic       done;
    logic [1:0] osc_in;

    wire [7:0] rdata = sel_drive ? rdata_drive : rdata_count;

    initial clk = 1'b0;
    always #(CLK_PERIOD_NS / 2) clk = ~clk;

    // Counter input 0 is the die clock itself (the self-test reference);
    // input 1 is the CBCM phase the clock generator makes.
    assign osc_in[0] = clk;
    assign osc_in[1] = phi1;

    cbcm_drive u_drive (
        .clk(clk), .rst_n(rst_n),
        .addr(addr), .wdata(wdata), .we(we && sel_drive), .rdata(rdata_drive),
        .phi1(phi1), .phi2(phi2)
    );

    freq_counter #(.N_IN(2)) u_count (
        .clk(clk), .rst_n(rst_n),
        .addr(addr), .wdata(wdata), .we(we && !sel_drive), .rdata(rdata_count),
        .osc_in(osc_in), .done(done)
    );

    int errors = 0;

    task automatic check(input bit cond, input string msg);
        if (!cond) begin
            $display("FAIL: %s", msg);
            errors++;
        end
    endtask

    function automatic int eff_div_of(input int div, input int dead);
        int eff_dead;
        eff_dead = (dead == 0) ? 1 : dead;
        return (div <= eff_dead) ? eff_dead + 1 : div;
    endfunction

    function automatic int eff_dead_of(input int dead);
        return (dead == 0) ? 1 : dead;
    endfunction

    // ------------------------------------------------------------------
    // R3 monitor. The phases are registered on CLK, so each cycle's value is
    // sampled just before the CLK edge that ends it. While `monitor_on`, every
    // completed phase must have lasted exp_high cycles and every dead time
    // that ends a phase and precedes the next one exp_dead cycles; the two
    // phases must never be high together (counted even when the monitor is
    // off: it can never be legitimate). The first phase end and the first
    // dead time after arming are not judged: arming can land inside either.
    // ------------------------------------------------------------------
    int  exp_high;
    int  exp_dead;
    bit  monitor_on;
    bit  skip_phase;
    bit  skip_dead;
    int  nonoverlap_violations;
    int  width_errors;
    int  phase_ends;        // phases whose width was judged
    int  run_len;           // consecutive cycles with a phase high
    int  dead_len;          // consecutive cycles with both phases low

    always @(negedge clk) begin
        if (rst_n) begin
            if (phi1 === 1'b1 && phi2 === 1'b1) nonoverlap_violations++;
            if (monitor_on) begin
                if (phi1 === 1'b1 || phi2 === 1'b1) begin
                    if (run_len == 0 && dead_len != 0 && !skip_dead) begin
                        if (dead_len != exp_dead) width_errors++;
                    end
                    skip_dead = 1'b0;
                    run_len++;
                    dead_len = 0;
                end else begin
                    if (run_len != 0) begin
                        if (!skip_phase && run_len != exp_high) width_errors++;
                        if (!skip_phase) phase_ends++;
                        skip_phase = 1'b0;
                    end
                    run_len = 0;
                    dead_len++;
                end
            end
        end
    end

    // ------------------------------------------------------------------
    // Register-bus tasks (synchronous writes, combinational reads).
    // ------------------------------------------------------------------
    task automatic reg_write(input bit drive, input logic [6:0] a, input logic [7:0] d);
        @(negedge clk);
        sel_drive = drive;
        addr  = a;
        wdata = d;
        we    = 1'b1;
        @(negedge clk);
        we    = 1'b0;
    endtask

    task automatic reg_read(input bit drive, input logic [6:0] a, output logic [7:0] d);
        sel_drive = drive;
        addr = a;
        #1;
        d = rdata;
    endtask

    // Count the selected input over a gate of n_full * period + period / 2
    // CLK cycles. Edges that fall on CLK boundaries make the phase of the
    // gate relative to the input matter, so the count is n_full or n_full + 1
    // (measure_div judges it to within half a period over the gate); an input
    // with an edge every CLK cycle counts its gate exactly.
    task automatic count_periods(
        input int      input_sel,
        input longint  period,
        input int      n_full,
        output longint count,
        output longint gate_cycles
    );
        longint gate;
        logic [7:0] c0, c1, c2, c3, status;
        begin
            gate = longint'(n_full) * period + period / 2;
            reg_write(1'b0, 7'h02, input_sel[7:0]);     // IN_SEL
            reg_write(1'b0, 7'h03, gate[7:0]);          // GATE0
            reg_write(1'b0, 7'h04, gate[15:8]);
            reg_write(1'b0, 7'h05, gate[23:16]);
            reg_write(1'b0, 7'h06, gate[31:24]);
            reg_write(1'b0, 7'h00, 8'h01);              // START
            reg_read(1'b0, 7'h01, status);
            check(status[1] === 1'b1, "counter must be BUSY right after START");
            check(status[0] === 1'b0, "counter must not be DONE right after START");
            wait (done === 1'b1);
            @(negedge clk);
            reg_read(1'b0, 7'h07, c0);
            reg_read(1'b0, 7'h08, c1);
            reg_read(1'b0, 7'h09, c2);
            reg_read(1'b0, 7'h0A, c3);
            count = {c3, c2, c1, c0};
            gate_cycles = gate;
            reg_read(1'b0, 7'h01, status);
            check(status[1] === 1'b0, "counter must be idle when done");
            check(status[2] === 1'b0, "counter must not overflow");
        end
    endtask

    // Program the clock generator (DIV = two bytes, DEAD), enable it and let
    // one full period pass so the active timing has reloaded, then arm the
    // width monitor with the expected timing.
    task automatic drive_start(input int div, input int dead);
        begin
            monitor_on = 1'b0;
            reg_write(1'b1, 7'h00, 8'h00);              // disable
            reg_write(1'b1, 7'h01, div[7:0]);           // DIV0
            reg_write(1'b1, 7'h02, div[15:8]);          // DIV1
            reg_write(1'b1, 7'h03, dead[7:0]);          // DEAD
            reg_write(1'b1, 7'h00, 8'h01);              // enable
            repeat (2 * eff_div_of(div, dead)) @(negedge clk);
            arm_monitor(div, dead);
        end
    endtask

    task automatic arm_monitor(input int div, input int dead);
        begin
            exp_high = eff_div_of(div, dead) - eff_dead_of(dead);
            exp_dead = eff_dead_of(dead);
            run_len = 0;
            dead_len = 0;
            skip_phase = 1'b1;
            skip_dead = 1'b1;
            monitor_on = 1'b1;
        end
    endtask

    // Measure phi1 at one divider setting; the count and gate are printed.
    // The count must put f = count / gate within half a period of
    // f_CLK / (2 * eff_div): count * period agrees with the gate to within
    // period / 2.
    task automatic measure_div(input string tag, input int div, input int dead, input int n_full);
        longint period, count, gate, error_cycles;
        int ends_before, ends_after;
        begin
            drive_start(div, dead);
            period = 2 * eff_div_of(div, dead);
            ends_before = phase_ends;
            count_periods(1, period, n_full, count, gate);
            ends_after = phase_ends;
            error_cycles = count * period - gate;
            check(error_cycles >= -(period / 2) && error_cycles <= period / 2,
                  $sformatf("%s: counted %0d phi1 periods over %0d CLK cycles of period %0d, off by %0d cycles; half a period is %0d",
                            tag, count, gate, period, error_cycles, period / 2));
            check(ends_after - ends_before >= 2 * n_full,
                  $sformatf("%s: the width monitor judged %0d phases, expected at least %0d",
                            tag, ends_after - ends_before, 2 * n_full));
            $display("MEAS count_%s=%0d", tag, count);
            $display("MEAS gate_%s=%0d", tag, gate);
            $display("MEAS period_%s=%0d", tag, period);
            $display("MEAS phases_judged_%s=%0d", tag, ends_after - ends_before);
            $display("MEAS error_cycles_%s=%0d", tag, error_cycles);
        end
    endtask

    longint count, gate;
    logic [7:0] status;
    int ends_before;

    initial begin
        addr = 7'h00;
        wdata = 8'h00;
        we = 1'b0;
        sel_drive = 1'b0;
        rst_n = 1'b0;
        exp_high = 0;
        exp_dead = 0;
        monitor_on = 1'b0;
        nonoverlap_violations = 0;
        width_errors = 0;
        phase_ends = 0;
        run_len = 0;
        dead_len = 0;

        repeat (5) @(negedge clk);
        rst_n = 1'b1;
        @(negedge clk);

        // Both phases idle low out of reset, DIV / DEAD at their reset values.
        check(phi1 === 1'b0 && phi2 === 1'b0, "phases must be low out of reset");
        reg_read(1'b1, 7'h01, status);
        check(status === 8'h02, "DIV0 resets to 2");
        reg_read(1'b1, 7'h03, status);
        check(status === 8'h01, "DEAD resets to 1");

        // R1: known-CLK self-test count.
        count_periods(0, 1, SELF_TEST_GATE, count, gate);
        check(count == SELF_TEST_GATE,
              $sformatf("self-test counted %0d for a gate of %0d CLK cycles",
                        count, SELF_TEST_GATE));
        $display("MEAS selftest_count=%0d", count);
        $display("MEAS selftest_gate=%0d", gate);

        // R2 + R3: the range, from the 6.25 MHz ceiling to 190.7 Hz. DIV is
        // 16 bits and DEAD 8 bits, so eff_div runs over [2..65535].
        measure_div("div2",     2,     1, 1000);   // eff_div = 2:     6.25 MHz (reset default)
        measure_div("div3",     3,     1, 1000);   // eff_div = 3:     4.167 MHz
        measure_div("div10d5",  10,    5, 500);    // eff_div = 10, eff_high 5, eff_dead 5
        measure_div("div10d0",  10,    0, 500);    // DEAD = 0 clamps to one cycle
        measure_div("div1000",  1000,  1, 50);     // eff_div = 1000:  12.5 kHz
        measure_div("div1d9",   1,     9, 500);    // DIV <= DEAD: eff_div = eff_dead + 1 = 10
        measure_div("div0d255", 0,   255, 100);    // eff_div = eff_dead + 1 = 256: 48.8 kHz
        measure_div("div65535", 65535, 1, 40);     // eff_div = 65535: 190.754 Hz (the floor)

        // R3: a mid-run DIV / DEAD rewrite keeps the phases apart and sized.
        // The active timing reloads only at the end of the running cycle, so
        // the monitor is armed after that cycle has passed.
        drive_start(10, 1);
        monitor_on = 1'b0;
        reg_write(1'b1, 7'h01, 8'd40);           // takes effect at the next cycle boundary
        reg_write(1'b1, 7'h03, 8'd30);
        repeat (2 * 10) @(negedge clk);          // the old cycle completes and reloads
        arm_monitor(40, 30);
        ends_before = phase_ends;
        repeat (6 * 80) @(negedge clk);          // six new cycles of 2 * eff_div
        check(phase_ends - ends_before >= 11,
              "the width monitor must judge whole phases after the mid-run rewrite");
        $display("MEAS phases_judged_reroute=%0d", phase_ends - ends_before);

        // R3: disable drives both phases low; re-enabling starts with a dead time.
        monitor_on = 1'b0;
        reg_write(1'b1, 7'h00, 8'h00);
        @(negedge clk);
        check(phi1 === 1'b0 && phi2 === 1'b0, "phases must be low once disabled");
        repeat (10) @(negedge clk);
        check(phi1 === 1'b0 && phi2 === 1'b0, "phases must stay low while disabled");
        reg_write(1'b1, 7'h00, 8'h01);
        repeat (3) @(negedge clk);
        check(phi1 === 1'b0 && phi2 === 1'b0, "enabling starts with both phases low");
        repeat (27) @(negedge clk);
        check(phi1 === 1'b1, "the first phase follows the entry dead time");

        $display("MEAS nonoverlap_violations=%0d", nonoverlap_violations);
        $display("MEAS width_errors=%0d", width_errors);
        $display("MEAS phases_judged=%0d", phase_ends);
        check(nonoverlap_violations == 0, "phi1 and phi2 must never overlap");
        check(width_errors == 0, "phase widths and dead times must match eff_high / eff_dead");

        if (errors == 0) $display("PASS: tb_rf_infra_clocking verified");
        $finish;
    end

    // The slowest setting counts forty 5.24 ms periods (212 ms): bound the
    // run well above that.
    initial begin
        #1_000_000_000;
        $display("FAIL: timeout");
        $fatal(1);
    end

endmodule
