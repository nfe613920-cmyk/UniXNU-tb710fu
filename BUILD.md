# TB520FU RELEASE04 本地构建

主分支 `tb520fu` 已包含 Terminal、RootPolicies、dyld 和扬声器状态持久化修复。复现 RELEASE04 使用标签 `v0.4-release04`。上一版为 `v0.3-release03`，RELEASE01 回退点为 `c98e45fb`。实测结果见 [CHANGELOG.md](CHANGELOG.md)。

本机发布文件为 `out/RELEASE04/tb520fu-xnu-release04.img`，直接取自 `20b613b` 的常规临时启动镜像。发布标签与该提交的构建源码一致。打包脚本沿用 `images/tb520fu-xnu-release01.img` 文件名。诊断镜像单独构建，不放入发布目录。

| 实测镜像 | 内核 UUID | NativeAdrenoMetal CDHash |
|---|---|---|
| RELEASE04 | `C5DF2EA1-C388-37CB-975B-52C590E8EB22` | `b8dc69c79327ee737756ca30b5419c5f33eaab66` |
| RELEASE03 | `BA7253B1-B061-38AA-9187-DBE0B05578D1` | `d1bca67bc29831302c30bdce1e608615b6ef34aa` |
| RELEASE02 | `1C2E5496-4AB9-301D-BA57-00F9A664C0F1` | `1934401776a5cea8f50387bef2a64ce48511c587` |

以上标识用于核对实测文件。独立重编时按该次构建日志核对插件 CDHash。

目标为 TB520FU（lapis），macOS 27.3（26C5035r），arm64e。
构建入口为 `release/release01/build.sh`。每次从当前提交和本机只读依赖建立新的构建树，重新编译 UEFI、XNU 和驱动，完成 prelink、镜像打包和主机校验。

## RootPolicies 与 dyld 实机对照

`3e9ddaf` 的运行内核 UUID 为 `544720AC-91FD-357B-AA75-40B4B053CED0`。用 `sysctl -n kern.uuid` 对照构建目录内 `mach.development.bcm2837.unstripped` 的 UUID，外层 `kernel.macho` 有独立 UUID。

临时启动验证了 1712 字节 RootPolicies 交接、只读密封根卷与 App 卷、192 GiB Data 跨重启读回和 16 MiB 文件复制。Calculator、Chess 可启动，原生与 JavaScript Metal 各通过六项，IOSurface 通过 27 组，转码 90 帧时间戳与输入一致。

## 运行

在本机发布项目根目录执行以下命令。该目录包含 `work/UniXNU-tb520fu` 和 `device-dump/boot-chain`。

```bash
deps="$PWD"
git clone --branch v0.4-release04 --no-hardlinks "$deps/work/UniXNU-tb520fu" metal-check
cd metal-check
export SDKROOT=/path/to/MacOSX26.1.sdk
git status --short --branch
JOBS=12 ./release/release01/build.sh "$deps"
```

已有检出需设置 `SDKROOT` 后执行最后一条命令，参数为发布项目根目录的绝对路径。构建使用 Git HEAD 中的源码，未提交的修改不参与编译。主机需要 Bash、Git、Python 3.11+、bubblewrap（支持临时 overlay）、LLVM/Clang、LLD、Make、CMake、Ninja、unifdef、Perl、mtools、dosfstools 和 avbtool。工作路径使用不含空格的普通目录，避开构建沙箱的临时目录 `/tmp`。

脚本禁用网络，将主机文件系统只读挂载，在 `out/release01-XXXXXXXX/` 下创建独立的可写构建树。内核阶段使用本地 Darwin 工具及 `release/release01/clang-arm64e-block` 选择内核 ABI。UEFI 使用 `RELEASE_CLANGPDB`、`SHIP_MODE=TRUE` 和原版 SMBIOS 构建日期。

## 源码与依赖

以下路径相对于依赖根目录中的 `work/UniXNU-tb520fu/`。定制组件从本地 Git 对象检出指定提交，再应用本仓库的板级文件和补丁。ShengUfs 的发布补丁由 UFS 适配器在导出固定提交后应用，随后依次应用 `patches/ufs/` 的 0013 至 0016。构建使用的版本列在 `upstream.lock.json`、`unixnu.lock`、子模块 gitlink 和下表中。

| 组件 | 基线 | 仓库内的定制 |
|---|---|---|
| uefi-sheng | 66421cb7 | `uefi/tb520fuPkg/`、`firmware/patches/0001-simplefb-*.patch`、`patches/release01/uefi-sec.patch` |
| UniXNU | 0c1bac3d | `patches/release01/unixnu-boot.patch`、`unixnu-xnu.patch`、`unixnu-swapin.patch`、`unixnu-ubsan.patch` 和 `tools/linux/tb520fu/cc-kext.patch`（arm64e 运行库） |
| DarwinBoot | 5243c68e | `patches/release01/DarwinBoot.patch` |
| Adreno740 R16 | fabdf173 | `patches/release01/Adreno740.patch`、`Adreno740-smmu.patch` |
| ArmCpu | 071fc8ef | `patches/release01/ArmCpu.patch` |
| ShengUfs | 8f7ea0f2 | `patches/release01/ShengUfs.patch` |

本地只读输入包括以下内容。

- `external/NativeMetal`、`.work/UniXNU` 及其子模块、`.work/Adreno740`、`.work/uefi-sheng` 的 Git 对象。UniXNU 自带的 Adreno740 子模块与 R16 分别检出。
- `.work/uefi-sheng/` 下的 Common/Mu、Common/Mu_OEM_Sample、Silicium-ACPI、OpenSSL 和 Binaries（含 TB520FU 专用固件）。
- `.work/UniXNU/out/feeds/` 的固定版本依赖及已编译的 Mu BaseTools，`.work/UniXNU/out/ipsw/26C5035r/kernelcache.decompressed`。
- `.work/UniXNU/out/tb710fu/macos-27.3-26C5035r/tb710fu_macos/tree/.cache/` 下的 `linux/{Libc,llvm-project}`、`sources/`（含 Ath12k 依赖和 Apple 头文件清单）及 `xnu-work/EXTERNAL_HEADERS/TrustCache/*.h`。头文件按上游清单校验。
- `.work/linux-tools`、`.work/otg-binaries-cache` 和 `.work/lapis/sim`。
- `.work/lapis/release01/` 下的 `base-payload.fat`、`lapis_8g9.adt`、`power-wifi.addon`、`tc-audio.bin`、`data192.dbr`。基础信任缓存匹配 RELEASE04 的 HAL。
- 发布项目根目录 `device-dump/boot-chain/` 下的原厂 `boot_b.img`、`vendor_boot_b.img` 和 `pineapplep-v2.dtb`。

## lapis 设备身份

RELEASE04 之后的身份分支从发布项目根目录读取 `identity/lapis/IDENTITY.BIN`。同一台平板的所有构建和新检出共用这份 64 字节 DRID v2 记录。备份时连同原始 `lapis_8g9.adt` 一起保存。记录丢失时从备份恢复。镜像含本机标识，只用于对应设备。

仅首次为新安装初始化时执行以下命令。先将 `deps` 设为发布项目根目录，将 `LAPIS_WIFI_MAC` 设为该设备 Wi-Fi 接口的 12 位十六进制地址（无冒号）。工具保留 ADT 原有的 ECID，随机生成本次安装使用的序列号和 MLB。已有记录时拒绝覆盖。

```bash
(
    umask 077
    mkdir -p "$deps/identity/lapis"
    python3 -B tools/lapis_adt_identity.py \
        "$deps/work/UniXNU-tb520fu/.work/lapis/release01/lapis_8g9.adt" \
        "$deps/identity/lapis/IDENTITY.BIN" init "$LAPIS_WIFI_MAC"
)
```

常规构建从只读输入生成独立的 `images/lapis_8g9.adt`。根节点提供序列号和 MLB，`/chosen` 提供 Wi-Fi 地址和 64 KiB V3 NVRAM。ROM 使用同一 Wi-Fi 地址。两个启动入口共用该 ADT。

构建后将 `dest` 设为本次输出目录，执行以下命令核对两张镜像中的 FAT、重新生成的 ADT 及按 GUID 读回的 MLB 和 ROM。

```bash
python3 -B tools/check_lapis_identity.py "$deps" "$dest"
python3 -B tools/check_lapis_boot_services.py "$dest"
```

第二项检查核对打包内核的二进制任务策略，运行本次构建的策略写入循环和 ArmDTPlatform 时钟代码。内核构建使用 UTC。没有可用 RTC 或 RTC 落后时以构建时间为下限，更晚的 RTC 读数优先。保留本次构建树和未剥离内核供检查使用。

### 软件钥匙串

主机需有 C++17、OpenSSL 开发库、ASan 和 UBSan。使用包含 OnePlus 提交 `190aa67` 的本地 Git 仓库，运行其 platform-keystore 测试。测试使用本地驱动。selector 31 覆盖无参数读取、系统钥匙串句柄 -6、相邻保留句柄和写入限制。selector 43 支持设备、会话和本人用户钥匙包的对称引用密钥。测试覆盖 class 10、bag -3 的创建、加密、解密、包装、组合操作、ACL 和损坏数据拒绝。另用 26C5035r 的 ctkd 权限集合检查描述符输入输出、输出容量和非对称请求。用户钥匙包覆盖 -2 与 -501 互通、跨用户和跨设备域拒绝、锁定拒绝、重载后解密。主机测试使用模拟客户端，不运行 CryptoTokenKit 或 Security.framework。

```bash
python3 -B tools/check_lapis_keystore.py "$deps/work/UniXNU-tb520fu/out/upstream/onepluspad-2pro-macos"
python3 -B tools/check_lapis_software_aes.py -v
```

第二条检查使用 ASan 与 UBSan 编译运行 `package/Tb710fuSoftwareAes.cpp`（来自 `UniXNU/SoftwareAES @6940b69c651e760abef49b817b34693a1c0a9140`），覆盖 CBC/ECB/CTR、可空 IV、`0x899`/`0x89c`/`0x8a4`、AKS 强符号联动、密钥清零与构建锚点契约。

### 账户服务日志判读

候选内核仅在首次遇到每类拒绝时输出固定的 `AppleKeyStore: selector 43 refused` 原因。类别包括钥匙包不可用、非对称创建请求、无效 DER 请求和不支持的操作或密钥对象。该日志不含原始请求、密钥、UID 或账户信息。它只说明本次启动中出现过该类请求，无法单独归因到某次认证。

`tools/lapis_account_events.awk` 读取 macOS `log show --style compact --info` 的标准输入。采样时在来源端过滤，仅保留日期、时间、进程和固定事件类别。主机回归使用合成日志。

```bash
python3 -B tests/lapis_account_events.py
```

### watchdogd 离线回归

使用 BootShim 的 Unicorn 环境、LLVM 工具、lz4 和 cpio。输入为本地 26C5035r 的 watchdogd arm64e 切片、发布项目的 Android 设备备份，以及含 `58abced63c1b03c2fe5bbbafe2eabfa22ed2621d` 的 limingerf/UniXNU-tb710fu Git 仓库。

```bash
.work/lapis/sim/bin/python -B tools/check_lapis_watchdogd.py out/aks43/watchdogd.arm64e
.work/lapis/sim/bin/python -B tools/check_lapis_gunyah_watchdog.py "$deps/device-dump"
.work/lapis/sim/bin/python -B tools/check_lapis_watchdog_kernel.py "$dest" out/upstream/limingerf
```

三项分别覆盖原版进程的 IOKit 连接分支、原厂模块进入 SMC 前的参数、打包内核 ABI 与默认启动项的监控状态（含非内部诊断 `IOPMUPrimary`、`gh_virt_wdt` 错误映射与 `qcom_wdt_core` 挂起/恢复顺序及 `IOWatchdog` 语义）。详见[看门狗分析](docs/lapis-watchdog.md)。

主机 C++17 ASan/UBSan 状态机单元测试：

```bash
mkdir -p build
c++ -std=c++17 -O2 -Wall -Wextra -Werror -fsanitize=address,undefined -fno-omit-frame-pointer \
  -Ipackage/Tb710fuWatchdog tests/tb520fu_gunyah_watchdog.cpp -o build/tb520fu-gunyah-watchdog-test
UBSAN_OPTIONS=halt_on_error=1 build/tb520fu-gunyah-watchdog-test
```

### launchd 服务策略

发布配置使用 `disable-watchdogd=1` 和 `deny-exec=none`。内核只在系统禁用文件不存在时写入二进制初始表，保留已有的 `/private/var/db/com.apple.xpc.launchd/disabled.plist`。显式传入自定义 `disable-jobs` 仍会用扩展 XML 列表覆盖该文件。

内核将一次性任务 `org.unixnu.lapis.policy` 写入 Data 的 `/Library/LaunchDaemons`。任务启动后删除自己的 plist，等待 20 秒，通过 launchctl 对 `com.apple.watchdogd`、`com.apple.mobileactivationd` 和 `com.apple.security.cryptexd` 应用禁用项。已有禁用项保持不变，新增记录供下次系统导入任务时读取。SIP 保持开启，不对系统服务执行 bootout。保留补丁 0015 的关键进程退出保护。临时启动也会改变 Data 上的系统禁用项。

进入桌面后，用以下命令区分禁用记录、已加载任务和反复启动。只有三个目标都记录为 `override=disabled job=absent` 时任务才返回成功。`loaded` 表示任务仍加载，`force-enabled` 表示系统强制启用，`unknown` 表示无法确认状态。稍后对照各任务的启动次数和最后退出原因。

```sh
launchctl print system/org.unixnu.lapis.policy
launchctl print-disabled system
for job in watchdogd mobileactivationd security.cryptexd; do
    launchctl print "system/com.apple.$job"
done
```

## 扬声器 HAL 与信任缓存

复现清理版实测镜像使用 `3a1568c`，上一版音频实测提交为 `27377cb`。Linux 构建复用 NativeMetal 的 SDK、ld64 和 rcodesign，输出目录下有三份配套文件。

- `audio/Tb710fuAudio.driver/` 是签名后的 arm64e 插件。保留整个目录，包括 Info.plist 和 CodeResources。
- `audio/trust.json` 记录本次 HAL 的 CDHash。
- `images/tc-audio.bin` 写入 FAT 的 `EFI/UniXNU/Payloads/kernel.macho.trustcache`。本分支替换 GPU 和 HAL 条目，owner 模块排序后共有三项，后续模块保持原样。

HAL 独立安装在 Data 卷的 `/Library/Audio/Plug-Ins/HAL/Tb710fuAudio.driver`。仅临时启动不会替换 HAL。安装前备份原目录，配套使用同次构建的镜像和插件。回到仅信任旧 HAL 的镜像前恢复原插件。

`3a1568c` 实测内核 UUID 为 `62D8F507-B5A5-3F7A-ACFB-CB8739D1DBFC`，HAL CDHash 为 `4b2f4325b1f9ebe00f98df0c7bf14d7a2a5670c5`。清理版信任缓存仅包含该版音频插件的条目，无法用于加载上一版 HAL。

`27377cb` 实测版本的 HAL CDHash 为 `cf6ab9329c18709f20461f3dc28c970b9da1fab2`。核对时以当前构建的 `audio/trust.json` 为准。用 `codesign --verify --strict` 检查插件目录，并将 `codesign -dv --verbose=4` 的 CDHash 与记录比对。重启后先读取音量和静音，再进行播放测试。

Linux 音频驱动与回调检查使用 `python3 scripts/check-tb710fu-audio-host.py` 和 `python3 scripts/check-tb710fu-mic-host.py`。macOS 上可执行以下存储测试，模拟 CoreAudio 主机和 IOKit 调用，无需播放声音。

```sh
mkdir -p build
xcrun clang -Wall -Wextra -Werror -Ipackage/Tb710fuAudio \
  tests/tb710fu_audio_output_test.c -framework CoreFoundation -framework IOKit \
  -o build/audio-output-test
build/audio-output-test
```

## NativeMetal 离线输入

RELEASE04 从 `external/NativeMetal` 的 Git 对象检出 `db624fa171b0a414a6fd400b20a479749941d123`。板级补丁顺序见 `scripts/build-tb710fu-native-metal-v2.py`。以下依赖位置相对于上面的本机依赖仓库，构建时只读。SDK 需提供 IOGPU.tbd。

- `out/upstream/mesa` 是 Mesa `85fda3b36405bcaea8bffc64aa4f2651dc90770d` 的 Git 仓库。只编译 NIR 和 IR3 需要的 11 个静态库。
- `out/nm-tools/venv` 为 Python 环境，包含 Meson、Mako、PyYAML、packaging、ply 和 zopfli。主机提供 Ninja、Clang 23、LLVM 的 ar、objcopy、strip、otool、nm、lipo 和 LLD。
- `out/nm-tools/rustup` 为 Rust 1.98.0 的 RUSTUP_HOME，含 rust-src。主机提供 rustup 及 cargo 代理。`out/nm-tools/cargo/registry/{index,cache}` 需包含该版本标准库的 build-std 依赖。构建复制这两个目录到本次输出并使用离线模式。
- `out/nm-tools/darwin/bin/ld` 为 cctools-port `0fe50ced` 构建的 ld64 956.6，链接 apple-libtapi `2a570547`，需支持 arm64e 和 SDK 的 TAPI v4。Meson 配置使用 LLD，最终插件由 ld64 链接。
- `out/nm-tools/sign/bin/rcodesign` 来自 apple-codesign 0.29.0，生成 4 KiB 页的 ad hoc 签名。构建校验可执行页、Info.plist 与 CodeResources，将新插件的 CDHash 写入原 owner 模块并保持排序，其余信任模块按原字节保留。

构建只替换原始 `power-wifi.addon` 内的四个插件文件，保留发布标记、Wi-Fi 和其余附件。内核采用 LZMA preset 8，ADSP 固件使用 Zopfli 生成相同格式的 zlib 流，解压后与原文件逐字节比对。FAT 仍为 80 MiB。

**插件路径**　`gpu-addon=1` 将变更的插件文件部署到 Data，临时启动也会更新。RELEASE03 和 RELEASE04 的 `gpu-bundle-system=1` 让 UniXNU 将 GPU 目录以只读方式叠加到系统扩展目录，同时遮盖原搜索路径。这两个挂载仅在本次启动有效。

| 镜像 | 运行时检查的插件路径 |
|---|---|
| RELEASE03、RELEASE04 | `/System/Library/Extensions/NativeAdrenoMetal.bundle` |
| RELEASE02 | `/Library/GPUBundles/NativeAdrenoMetal.bundle` |

运行版本以对应路径下 `Contents/Resources/gpu-build.json` 的 `driver_rev` 及 `codesign -dv --verbose=4` 的 CDHash 为准。用 `codesign --verify --strict` 检查签名。在 RELEASE04 上核对挂载点和 `com.apple.WebKit.GPU` 的实际插件映射，Safari 主进程可单独加载插件。使用 RELEASE02 临时启动可重新部署原插件。

## 电量显示主机回归

在仓库根目录运行以下两项测试。

```sh
python3 scripts/check-tb710fu-power-host.py
python3 tests/tb520fu_battery.py
```

第一项验证 lapis 的 21 个标准 GLINK 查询、容量取整和接电净放电状态。第二项编译 `Tb710fuBattery::publish()` 中的电源属性发布片段，覆盖接电充电、接电净放电、连接状态未知和拔线。测试按 [Apple PowerManagement 的稳态放电规则](https://github.com/apple-oss-distributions/PowerManagement/blob/d415e45501842834a280930c3eed9186544a67f0/pmconfigd/BatteryTimeRemaining.m#L1587-L1599) 模拟显示值，预期从 20% 升到 78%。主机测试不运行 macOS 的 `powerd`。

## 磁吸键盘触摸板

RELEASE04 采用 [tb710fu 的 Pogo 触摸板处理](https://github.com/limingerf/UniXNU-tb710fu/blob/58abced63c1b03c2fe5bbbafe2eabfa22ed2621d/package/Tb710fuInput/Tb710fuInputProbe.cpp#L3053-L3192)。保留 lapis 的 UART 和键盘报文格式。单指轻点为左键，双指轻点或按压为右键，两指及以上按前两指的纵向中点滚动。三指滑动不再发送 Control 加方向键。多媒体码 `0x0392` 切换触摸板，需要实机确认键盘是否发送该码。

```sh
mkdir -p build
c++ -std=c++17 -O2 -Wall -Wextra -Werror -fsanitize=address,undefined \
  tests/tb520fu_pogo_pad.cpp -o build/tb520fu-pogo-pad
build/tb520fu-pogo-pad
```

主机测试覆盖轻点释放、物理按键消抖、触点切换、微移累积、多指滚动和触摸板开关。本轮实机未观察到误点击。上游双指横滑不产生水平滚动，快速抬指可能触发右键。

## Terminal 横线回归测试

使用本机 SDK 与 Darwin 链接器编译 [IOSurface 导入测试](tests/tb520fu_surface_import.m)。

```sh
mkdir -p out/terminal
clang -target arm64-apple-macos27.0 -isysroot "$SDKROOT" \
  --ld-path="$PWD/out/nm-tools/darwin/bin/ld" -fobjc-arc -Wall -Wextra -Werror -O2 \
  -framework Foundation -framework IOSurface -framework Metal \
  tests/tb520fu_surface_import.m -o out/terminal/surface-import
out/nm-tools/sign/bin/rcodesign sign -C /dev/null out/terminal/surface-import
```

在平板运行 `./surface-import`。每次新建 1280×768 BGRA8 图面，导入只读 Metal 纹理后由 CPU 写入全白并回读。每种缓存模式下分别直接导入、仅读锁并查询基址、读锁内每 4 KiB 预读后导入，各三轮。每行 `badPixels` 统计不等于白色的像素，`zero16` 统计按 16 像素对齐且恰长 16 像素的连续全零段。退出码 0 表示全部通过，1 表示检测到坏像素，2 表示测试未能完成。

主分支的修复版验收需核对运行插件 CDHash，并确认全部 27 行为零。另在 Terminal 的 Clear Dark 和 Lapis Opaque 窗口下分别用 120 列与 128 列输入、退格、滚屏，观察短横线和光标经过后的变化。实机对照结果见 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。

## 六项 Metal 对照测试

在仓库根目录使用上面的 SDK 和工具链编译[原生测试](tests/tb520fu_metal.m)。

```bash
mkdir -p out/metal-grid-check
clang -target arm64-apple-macos27.0 -isysroot "$SDKROOT" \
  --ld-path="$PWD/out/nm-tools/darwin/bin/ld" -fobjc-arc -Wall -Wextra -Werror -O2 \
  -framework Foundation -framework Metal tests/tb520fu_metal.m -o out/metal-grid-check/tb520fu-metal
out/nm-tools/sign/bin/rcodesign sign -C /dev/null out/metal-grid-check/tb520fu-metal
```

在 macOS 上运行 `./tb520fu-metal`。程序直接传递 `MTLSize` 和 `MTLRegion`，对两种线程组规模和 `dispatchThreads` 各执行 32 轮，每轮重置并核对全部输出。纹理测试检查上传、普通渲染和缓冲区支持的渲染结果，逐像素比较 512×512 BGRA8 数据。普通纹理读回前将目标填为 `0xa5`，便于区分未写入和读到零。任一项目失败时退出码非零。

使用 `osascript -l JavaScript < tests/tb520fu_metal.js` 运行同一组用例。脚本通过 `NSInvocation` 按 arm64 的 64 位字段布局传递网格和区域，检查命令缓冲区状态并抽检输出。两种测试均应逐项核对，原生程序覆盖全部元素和像素。

### 纹理布局与持续负载

在 RELEASE03 上分别启动以下进程。比对 `NM-TEX-LAY` 中 512×512、格式 80、用法 0x5 的纹理，默认组应为 `UBWC`，对照组应为 `LIN`。

```bash
NATIVE_METAL_LOG_TEX_LAYOUT=1 ./tb520fu-metal
NATIVE_METAL_LOG_TEX_LAYOUT=1 NATIVE_METAL_DISABLE_SHARED_RT_UBWC=1 ./tb520fu-metal
NATIVE_METAL_LOG_TEX_LAYOUT=1 osascript -l JavaScript < tests/tb520fu_metal.js
NATIVE_METAL_LOG_TEX_LAYOUT=1 NATIVE_METAL_DISABLE_SHARED_RT_UBWC=1 osascript -l JavaScript < tests/tb520fu_metal.js
```

`caffeinate -di ./tb520fu-metal --stress 1800` 在六项通过后运行 30 分钟。每轮向 1,048,576 个元素连续派发 8 次位运算，轮换抽检 1,024 个结果。随后执行 32 次小规模计算、一次纹理上传读回及两组各 16 帧渲染读回。程序按分钟输出累计轮数、派发和绘制次数，计数不含开头六项。记录进程退出码、WindowServer、Dock、Finder 的 PID 和 `pmset -g batt`、`pmset -g therm` 输出。

在 Safari 打开[图形测试页](tests/tb520fu_webgl.html)，检查 Canvas 2D 单像素读回及 WebGL 2 连续 600 帧绘制读回。页面标题显示结果。通过本机 HTTP 服务加载时，页面还会请求 `/result/<结果>`，可从访问日志读取。

长测使用前台 Safari，在同一页面持续执行绘制和像素检查，每 200 次上报计数和可见状态。实测将页面的 600 帧停止条件改为运行 1,900 秒，每批绘制 100 次后通过定时器让出主线程。原生程序使用 `--stress 1865`。确认两项均在运行后，连续启动两路 `avconvert`，每轮等待两路退出后立刻开始下一轮，三项重叠至少 1,800 秒。主机通过无线 SSH 同时保存日志、取回视频并逐个校验。记录启动时间和进程 PID，并对照 `pmset -g batt` 与 `ioreg -r -c IOPMPowerSource` 的容量读数。

### VideoToolbox 编码样本分片

在仓库根目录执行主机测试，覆盖 16 KiB 消息边界、三段样本重组、丢帧通知及中途和末段入队失败。

```bash
mkdir -p out/metal-webkit
g++ -std=c++17 -Wall -Wextra -Werror -fsanitize=address,undefined -fno-omit-frame-pointer \
  -Ipackage/Tb710fuIris/qcom-iris/kernel tests/tb520fu_vt_sample.cpp -o out/metal-webkit/vt-sample
UBSAN_OPTIONS=halt_on_error=1 out/metal-webkit/vt-sample
```

实机对照使用同一段 1280×720、30 fps、90 帧 H.264 视频，分别在空载和上述压测期间运行 `avconvert --source in.mp4 --preset Preset640x480 --output result.mp4`，每次使用独立输出名。记录每次退出码、VTEncoderXPCService 和 Metal 日志，并解码核对 640×360 输出的 90 帧。Metal 提交成功仅覆盖转码流程的一部分。

在仓库根目录执行以下主机回归。第一项用两个客户端交错执行驱动的 selector 3。第二项需要 FFmpeg 和 ffprobe，输入依次为原片、已确认的同版本空载参考和各任务的预期输出路径。

```bash
python3 tests/tb520fu_vt_clients.py
python3 tests/tb520fu_transcode.py in.mp4 idle-default.mp4 run-a.mp4 run-b.mp4
```

逐个列出任务路径，避免通配符漏掉未生成的文件。校验器按视频流时基比较 90 个显示时间戳，再逐字节比较解码后的 YUV420P。任何任务缺失、时间戳不符、解码失败或画面不同均返回非零。适用范围为上述固定片源和预设。

## 独立 panic 停机诊断镜像

```bash
JOBS=8 ./release/release01/build.sh "$deps" --panic-hold
```

构建只在本次输出树的 XNU 补丁序列中追加 `patches/release01/panic-hold.patch`。诊断版只生成临时启动镜像 `images/tb520fu-xnu-panic-hold.img`，执行 7 组临时启动模拟，沿用常规版的启动参数、Data 和插件配置。常规版使用不带该选项的构建命令。

诊断版在 `kdp_machine_reboot_type(kPEPanicRestartCPU, …)` 进入 XNU 的 `panic_spin_forever()`。对照时从主机持续记录日志、供电状态、SSH 连通性和启动时间。若出现停机，可能需要手动重启。停机也可能来自死锁，硬件复位仍可发生。该镜像不保存跨重启 panic 日志。

两次独立编译的插件 CDHash 可能不同。做同插件对照时，将 `normal` 和 `diag` 分别设为同一提交的常规和诊断构建输出目录，在仓库根目录使用 Bash 重新打包。以下命令保留两次独立构建，在 `$diag/paired/` 生成使用常规版 UEFI、插件和信任缓存的诊断镜像。

```bash
set -eu
pair="$diag/work/board/.work/lapis/paired"
mkdir "$pair"
cp -a "$diag"/images/{check-block.py,fix_crc.py,instructions.py,pack-release.py,unixnu.toml,base-payload.fat,data192.dbr,lapis_8g9.adt} "$pair/"
cp "$normal"/images/{SILICIUM_UEFI.fd,power-wifi.addon,tc-audio.bin} "$pair/"
ln -s work/board/.work/lapis/paired "$diag/paired"
PYTHONDONTWRITEBYTECODE=1 python3 -u "$pair/pack-release.py" >"$diag/paired.log" 2>&1
```

## 输出与校验

启动时打印本次输出目录。`build.log` 记录源码版本、编译及校验结果，`work/board/.work/artifacts/build-result.json` 记录内核阶段和 ABI。预链接内核位于 `work/board/.work/UniXNU/out/tb710fu/macos-27.3-26C5035r/tb710fu_macos/kernel/kernel.macho`。

常规版 `images/` 包含 `SILICIUM_UEFI.fd`、`kernel.lzma`、`payload.fat`、`tb520fu-xnu-release01.img`、`boot.img` 和 `vendor_boot.img`。打包阶段核对以下项目。

- Block 描述符认证及重签名指令 `autda` 和 `pacda`。
- LZMA 解压回读、80 MiB FAT 的六项文件内容、`data-persist=2`、无 `data-reset`、CRC32 `0x7b2560cb` 和 `fsck.fat -n`。
- 两张分离镜像的 AVB footer，以及临时启动 7 组、持久化启动 3 组 Unicorn BootShim 模拟。

### cryptexd 状态目录

0058 在创建 OS Cryptex 父目录后、挂载 Preboot 前，以启动进程身份在 Data 的 `/private/var/ngpu/preboot` 下创建 `com.apple.security.cryptexd`，请求模式与 26C5035r 一致（0705）。已有目录保留原属性。创建失败单独报告，OS 与 App Cryptex 挂载继续执行。

0059 对 bindfs 的 mkdir 请求只向下传递 LOOKUP。已有条目由 XNU 返回 EEXIST，cryptexd 随后执行 openat 和 realpath。主机检查 `tools/check_lapis_boot_services.py` 从构建树提取查询分支，验证已有和缺失目标、权限错误以及普通创建、删除和重命名限制，并核对打包内核中的状态路径。

## 复现范围

内核包含编译时间、构建路径和链接 UUID，FAT 目录项和 AVB footer 也包含每次打包生成的元数据。主机校验覆盖编译与打包。设备启动和外设验收独立进行。
