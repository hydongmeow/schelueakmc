# SK-AM64 dual Cortex-A53, FreeRTOS SMP — design notes

The scheduler-latency experiment running as a genuine SMP workload across both
Cortex-A53 cores of the AM6442 on the TI SK-AM64 starter kit.

This file explains why the port looks the way it does. The step-by-step
procedure (tools, build, flash, capture, validation) is in `README.md`.

This is the target that matches the paper's "multi-core RTOS scheduler" threat
model: the two A53s are cache-coherent and share one FreeRTOS scheduler, so a
task's placement and preemption are decided by a single runqueue that both the
victim and the observer live in. The R5F cores cannot offer that — see
`../PORTING.md`.

**Status (2026-09-15): runs on the SK-AM64B standalone from OSPI and has
produced two valid captures** in `captures/` (UART boot 90 s, OSPI boot
120 s): both cores report, all drop counters zero, time base cross-checked
against the RTOS tick to 0.00 %, task activation counts exactly as designed.
Bring-up found and fixed three things — the system counter is not enabled by
anything in an RTOS-only boot chain, one-line-per-context-switch logging
silently overran the log queue, and TI's am64x-sk `sbl_ospi` never sets the
bootloader's scratch buffer — see `../PORTING.md` §2.7–2.9, the header of
`experiment.c` and `sbl/README.md`.

## What is different from the single-core targets

Three changes are correctness fixes, not preferences:

1. **Per-core trace state.** The single-core ports keep one global
   `g_switch_out`. Under SMP both cores run `vTaskSwitchContext()` at once and
   overwrite each other's timestamp, producing wrong-but-plausible `L_ctxsw`.
2. **Explicit memory barriers.** ARMv8-A is weakly ordered; Cortex-M is not.
   The bare `volatile` ring buffer that is safe on the STM32 can publish a slot
   index before the slot contents are visible to the other core.
3. **Load scaling.** Utilisation 0.667 spread over two cores contends for
   nothing and the preemption channel goes silent. `EXPERIMENT_LOAD_SCALE`
   (default 2) restores 66.7 % per-core pressure.

Plus one measurement change and one new observable:

- **Time base is `CNTVCT_EL0`**, the ARM Generic Timer, not the PMU. Each core
  has its own PMU, so PMU timestamps taken on different cores are not
  comparable — fatal for a migrating task. The Generic Timer is common to the
  cluster, is 64-bit (no wrap handling at all), is immune to CPU DVFS, and
  reports its own rate through `CNTFRQ_EL0`, so this port has no assumed clock.
- **Task migrations are logged.** A task changing core between activations has
  no single-core analogue and is part of what an SMP scheduler leaks.

Every record carries the core it was observed on.

## How this build fits TI's SDK

Three facts about the MCU+ SDK shape this directory. Each was read from
mcupsdk-core, not assumed.

- **Both cores enter `main()`.** The SDK's AArch64 startup does not park the
  second core. `main.c` starts the scheduler on core 0 only; core 1 waits for
  `ullPortSchedularRunning` and then calls `xPortStartScheduler()`, exactly as
  the SDK's `smp_task_switch` example does. Task creation happens in a
  short-lived init task pinned to core 0.
- **The trace hooks need a rebuilt kernel.** `traceTASK_SWITCHED_OUT/IN` expand
  inside `tasks.c`, and the SDK's FreeRTOS SMP library is prebuilt without
  them. The makefile compiles the SDK's kernel + DPL sources against this
  directory's `FreeRTOSConfig.h` into `build/freertos-smp-experiment.*.lib` and
  links that instead. Linking the SDK's library gives a capture with no
  `[CTXSW]` lines and no error.
- **`FreeRTOSConfig.h` is an overlay, not a config.** It `#include_next`s TI's
  `config/am64x/a53-smp/FreeRTOSConfig.h` and adds only the hooks, a few
  `INCLUDE_*` switches, `configUSE_TIME_SLICING=1` (to match the other
  targets) and `#error` guards. The prebuilt drivers/board libraries embed
  `StaticTask_t`, so nothing that changes TCB layout may be overridden here.
  One consequence: TI's `configGENERATE_RUN_TIME_STATS=1` stays on and places
  one `ClockP_getTimeUsec()` call inside the measured `L_ctxsw` window. It is
  a near-constant offset present on both cores and absent on the other three
  targets; report it.

`linker.cmd` and `example.syscfg` are the SDK example's, with comments; the
syscfg additionally sets the console to 921600 baud.

Two more facts learned on the board:

- **Nothing enables the Generic Timer.** `CNTFRQ_EL0` reads 0 (only EL3 can
  write it, and this boot chain has no U-Boot/ATF) and the GTC block is off.
  `main.c` powers the GTC over TISCI, asks the DM firmware for its rate
  (225 MHz on SK-AM64B) and starts the counter; the banner says
  `rate from TISCI`, and a per-second `[TICK]` record lets `latency.py`
  verify the rate against the RTOS tick.
- **Context-switch samples are emitted as a per-second histogram**
  (`[CTXSWH] core=N ticks:count ...`, expanded by `latency.py`), drop counters
  are printed by the Logger directly rather than through the queue, and the
  console runs at 921600. At 115200 with one line per switch the queue
  overflowed and the drop reports were themselves dropped.

## Configuration

| Knob | Default | Meaning |
|---|---|---|
| `EXPERIMENT_LOAD_SCALE` | 2 | Copies of each load task (1..4). 2 gives utilisation 1.333 over 2 cores. |
| `EXPERIMENT_AFFINITY_MODE` | 0 | 0 = free migration (scheduler channel). 1 = Observer pinned to core 1, load to core 0 (cross-core interference control). |
| `configNUM_CORES` | 2 | TI's config; guarded by `#error`. At 1 this stops being an SMP build. |
| `configRUN_MULTIPLE_PRIORITIES` | 1 | TI's config; guarded by `#error`. At 0 the scheduler only co-schedules equal priorities and the experiment degenerates. |

Both knobs can be given on the command line (`gmake EXPERIMENT_LOAD_SCALE=3`).
Record them with every capture; configurations are not comparable.

A GCC newer than TI's 9.2 also works; the makefile already carries the two
adjustments that needs (`-fcommon`, objects before `-lc`). See PORTING.md §2.6.

In CCS over JTAG, both A53 cores must be launched as a sync group so they
enter the same binary at the same entry point; without it the second core
never joins the scheduler and the run looks single-core. The SBL boot paths
start both cores and need nothing of the kind.

## Known SDK constraints

- **TI's A53 SMP FreeRTOS support is experimental and explicitly not supported
  by TI.** If something breaks inside the SDK, `../r5f` is the retreat.
- **SGI 0 is reserved** by TI's SMP FreeRTOS for inter-core signalling.
  Application code must not use it.
- **All SPI interrupts are routed to A53 core 0.** Expect the two cores to be
  asymmetric; this is a property of the platform, not an artefact, and it is
  why `latency.py` breaks results out per core.

## References

- [Running SMP FreeRTOS on A53 (AM64x MCU+ SDK)](https://software-dl.ti.com/mcu-plus-sdk/esd/AM64X/latest/exports/docs/api_guide_am64x/SMP_FREERTOS_GUIDE.html)
- [FreeRTOS SMP task switch example](https://software-dl.ti.com/mcu-plus-sdk/esd/AM64X/latest/exports/docs/api_guide_am64x/EXAMPLES_KERNEL_FREERTOS_SMP_TASK_SWITCH.html)
- [AM64x SK-EVM User's Guide (SPRUJ64)](https://www.ti.com/lit/ug/spruj64/spruj64.pdf)
- [TI mcupsdk-core](https://github.com/TexasInstruments/mcupsdk-core) —
  kernel comes from `mcupsdk-FreeRTOS-Kernel` tag `V202110.00-SMP`, POSIX
  layer from `mcupsdk-FreeRTOS-Posix` tag `MCUSDK_V1.0.0_MAIN`
  (`mcupsdk-manifests/am64x/dev.xml`)
