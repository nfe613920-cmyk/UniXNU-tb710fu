# TB520FU 看门狗与 watchdogd（26C5035r）

lapis 的 Android 设备树将系统看门狗交给 Gunyah。原厂驱动通过 SMC 请求计时，设备树没有给这个节点分配 MMIO。macOS 的 AppleARMWatchdogTimer 使用另一套硬件。当前发布内核包含 IOWatchdog 类，实机没有对应的服务实例。

## 连接与退出位置

watchdogd 的 arm64e UUID 为 `3258367C-791C-38D8-89C8-B5DE978B556E`。`0x2acc` 开始连接，查找 IOWatchdog 后以类型 1 调用 IOServiceOpen。物理机分支的主机回放结果如下。

| 条件 | 原版程序偏移 | 结果 |
|---|---|---|
| 无服务 | `0xc948` | BRK 1，与实机 SIGTRAP 一致 |
| 打开返回错误 | `0xc92c` | BRK 1 |
| 打开成功但端口为空 | `0xc92c` | BRK 1 |
| 打开成功且端口有效 | `0x2b78` | 进入连接成功日志 |

连接后还会执行 PMU 初始化和 selector 0 查询。原生用户客户端检查 root 和 `com.apple.private.iowatchdog.user-access`，原版程序签名包含该权限。PMU 初始化涉及 `IOPMUPrimary` 和 `IODeviceTree:/arm-io/wdt` 的 `no-pmu` 属性。lapis 的发布 ADT 没有该节点。连接测试止于日志分支，未覆盖 PMU 初始化。

`6a7f2ad` 的离线回放进一步核实了以下行为：

- `watchdogd`：`0xb030`（内部经 `dispatch_once` 执行 `0xb19c`）先调用 `os_variant_has_internal_diagnostics("com.apple.watchdogd")`；非内部诊断版本跳过 `-wdt_no_pmu` 与 EDT `no-pmu`，强制按 `IOPropertyMatch: {"IOPMUPrimary": true}` 查找服务并在缺失时触发 `0xc51c`（`BRK 1`），内部诊断版本才识别 `-wdt_no_pmu` 或 EDT `no-pmu`。`lapis_8g9.adt` 与打包内核均无真实 `IOPMUPrimary` 提供者。`0xb0c0` 写入 `IOPMUBootStage=0xfe`，错误仅记日志不崩溃。`0x2bd8`（selector 0 `kIOWatchdogDaemonCheckEnabled`）返回 0 时走 `0x5ca8 -> 0xb0c0 -> sleep(2) -> exit(0)`；`0x2c90`（selector 1 `kIOWatchdogDaemonCheckin`）向内核续期 90 秒截止时间。
- 内核 `IOWatchdog`：`newUserClient` 强制 `type==1`、单客户端独占、`root` 与 `com.apple.private.iowatchdog.user-access`；`userspaceCheckin` 写 90 秒截止时间；`checkWatchdog` 仅在超时且未禁用/未 defang 时触发超时分支；`IOWatchdog::stop` 分派槽 273。

## 上游实现

[limingerf 58abced](https://github.com/limingerf/UniXNU-tb710fu/blob/58abced63c1b03c2fe5bbbafe2eabfa22ed2621d/package/Tb710fuWatchdog.cpp) 从元类地址计算 slide，手动构造 IOWatchdog，调用三参数 start，再注册服务。五处符号地址与 276 个虚表签名区分值均与 lapis 构建一致。对照 AppleARMWatchdogTimer 的虚表可以确定三个纯虚函数的职责。

| 槽 | 字节偏移 | 原生方法 |
|---|---|---|
| 272 | `0x880` | enableWatchdog |
| 273 | `0x888` | disableWatchdog |
| 274 | `0x890` | extendWatchdog |

该实现将三处均指向返回零的 `watchdog_pure_virtual_noop`，并在服务上设置 `IOPMUPrimary`。它没有对接 Gunyah 计时器或 PMU。[OnePlus 190aa67](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/190aa67ffd3069f0e4b33e0123f2e9b8c246e615/image/disabled-jobs) 使用禁用策略。[UniXNU 的连接测试](https://github.com/UniXNU/UniXNU/blob/62815157e9bd44a910fa8c727ad0f631d834796f/scripts/check-watchdogd-branches.py) 针对另一版二进制。

发布配置中 `wdt=-1` 使原生 IOWatchdog::start 清除 SoC、内核及用户态监控状态，跳过启用计时器的调用。`disable-watchdogd=1` 作用于 launchd 策略和 0015 的关键进程退出保护。二者均不提供 IOWatchdog 服务。

## 原厂驱动

`dt-base.tar.gz` 中的 `/hypervisor/qcom,gh-watchdog` 位于 `qcom,gunyah-hypervisor-1.0` 下，interrupts 为 `<0 0 4>`。`vendor_boot_b.img` 的 modules.load 先加载 qcom_wdt_core，再加载 gh_virt_wdt。主机模拟原厂模块各入口，在 SMC 指令前读取参数。

| 操作 | X0 | X1 | X2 |
|---|---|---|---|
| 开启 / 停用 | `0x86000005` | 3 / 2 | — |
| 读取状态 | `0x86000006` | 0 | — |
| 续期 | `0x86000007` | 0 | — |
| 设置预警时间 | `0x86000008` | 毫秒 | `0xffff` |
| 设置超时时间 | `0x86000008` | `0xffff` | 毫秒 |

[Linux Gunyah 驱动提案](https://lkml.iu.edu/2509.0/05544.html) 的功能号和控制位与原厂模块一致。原厂驱动分别设置预警与超时时间。预警和超时测试使用的数值是模拟输入。

`6a7f2ad` 的 ELF64 重定位回放补充了原厂模块细节：

- `gh_virt_wdt.ko`：13 项 `hret -> Linux errno` 映射为 `0->0`、`-1/-2->-95`、`10->-12`、`30/50..54->-13`、`31/32->-16`、`40/41/60/61->-5`、其余 `->-22`；状态位解码为 `X1[0]` 启用、`X1[31]` 过期、`X2` 距上次喂狗时间；具备重复启停状态守卫。
- `qcom_wdt_core.ko`：`qcom_wdt_register` 硬编码 `pet_time=9360 ms`、`bark_time=11000 ms`、`bite_time=bark+3000 ms=14000 ms`、`wakeup_irq_enable=1`；初始化顺序 `set_bark(11000) -> set_bite(14000) -> enable(3) -> reset`，`enable` 失败回滚清理；`PM_SUSPEND_MEM (3)` 挂起顺序 `reset -> disable(2)`，恢复顺序 `set_bark(11000) -> set_bite(14000) -> enable(3) -> reset`；`panic_timeout=0` 关闭、`>0` 续期并设为 `timeout*1000+10000 ms`。

## 可选 Gunyah 后端（默认关闭）

`f0a8577` 在 `package/Tb710fuWatchdog/{GunyahWatchdogCore.h,Tb710fuWatchdog.cpp}` 新增默认关闭的 Gunyah 后端（需显式 `tb710fu-gh-wdt=1`）：先只读探测 `0x86000006` 失败即回退，不伪造 `IOPMUPrimary`，用户态超期拒喂，并接入 `prepareStandby`/`restoreStandby` 与 `boardHaltRestart` 关机/重启关闭。实机缺口仍为：本启动链 Gunyah SMC 可达性与启动时所有权尚未实测；lapis 缺少真实 `IOPMUPrimary` 提供者。

## 验证边界

原厂 qcom_wdt_core 提供 suspend 和 resume 回调。当前 `package/Tb710fuInput/Tb710fuInputProbe.cpp` 的 gStandbyBoard 将 ArmCpu 的 tick 和 tick_s 设为零。系统待机时没有通过该接口续期。启用前需要明确 Gunyah 在本启动链中的可用性、现有计时器归属、睡眠期间计时行为和恢复时序。单独开启周期续期还可能掩盖用户态失去响应。

主机回放没有发出 SMC，无法证明固件接受请求、超时触发复位或睡眠恢复正常。当前版本保留 SIP、0015 和原有启动参数。watchdogd 的实机重启问题仍在。
