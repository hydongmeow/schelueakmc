# SK-AM64B 双核 A53 调度器侧信道采集：完整流程

本目录是论文实验在 TI SK-AM64B 上的双核 Cortex-A53 FreeRTOS SMP 版本。两个 A53 核
共用一个调度器，固件在上面跑同一套负载，测三样东西：调度器任务选择临界区的耗时
L_ctxsw、观察者任务被抢占的间隔、负载任务的跨核迁移。

本文从装工具写到拿到一份有效采集为止。每一步都在 2026-09-15 的实板上走通过，产出了
`captures/` 里的两份有效采集。

- 只想在另一台 PC 上录数据：看 `使用说明.md`，它是本文第 3、7、8 节的精简版。
- 想知道代码为什么这样写：看 `DESIGN.md` 和 `../PORTING.md`。
- 进度和遗留问题：看 `进度日志.md`。

## 0. 流程总览

| 步骤 | 做什么 | 在哪台机器 | 要动板子 | 章节 |
|---|---|---|---|---|
| 1 | 装工具、配路径 | 构建机 | 否 | §2 |
| 2 | 连线、认拨码 | 无 | 是 | §3 |
| 3 | 构建固件 | 构建机 | 否 | §4 |
| 4 | 烧写 SBL 和固件到 OSPI flash | 构建机 | 是 | §5、§6 |
| 5 | 录制 | 采集机 | 是 | §7 |
| 6 | 判定有效、读报告、归档 | 采集机 | 否 | §8、§9 |

构建机要装 TI 工具链。采集机只要 Python 和 pyserial，两者可以是同一台。固件已经烧好的
板子直接从第 5 步开始。

## 1. 目录内容

| 文件 | 作用 |
|---|---|
| `main.c` | 唯一调用 TI SDK 的源文件：驱动初始化、Generic Timer 上电、双核启动 |
| `experiment.c`、`experiment.h` | 负载、观察者、日志任务和上下文切换钩子；实验开关在 `experiment.h` |
| `FreeRTOSConfig.h` | 叠加在 TI 配置上的钩子和守卫，不改 TCB 布局 |
| `console.c`、`console.h`、`am64x_soc.h`、`timebase.h` | 直写 MAIN_UART0；系统计数器时基 |
| `example.syscfg`、`linker.cmd` | SDK 示例的 SysConfig 和链接脚本，控制台改为 921600 |
| `makefile` | 重编 FreeRTOS 内核让钩子生效，链接，生成签名的 appimage |
| `tools.local.mak` | 本机工具路径，被 gitignore，需要自己建（§2.4） |
| `flash_ospi.cfg` | OSPI 烧写配置：PHY 调优数据、SBL、固件 |
| `sbl/` | 修过的 `sbl_ospi` 镜像、补丁和说明；SDK 自带的不能用 |
| `capture.py` | 录制串口，录完自动生成报告 |
| `latency.py` | 解析日志，输出统计量和有效性判据 |
| `captures/` | 采集日志（`*.log` 被 gitignore）和报告 `*.report.txt` |
| `使用说明.md`、`进度日志.md`、`DESIGN.md` | 精简使用说明、进度日志、英文设计说明 |

## 2. 一次性准备

### 2.1 硬件

- SK-AM64B 开发板（AM6442，HS-FS 器件）。
- USB-C PD 电源，必须能宣告 5 V / 3 A，配 C 对 C 线。笔记本的 USB-C 口、A 转 C 线、
  普通充电头都不行。
- micro-USB 数据线一根，接 J11。
- Windows PC。下文 Git Bash 里的命令在 Linux 上同样适用。

### 2.2 构建机软件

| 软件 | 版本 | 本机位置 | 用途 |
|---|---|---|---|
| Code Composer Studio | 20.3 | `D:/ti/ccs2030` | 自带 gmake、node、SysConfig 1.25.0、ti-arm-clang 4.0.3 |
| MCU+ SDK for AM64x | 11.01.00.17 | `D:/ti/mcu_plus_sdk_am64x_11_01_00_17` | 驱动库、FreeRTOS SMP 源码、烧写脚本 |
| Arm GNU Toolchain AArch64 | 9.2-2019.12 | `D:/ti/gcc-arm-9.2-2019.12-mingw-w64-i686-aarch64-none-elf` | 编译固件 |
| Python | 3.10 及以上 | PATH | 构建脚本、烧写、录制、分析 |
| Git for Windows | 任意 | PATH | 提供 Git Bash 和 `openssl`，镜像签名要用 |
| Silicon Labs CP210x VCP 驱动 | 任意 | 系统 | J11 串口 |

GCC 的版本由 SDK 的 `imports.mak` 指定，下载地址：

```
https://developer.arm.com/-/media/Files/downloads/gnu-a/9.2-2019.12/binrel/gcc-arm-9.2-2019.12-mingw-w64-i686-aarch64-none-elf.tar.xz
```

这个压缩包没有顶层目录，解压前先建好上表里的目录。解压后确认
`bin/aarch64-none-elf-gcc.exe` 在该目录下。

Python 包：

```
pip install pyserial tqdm xmodem pyelftools
```

`tqdm`、`xmodem`、`pyelftools` 是 SDK 烧写脚本要用的。

### 2.3 采集机软件

- Python 3.10 及以上，`pip install pyserial`。
- CP210x VCP 驱动。
- 把整个 `am64x/a53/` 目录拷过去，至少要有 `capture.py` 和 `latency.py`。

### 2.4 本机路径文件

在 `am64x/a53/` 下新建 `tools.local.mak`，按实际安装位置填写：

```make
MCU_PLUS_SDK_PATH := D:/ti/mcu_plus_sdk_am64x_11_01_00_17
TOOLS_PATH        := D:/ti
CCS_PATH          := D:/ti/ccs2030/ccs
SYSCFG_PATH       := D:/ti/ccs2030/ccs/utils/sysconfig_1.25.0
```

GCC 的路径由 SDK 从 `TOOLS_PATH` 推出，所以 GCC 必须装在 `TOOLS_PATH` 下，目录名不能改。
CCS 自带的 SysConfig 没有 `nodejs/` 目录，makefile 会自动改用 CCS 自己的 node。

## 3. 连线与拨码

### 3.1 连线

| 接口 | 板上位置 | 接什么 | 用途 |
|---|---|---|---|
| USB Type-C | 板边，两个 micro-USB 旁边 | USB-C PD 电源 | 供电 |
| micro-USB **J11**，丝印 "UART to USB" | 两个 micro-USB 中靠近 Type-C 的那个 | PC | **实验控制台**，MAIN_UART0 经 CP2105 |
| micro-USB J12，丝印 "XDS110 USB" | 最外侧 | 不接 | JTAG 调试，正式采集不要接 |

红灯 **LD15 亮表示电源不合格**，SoC 根本没通电。换电源或换线，直到 LD15 灭、绿色电源灯亮。

J11 在 PC 上会出现两个串口，用 **"Silicon Labs Dual CP2105 USB to UART Bridge: Standard
COM Port"**，Enhanced 那个不用。本机是 COM5，下文命令里的 COM5 换成你机器上的编号。
CP2105 由板子供电，所以板子断电时这个串口会消失，上电后重新出现。

### 3.2 拨码开关

两排各 8 位：SW2 是 BOOTMODE[15:8]，SW3 是 BOOTMODE[7:0]。**位置号认开关本体上印的 1–8，
ON 认开关本体上印的 ON**，不要按上下方向判断，板子丝印和 TI 照片方向相反。SW3 位置 1
对应 bit 7，SW2 位置 1 对应 bit 15。**改拨码必须先断电。**

| 模式 | SW2 位置 1→8 | SW3 位置 1→8 | 用途 |
|---|---|---|---|
| **OSPI** | OFF OFF OFF OFF OFF OFF **ON** OFF | OFF **ON ON ON** OFF OFF **ON ON** | 上电自动运行 flash 里的实验 |
| **UART** | OFF OFF OFF OFF **ON ON** OFF **ON** | OFF OFF **ON ON ON** OFF **ON ON** | 通过 J11 烧写 flash 或临时加载固件 |

UART 模式上电后，串口在 115200 下每 2–3 秒收到一个 `C`，表示 ROM 在等镜像。

## 4. 构建固件（构建机）

在 Git Bash 里执行，仓库路径换成你的：

```sh
cd /d/_Academic_/schelueakmc/am64x/a53
GMAKE=/d/ti/ccs2030/ccs/utils/bin/gmake
$GMAKE clean
$GMAKE all appimage
```

默认配置是 `EXPERIMENT_LOAD_SCALE=2`、`EXPERIMENT_AFFINITY_MODE=0`。`all` 依次跑 SysConfig、
重编 FreeRTOS 内核、编译和链接；`appimage` 生成 SBL 能加载的签名镜像。全程应当零错误。
在 PowerShell 或 cmd 里构建时，先确认 `openssl version` 能运行，签名步骤要调用它。

| 产物 | 说明 |
|---|---|
| `build/a53_smp_sched_latency.release.out` | ELF，CCS 调试用 |
| `build/a53_smp_sched_latency.release.appimage.hs_fs` | 烧进 OSPI 的镜像，约 240 KB |

第一次构建后，确认钩子编进了内核：

```sh
/d/ti/gcc-arm-9.2-2019.12-mingw-w64-i686-aarch64-none-elf/bin/aarch64-none-elf-nm build/kernel/tasks.obj | grep trace_switched
```

必须看到 `U trace_switched_in` 和 `U trace_switched_out` 两行。看不到说明配置叠加失效，
采集里不会有上下文切换数据。

## 5. SBL：用仓库里修过的那份

烧进 OSPI 偏移 0x0 的 SBL 是 `sbl/sbl_ospi.release.hs_fs.tiimage`。

**不要用 SDK 自带的 `tools/boot/sbl_prebuilt/am64x-sk/sbl_ospi.*`。** SDK 11.01.00.17 的
am64x-sk 示例漏设了 SBL 的暂存缓冲，SBL 认证完镜像后就卡死，串口只打印三行
`DMSC Firmware ...`。原因、补丁和重建步骤见 `sbl/README.md`。仓库里的成品可以直接用，
一般不需要重建。

## 6. 烧写到 OSPI（构建机，需要动板子）

第一次使用或改了固件后才需要烧写。每次都会重写 PHY 调优数据、SBL 和固件三样东西。

1. 换机器时，先改 `flash_ospi.cfg` 最后两行里 SBL 和固件的绝对路径。
2. 断电，拔掉 Type-C。
3. 拨到 **UART** 模式（§3.2）。
4. 关掉所有占用这个串口的程序，包括串口终端和 `capture.py`。
5. 插上 Type-C 上电。
6. 在 SDK 的 `tools/boot` 目录运行：
   ```
   cd D:/ti/mcu_plus_sdk_am64x_11_01_00_17/tools/boot
   python uart_uniflash.py -p COM5 --cfg=D:/_Academic_/schelueakmc/am64x/a53/flash_ospi.cfg
   ```
   `--cfg=` 里的等号不能省。
7. 等大约 2 分钟。成功时依次执行 4 条命令，出现三次 `[STATUS] SUCCESS !!!`，最后一行是：
   ```
   All commands from config file are executed !!!
   ```
8. 断电，拨回 **OSPI** 模式。

卡住不动或 XMODEM 报错时：断电，确认拨码在 UART、串口没被占用，重新上电再跑一次。
ROM 等镜像时会周期性吐一串 SoC ID 字符，偶尔打断握手，重试即可。

## 7. 录制（采集机，需要动板子）

1. 拨码在 **OSPI** 模式，J11 接好，J12 不接，Type-C **先不插**。
2. 在 `am64x/a53` 目录启动录制：
   ```
   python capture.py COM5 --seconds 120 --out captures/2026-09-16_ospiboot_scale2_aff0_120s.log
   ```
   板子没上电时串口不存在，脚本会静默重试；串口一出现就打印
   `listening on COM5 at 921600 for the banner ...`。
3. 5 分钟内插上 Type-C。几秒后出现 `banner seen, recording ...`。
4. 录满后自动运行 `latency.py`，报告打印到屏幕，并写到同名的 `.report.txt`。

| 参数 | 默认值 | 说明 |
|---|---|---|
| `COM5` | 必填 | CP2105 的 Standard COM Port |
| `--seconds` | 120 | 看到 banner 之后录多少秒 |
| `--timeout` | 300 | 最多等 banner 多少秒，超时报错退出 |
| `--out` | `captures/<时间戳>.log` | 日志路径，报告写在同名 `.report.txt` |
| `--no-report` | 关 | 只录不分析 |

文件命名约定：`日期_启动方式_scale<LOAD_SCALE>_aff<AFFINITY_MODE>_<秒数>s.log`，启动方式写
`ospiboot` 或 `uartboot`。

注意事项：

- banner 只在上电时打印一次，`latency.py` 没有 banner 会拒绝分析。所以**必须先开录制再
  上电**。板子已经在跑的话，拔插一次 Type-C。
- 录制期间不要断电或拔线，否则报 `ERROR: port lost during the capture`，整份重录。
- SBL 的 115200 输出在 921600 下是乱码。脚本从 banner 开始保存，前面的内容自动丢掉。
- 正式采集不接调试器。

## 8. 判定采集是否有效

8.1 和 8.2 两项都通过才算有效。

### 8.1 报告判据

| 检查项 | 看报告哪一行 | 合格条件 |
|---|---|---|
| 固件侧丢弃 | `Capture integrity` 下的三行 `drops` | 全部为 0 |
| 丢弃报告送达 | `drop reports seen` | 约等于录制秒数，不能为 0 |
| 时基 | 开头的 `rate check` | 偏差在 ±1% 以内，没有 `WARNING` 行 |
| 双核都在跑 | 各统计块里的 `core 0`、`core 1` | 两个核都有样本 |
| 迁移 | `Task migrations` | `AFFINITY_MODE=0` 时不为 0 |
| 负载节拍 | `CRITICAL span`、`MEDIUM span` 的 n | 每秒约 50×LOAD_SCALE 次和 33.3×LOAD_SCALE 次 |
| 配置 | 开头的 `load scale`、`affinity` | 和文件名一致 |

报告里出现 `-> non-zero drops` 或 `-> NO drop reports at all`，直接作废重录。

### 8.2 行完整性检查

固件侧的丢弃计数看不到串口链路上丢的字符，`latency.py` 遇到损坏的行会静默跳过。所以每份
采集都要单独检查一次格式。

PowerShell，在 `am64x/a53` 目录：

```powershell
$ok = '^(\[(CRITICAL|MEDIUM|OBSERVER|CTXSW|MIGRATION|DROPS|TICK)\] core=\d+ \S.*|\[CTXSWH\] core=\d+( \d+:\d+)+|=== SK-AM64 .*|cores: .*|load scale: .*|)\s*$'
Select-String -Path captures\run1.log -NotMatch -Pattern $ok
```

Git Bash 或 Linux：

```sh
grep -nvE '^(\[(CRITICAL|MEDIUM|OBSERVER|CTXSW|MIGRATION|DROPS|TICK)\] core=[0-9]+ [^ ].*|\[CTXSWH\] core=[0-9]+( [0-9]+:[0-9]+)+|=== SK-AM64 .*|cores: .*|load scale: .*|)[[:space:]]*$' captures/run1.log
```

两条命令都列出格式不对的行。没有输出最好。目前已知每份采集有 1–2 处单字符丢失，原因
还没查明，数量这么少不影响统计，保留采集并在归档时注明。暂定超过 10 处就说明串口链路
有问题，换线或换 USB 口后重录。两份参考采集的检查结果：

| 采集 | 损坏处 |
|---|---|
| 串口启动 90 s | `[CRITICA]` 一行，`[MEDIU]` 一行 |
| OSPI 启动 120 s | `[MEDIU]` 一行；`[CTXSWH]` 行里的 `34813`，原本是 `348:13` |

## 9. 读报告

### 9.1 实验负载

| 任务 | 优先级 | 周期 | 每次工作 | 份数 |
|---|---|---|---|---|
| Critical | 3 | 20 ms | 10 ms | LOAD_SCALE |
| Medium | 2 | 30 ms | 5 ms | LOAD_SCALE |
| Observer | 1 | 每 1 ms 唤醒 | 约 13 µs | 1 |
| Logger | 0 | 有日志就打印 | 无 | 1 |

工作段按系统计数器忙等，不按循环次数。

### 9.2 报告里各量的含义

| 量 | 含义 |
|---|---|
| `Preemption gap (OBSERVER)` | Observer 相邻两次运行的间隔超过 1.5 个 RTOS tick（337500 tick）时记一次，就是它被高优先级任务占住的时长。**这是侧信道观测量** |
| `Context switch (selection section)` | L_ctxsw：trace 钩子括住的调度器任务选择临界区耗时。超过半个 tick 的样本算作异常，计入 `filtered` |
| `CRITICAL span`、`MEDIUM span` | 负载任务每次激活的实际工作段时长，设计值 10 ms 和 5 ms，被抢占时会拉长 |
| `Task migrations` | 负载任务换核的次数，按目标核和任务号分列。任务号按创建顺序：0 是第 1 个 Critical，1 是第 1 个 Medium，2 是第 2 个 Critical，3 是第 2 个 Medium |
| 单位 | `tk` 是系统计数器 tick。225 MHz 下 1 tk 约 4.44 ns，报告同时给出 µs |

每个统计块给出全部核合计和分核的 Median、Mean、Stdev、p95、p99、Min、Max。报数用中位数
和分位数。

### 9.3 参考量级

| 量 | 串口启动 90 s | OSPI 启动 120 s |
|---|---|---|
| L_ctxsw 中位数 | 1.48 µs | 1.48 µs |
| L_ctxsw p99 | 1.84 µs | 1.82 µs |
| L_ctxsw 样本数 | 229642 | 324192 |
| 抢占间隔中位数 | 12.0 ms | 12.0 ms |
| 任务迁移 | 5669 | 8027 |
| 固件侧丢弃 | 0 | 0 |
| 时基互校偏差 | 0.00% | +0.00% |

完整报告在 `captures/*.report.txt`。两个核明显不对称属于正常现象，TI 把所有 SPI 中断都
路由到 core 0。

### 9.4 方法学注意

- 数值是系统计数器 tick，不是 CPU 周期，不要和 QEMU、STM32、R5F 目标的原始数直接比。
- TI 的配置打开了 `configGENERATE_RUN_TIME_STATS`，L_ctxsw 窗口里包含一次
  `ClockP_getTimeUsec()` 调用。这是两个核都有的近似常数偏移，报告结果时要交代。关掉它会
  破坏 SDK 预编译库。
- 不同 LOAD_SCALE 或 AFFINITY_MODE 下的采集不可比。

## 10. 换配置再采

| 开关 | 默认值 | 取值 |
|---|---|---|
| `EXPERIMENT_LOAD_SCALE` | 2 | 1–4，每类负载任务的份数。2 对应双核各 66.7% 利用率 |
| `EXPERIMENT_AFFINITY_MODE` | 0 | 0 是自由迁移，测侧信道；1 是负载钉在 core 0、Observer 钉在 core 1，做跨核干扰对照 |

1. 带开关重新构建。改开关不会自动触发重编，必须先 clean：
   ```sh
   $GMAKE clean
   $GMAKE EXPERIMENT_LOAD_SCALE=2 EXPERIMENT_AFFINITY_MODE=1 all appimage
   ```
2. 按 §6 烧写。
3. 按 §7 录制，文件名写明配置。
4. 确认报告开头 `load scale` 和 `affinity` 两行与预期一致。

## 11. 不烧 flash，临时跑一版（调试用）

UART 模式上电后，把 SBL 和固件一起通过串口送进内存运行，断电即失：

```
cd D:/ti/mcu_plus_sdk_am64x_11_01_00_17/tools/boot
python uart_bootloader.py -p COM5 -b sbl_prebuilt/am64x-sk/sbl_uart.release.hs_fs.tiimage -f D:/_Academic_/schelueakmc/am64x/a53/build/a53_smp_sched_latency.release.appimage.hs_fs
```

这条路径适合快速试固件，不适合正式采集。`uart_bootloader.py` 送完镜像才释放串口，固件
随即打印 banner，另起的 `capture.py` 很容易错过。2026-09-15 的串口启动采集是用一个把送镜像
和录制放在同一进程里的临时脚本录到的。正式采集请烧进 OSPI。

## 12. 日志格式

每份采集以三行 banner 开头：

```text
=== SK-AM64 A53 SMP FreeRTOS Scheduler Latency Test ===
cores: 2  timebase: 225000000 Hz (CNTVCT_EL0, rate from TISCI)
load scale: 2  affinity mode: 0
```

之后每行一条记录，都带着观测到它的核号：

| 记录 | 示例 | 含义 |
|---|---|---|
| `[CRITICAL]` | `[CRITICAL] core=1 Ticks: 2250068` | Critical 任务一次激活的工作段时长 |
| `[MEDIUM]` | `[MEDIUM] core=1 Ticks: 1125020` | Medium 任务一次激活的工作段时长 |
| `[OBSERVER]` | `[OBSERVER] core=1 Preemption gap: 2248625 ticks` | 抢占间隔 |
| `[MIGRATION]` | `[MIGRATION] core=0 task=1` | 1 号任务这次在 core 0 上激活，和上次不在同一个核 |
| `[CTXSWH]` | `[CTXSWH] core=0 318:3 319:5 320:2` | 过去一秒的 L_ctxsw 直方图，格式是 `值:次数`，一秒的数据可能分成多行 |
| `[CTXSW]` | `[CTXSW] core=0 Ticks: N` | 超出直方图范围（4096 tick 及以上）的单个样本，两份参考采集里都没有 |
| `[TICK]` | `[TICK] core=1 rtos=1000 counter_k=224869` | 每秒一次，RTOS tick 数和计数器值除以 1000，用来互校时基 |
| `[DROPS]` | `[DROPS] core=0 Context samples: 0` | 每秒一次，该核上下文样本的累计丢弃数 |
| `[DROPS]` | `[DROPS] core=0 Log events: 0` | 每秒一次，日志队列的累计丢弃数 |

## 13. 常见问题

| 现象 | 原因与处理 |
|---|---|
| 构建时找不到 `openssl` | 在 Git Bash 里构建，或者把 openssl 加进 PATH |
| 构建时找不到 SysConfig 或 node | `tools.local.mak` 里的路径不对（§2.4） |
| `nm` 看不到 `trace_switched_*` | include 顺序或配置叠加被改坏，见 `../PORTING.md` §2.4 |
| 红灯 LD15 常亮，串口没有任何输出 | 电源没宣告 3 A，换 PD 电源和 C 对 C 线 |
| 烧写脚本卡住或 XMODEM 报错 | 断电，确认 UART 模式、串口没被占用，重新上电再跑 |
| 串口每 2–3 秒一个 `C` | 板子在 UART 模式等镜像，要跑实验就拨回 OSPI |
| OSPI 模式下 115200 只有三行 `DMSC Firmware ...` | flash 里是 SDK 原版 SBL，按 §6 重烧 |
| 串口只有乱码 | 波特率不对，固件是 921600，SBL 是 115200 |
| `ERROR: no banner seen` | 超时前没上电、拨码不在 OSPI、端口号不对，或者板子早就在跑了，拔插一次 |
| `ERROR: port lost during the capture` | 录制中途断电或拔线，重录 |
| 开头出现 `FATAL: system counter ...` | 固件是 2026-09-15 之前的旧版，重新构建并烧写 |
| 报告显示 `NO drop reports at all` | 日志通道被压垮，多半是旧固件或改了波特率，这份作废 |
| 所有记录都是 `core=0`、迁移为 0 | 第二个核没进调度器。SBL 启动不会出现，CCS 加载时要把两个核建成 sync group |
| 行完整性检查列出很多行 | 串口链路有问题，换线或换 USB 口后重录 |

## 14. 相关文档

- `使用说明.md`：第二台 PC 只录数据时的精简版。
- `sbl/README.md`：SK 版 `sbl_ospi` 的缺陷、补丁和重建方法。
- `DESIGN.md`：设计说明，解释 SMP 下三处正确性修改和时基选择。
- `../PORTING.md`：移植交接文档，含核对表、检查清单和故障表。
- `进度日志.md`：按日期记录的进度和遗留问题。
