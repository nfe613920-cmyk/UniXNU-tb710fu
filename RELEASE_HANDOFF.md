# TB520FU UniXNU 发布交接

## TB520FU 当前进度 · 26C5035r 看门狗与上游修复同步

工作分支为 `fix/apple-account-device-identity`。**无本轮实机结果，默认配置下 `watchdogd` 实机重启问题仍在**（剩余阻塞为本启动链 Gunyah SMC 实测所有权与真实 `IOPMUPrimary` 提供者）。`6a7f2ad` 扩展三项离线回归，`f0a8577` 新增默认关闭的可选 Gunyah 后端、待机/关机接线与 ASan/UBSan 测试，`89819c4` 移植 `UniXNU/SoftwareAES @6940b69c651e760abef49b817b34693a1c0a9140`（`0x89c` FairPlay Streaming、ECB/CTR、可空 IV、AKS 强符号联动与宿主机测试），`3119b69` 移植 `UniXNU/NativeMetal` 的 UBWC 4.0 `0x1F` 哨兵字节同步、活跃编码器同步（PR #87/#88 RAII）及 `2c77683` 四处崩溃/UB 修复。保留 0015、SIP、启动约束和只读挂载。历史发布记录中的构建目录、参数和实机结果仅适用于对应版本。

| 用途 | 构建提交 | 本机目录 |
|---|---|---|
| 最新实机临时启动验证 | `3119b69514c16f2770be441b418487b62b4dee0c` | `out/release01-frNNdjuM/` |
| 看门狗后端基线 | `f0a857791e5b2fe9d04ccc5788fd91c92aecbf69` | `out/release01-Ijyif57b/` |
| Preboot 修复候选 | `eca093a` | `out/release01-HzGayC5V/` |
| 上一实机验证基线 | `58914fc` | `out/release01-gJOTGO9Y/`，实机日志在 `device/` |

### 最新构建与实机临时启动验收（`3119b69`，`out/release01-frNNdjuM/`）

- 未剥离运行内核 UUID：`2DF3AE7E-1FA5-37B1-9C94-95817222BE26`。外层 `kernel.macho` UUID：`B2CA9932-BEED-62E1-BC2B-0EE46B32C72D`，SHA-256：`59207b777abae8bf3922bb7129a251c235d6ad0b1a2a3fd6d9604d79229cb853`（LZMA `24,182,304` B）。GPU 插件 CDHash（24 补丁）：`3762a662e96f17d32d1d55d1deb77f49f11bdbf7`（`gpuaddon.bin` `3,324,288` B），HAL CDHash：`4b2f4325b1f9ebe00f98df0c7bf14d7a2a5670c5`。
- 临时镜像 `images/tb520fu-xnu-release01.img`：`66,506,752` 字节；`payload.fat`：`161074/161286` 簇（CRC32 `0x7b2560cb`）；持久化 `boot.img`（`1,437,696` B 载荷）与 `vendor_boot.img`（`89,264,128` B 载荷）均通过 AVB，BootShim 10/10。
- **主机验证**：已通过 Block ABI、内核压缩回读、FAT、临时镜像、持久化镜像及 AVB、BootShim 10/10、SoftwareAES ASan/UBSan（3/3）、NativeMetal Rust 单元测试（`metal-plan` 53/53、`backend-xnu-adreno` 23/23、`native-metal-v2-ffi` 39/39）、AppleKeyStore、身份与 ADT、启动策略、时钟、Preboot、脱敏日志、三项看门狗 Unicorn 回放与 Gunyah 状态机 ASan/UBSan 测试。
- **实机临时启动验证（2026-12-22，`HA2437CC` `fastboot boot`，未刷写持久化分区）**：
  - 实机运行 `kern.uuid=2DF3AE7E-1FA5-37B1-9C94-95817222BE26`（8 核，`hw.memsize=9558818816`，SIP `enabled`，`/`、`/System/Volumes/Preboot` 与 `/System/Library/Extensions` 均为只读挂载）。
  - `NativeAES`（`NativeAESSoftwareKeysOnly=Yes`，`retain 7`）与 `AppleKeyStore`（`KeyOperationsAvailable=Yes`，`NativeKeyStoreEvents=Yes`，`retain 89`）均已注册活跃；`NativeAdrenoMetal.bundle` 实机 CDHash `3762a662e96f17d32d1d55d1deb77f49f11bdbf7`（`m2v_runtime=false`、`turnip_runtime=false`），`Tb710fuAudio.driver` CDHash `4b2f4325b1f9ebe00f98df0c7bf14d7a2a5670c5`。
  - Adreno 750 实机 Metal 专项回归全通过：UBWC 4.0 `0x1F` 私有渲染目标 6 种格式（`BGRA8Unorm`、`RGBA16Float`、`RGBA32Float`、`R32Float`、`RG8Unorm`、`Depth32Float`）绘制与读回全部逐像素通过；8 线程并发 `newFunctionWithName:` 480 次调用 0 失败（`0046`）；`MTLParallelRenderCommandEncoder` 并发 `commit` 同步完成（`status=4`，`0045`）；全程 `WindowServer`、`Dock`、`Finder` PID 不变。
  - 默认参数下 `watchdogd` 仍由 0015 拦截关键退出（`rv=0x5`），可选 `tb710fu-gh-wdt=1` 尚未在实机开启测试。

### watchdogd 证据和下一步

`771c9b9` 覆盖原版 watchdogd 的四条连接分支。`5cc1343` 验证原厂设备树、模块加载顺序和六处 SMC 调用参数。`85d0229` 对最新打包内核核对了 5 个符号、276 个虚表区分值及三个硬件方法槽，并执行了 `wdt=-1` 分支。后两项测试使用构建目录外的工作分支版本。复现命令见 [BUILD.md](BUILD.md#watchdogd-离线回归)，接口分析见 [看门狗文档](docs/lapis-watchdog.md)。

只读交叉复核确认启动策略和 0015 仅处理任务禁用与关键进程退出。limingerf 的 ABI 匹配，三个硬件方法为空。lapis 的 Android 内核经 Gunyah 请求计时，SMC 调用前的参数已经过主机回放，固件返回值、计时器归属及休眠期间行为尚无本启动链的实测证据。

`6a7f2ad` 已补齐连接后 `0xb030` PMU 初始化、`0xb0c0` BootStage、selector 0/1、`gh_virt_wdt` 错误映射与状态解码、`qcom_wdt_core` 原厂默认值（9360/11000/14000 ms）与 `PM_SUSPEND_MEM` 挂起/恢复顺序、以及 `IOWatchdog::newUserClient`/`userspaceCheckin`/`checkWatchdog`/`stop` 的离线指令回放。`f0a8577` 已加入默认关闭的 Gunyah 后端与待机/关机接线。下一步需在获得实机验证授权后验证本启动链下 `0x86000006` 固件可达性与启动所有权，并解决真实 `IOPMUPrimary` 提供者缺口；其余账户、激活和服务退出证据见 [KNOWN_ISSUES.md](KNOWN_ISSUES.md#launchd-服务重启)。

## RELEASE04 之后 · Preboot 状态目录候选

`fix/apple-account-device-identity` 的内核源码为 `eca093a3125fb6ba77e4dadd146dea59a88ac762`，包含 0058、0059。构建目录为 `out/release01-HzGayC5V/`，镜像位于 `images/`。实机基线仍为 `58914fc`。

- 内核 UUID 为 `4E5C67B1-C9C1-3515-817A-B37CAD5BCC09`。
- GPU 插件 CDHash 为 `f0eb07e4fa7daa4f51b5209a1deced1f3423ee86`，与实机基线不同。HAL CDHash 为 `4b2f4325b1f9ebe00f98df0c7bf14d7a2a5670c5`。
- 主机通过 AppleKeyStore、ASan、UBSan、账户日志、身份与 ADT、启动策略、时钟、bindfs 查询、Block ABI、FAT、临时镜像、持久化镜像与 AVB 校验。BootShim 模拟通过 10/10。打包内核包含状态目录路径和 bind_lookup 的 OP_MKDIR 分支。
- 待实机确认 cryptexd 初始化、状态目录属主与权限、Preboot 只读状态、App Cryptex 和 Safari。服务退出原因见[已知问题](KNOWN_ISSUES.md#launchd-服务重启)。

## RELEASE02（v0.2-release02）

本地构建与实机结果见 [BUILD.md](BUILD.md) 和 [CHANGELOG.md](CHANGELOG.md)。本次临时启动镜像来自 `078f420`，文件名沿用 `tb520fu-xnu-release01.img`，大小 66,527,232 字节。原始 RELEASE01 的同名文件为 66,535,424 字节。两版镜像分别保存在独立构建目录，运行版本以 `sysctl kern.uuid` 为准。

## RELEASE01 原始发布记录

- **版本代号**：`RELEASE01`
- **构建日期**：2026-12-21
- **开发基线**：E227（在 E226 常驻版基础上包含双背光关闭时小核 `d0` 1459.2 MHz 限频策略）
- **目标设备**：Lenovo Yoga Tab Plus / YOGA Pad Pro（`TB520FU`，代号 `lapis`，Qualcomm SM8650，12 GB + 256 GB）
- **操作系统**：macOS 27.3（`26C5035r`，Darwin 25.5.0）
- **独立项目根目录**：`/home/dkl/data/tb520fu-unixnu-release/`
- **独立项目工作区**：`/home/dkl/data/tb520fu-unixnu-release/work/UniXNU-tb520fu/`
- **发布产物目录**：`/home/dkl/data/tb520fu-unixnu-release/work/UniXNU-tb520fu/.work/lapis/release01/`

## 1. 源码与依赖

[本地构建指南](BUILD.md) 列出了全新克隆所需的只读依赖和构建命令。板级 UEFI 源码位于 `uefi/tb520fuPkg/`。六个组件的发布定制由 `patches/release01/` 和 `firmware/patches/0001-simplefb-validate-region-and-propagate-gop-errors.patch` 管理。

`release/release01/build.sh` 在 `out/release01-XXXXXXXX/` 内从 Git 提交组装依赖并构建，镜像位于该目录的 `images/`。下表记录原始实机验收产物。

## 2. 发布产物清单（`release01/`）

| 产物文件 | 大小 | 说明与校验状态 |
|---|---|---|
| `tb520fu-xnu-release01.img` | 66,535,424 B（63.45 MiB） | 供 `fastboot boot` 使用的临时启动综合镜像；7 组 Unicorn BootShim 模拟全部通过；已实机临时启动验证 |
| `boot.img` | 100,663,296 B（有效载荷 1,437,696 B） | 供持久化刷写 `boot_b` 的分离式镜像（BootShim + `RELEASE_CLANGPDB` `SILICIUM_UEFI.fd` + 原厂 4K 头 + 原厂 AVB prop）；3 组 Unicorn 模拟通过；`avbtool verify_image` 通过 |
| `vendor_boot.img` | 100,663,296 B（有效载荷 89,264,128 B） | 供持久化刷写 `vendor_boot_b` 的分离式镜像（原厂 v4 头/DTB/VRT/bootconfig + 80 MiB `payload.fat` + 原厂 AVB prop）；`avbtool verify_image` 通过 |
| `SILICIUM_UEFI.fd` | 3,145,728 B（`FVMAIN_COMPACT` 实占 1,171,936 B，37%） | `RELEASE_CLANGPDB` + `SHIP_MODE=TRUE` 精简固件；同时兼容持久化 `vendor_boot_b` 冷启动与临时 `fastboot boot` |
| `payload.fat` | 83,886,080 B（80 MiB，CRC32 `0x7b2560cb`） | 含 `kernel.macho`（LZMA 24,623,012 B）、`unixnu.toml`、`lapis_8g9.adt`、`power-wifi.addon`、`tc-audio.bin`、`data192.dbr`；`fsck.fat -n` 通过 |
| `kernel.macho`（未压缩） | 143,392,768 B（`prelinked`，`0xc0000002`） | `SHA-256: 175077fa3ee2219e93e708d3a2be005506c76f8537b10e537985892649f83737`；内层运行 `kern.uuid`: `94C224CD-8083-35FF-9988-D0242EC7974E`；Block ABI（`autda`+`pacda`）校验通过 |

## 3. 去插桩前后实测对比

| 指标 | 基线（E177 UEFI / E227 内核） | RELEASE01 | 变化 |
|---|---|---|---|
| `boot.img` 压缩 UEFI 有效载荷 | 1,593,344 B | 1,437,696 B | **-155,648 B（-9.8%）** |
| UEFI `FVMAIN_COMPACT` 实际占用 | ~1.52 MiB（`DEBUG_CLANGPDB`） | 1,171,936 B（1.12 MiB，`RELEASE_CLANGPDB`） | **约 -420 KiB** |
| UEFI 启动额外调试等待 | 5 s（`E102 auto XNU RAM`）+ 25 s（`E102 USB unavailable`） | **0 s**（直接自动进入 macOS） | **-30 s** |
| `kernel.macho` 未压缩体积 | 143,441,920 B | 143,392,768 B | **-49,152 B** |
| `kernel.lzma` 压缩体积 | 24,640,598 B | 24,623,012 B | **-17,586 B** |
| FAT 空闲空间（80 MiB） | 304,640 B | ~322 KiB | +18 KiB |
| 静态调试缓冲区（已移除） | `CdcKernelTap` 64 KiB + `lapis_q` ~96 KiB + `native_lookup_log` 18 KiB + `LapisText` 8 KiB + `lapis_freeze` 4.5 KiB + `NativeGpuTrace` 65,536 槽（动态 ~8 MiB） | **0 B** | **移除 >190 KiB 静态 + ~8 MiB 跟踪环** |
| 移除的调试周期线程/轮询 | USB DWC3 2000 Hz `MAXPRI_KERNEL` 轮询线程、`lapis_live` UDP 52222 遥测、10 秒 CPU 观察统计窗口 | **0** | 彻底移除 |
| 移除的调试接口/sysctl | `kern.tb710fu_perf_dump`、`kern.tb710fu_cam_test`、`kern.tb710fu_cam_status`、`kern.tb710fu_als_status`、`hw.tb710fu_iris33_status`、`kern.work_interval_stats`、GPU UserClient `0x7102`、全部 23 项 CDC shell 命令 | 实机 `sysctl` 全部返回 `unknown oid` | 彻底移除 |
| 性能提升 | 未在同负载下做量化基准对比，标为**未测量** | 实机 `fastboot boot` 至桌面+无线 SSH 实测 **34 秒** | 不估造性能数据 |

## 4. 持久化部署说明（需用户单独授权后再执行）

当前实机 B 槽仍保留 E177 `boot_b` + E226 `vendor_boot_b` 作为安全回退版本，A 槽与 `vbmeta_b` 完全未动。待实机人工体验验收通过并获得明确授权后，如需持久化更新 B 槽：

```bash
# 仅在确认 HA2437CC / USB 1-10 / product=lapis / is-userspace=no / battery-soc-ok=yes 后执行
fastboot -s HA2437CC flash boot_b /home/dkl/data/tb520fu-unixnu-release/work/UniXNU-tb520fu/.work/lapis/release01/boot.img
fastboot -s HA2437CC flash vendor_boot_b /home/dkl/data/tb520fu-unixnu-release/work/UniXNU-tb520fu/.work/lapis/release01/vendor_boot.img
fastboot -s HA2437CC reboot
```

## 5. 关于 CoreAudio HAL 插件与现有 Data 卷

- 源码 `hal/Tb710fuAudioPlugIn.c` 已移除 `traceCall`、`traceRefused` 及 7 个共享头诊断字写入，同时完整保留 `Tb710fuAudioSharedHeader` 结构体布局与 ABI。
- 为不擅自改写设备现有 192 GiB Data 卷中的 `/Library/Audio/Plug-Ins/HAL/Tb710fuAudio.driver`，`RELEASE01` 的 `kernel.macho.trustcache` 仍保留与现有 Data 上 HAL 二进制匹配的 `tc-audio.bin`（实机已验证默认输出 `TB710FU Speakers` 48 kHz、`afplay Glass.aiff` 正常）。
- 若后续需要将去插桩后的新 HAL 插件部署到 Data 卷，需同时替换 `/Library/Audio/Plug-Ins/HAL/Tb710fuAudio.driver` 并更新匹配新二进制 CDHash 的 `tc-audio.bin`。
