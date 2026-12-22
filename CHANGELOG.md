# TB520FU 变更记录

## RELEASE04 之后 · 账户服务、图形与启动时间

- 移植 [SoftwareAES 6940b69](https://github.com/UniXNU/SoftwareAES/commit/6940b69c651e760abef49b817b34693a1c0a9140) 至 `package/Tb710fuSoftwareAes.cpp`，新增 FairPlay Streaming `0x89c`（128/256-bit）、ECB/CTR 模式、可空 IV、弱符号 AKS 设备标识钩子（链接 `package/AppleKeyStoreHooks.cpp` 强符号）与扩展计数，并新增跨平台 ASan/UBSan 回归脚本 `tools/check_lapis_software_aes.py`（主机全通过；实机临时启动已验证 `NativeAES` 与 `AppleKeyStore` 注册活跃）。
- 在固定基线 `NativeMetal db624fa1` 之上新增 3 个上游精准正确性补丁（`0044`-`0046`）：同步 Rust CPU/GPU `BlitFillBuffer`、C++ 与 ObjC 的 UBWC 4.0 未压缩哨兵字节为 `0x1F`/`0x1F1F1F1F`（修复 Adreno 750 13/17 格式损坏，参考 `2c77683af35a7757dd4d60176b4c3a377e9b654d` 与 `9086d24b8db4b145645d43e799a8008694b6c6b0`）；提交前同步活跃渲染/并行编码器并保留未关闭 render pass，使用 `-fno-objc-exceptions` 兼容 RAII 守卫（参考 `f00ab658f21fe8a84852285a566747920ee9785c` 与 `24d15979cf470f90b312c2c5db42f41a80638e0b`）；合入 `2c77683` 中 4 处崩溃/UB 修复（`ir3_nir_cap_icache_loop_unroll` 弱回退返回 `bool`、`IbWriter::emit_context_reg_bunch` 清除 `last_pkt_was_wfi_`、`NMV2Library::_functions` 加锁、`nm_v2_extract_air_mtlb_data` 边界钳制）。主机通过全量构建及 Rust 单元测试；`3119b69`（`kern.uuid=2DF3AE7E-1FA5-37B1-9C94-95817222BE26`，GPU CDHash `3762a662e96f17d32d1d55d1deb77f49f11bdbf7`）在实机 Adreno 750 通过 UBWC 4.0 6 种格式绘制读回、8 线程并发 `newFunctionWithName:` 与并行编码器并发 `commit` 专项验收。
- 扩展 `watchdogd`、原厂 Gunyah 模块及内核 `IOWatchdog` 离线回放，核实非内部诊断版强制 `IOPMUPrimary`、`gh_virt_wdt` 错误映射与状态解码、`qcom_wdt_core` 原厂默认值（9360/11000/14000 ms）与挂起/恢复顺序、以及 `IOWatchdog::newUserClient`/`checkWatchdog` 语义。
- 新增默认关闭的 Gunyah 虚拟看门狗后端（`package/Tb710fuWatchdog/`，需 `tb710fu-gh-wdt=1`）、待机/关机接线与 C++17 ASan/UBSan 主机测试，参考 `limingerf/UniXNU-tb710fu@58abced63c1b03c2fe5bbbafe2eabfa22ed2621d` 复用 26C5035r 符号 VA 与 276 项 PAC 区分值，不伪造 `IOPMUPrimary`。
- 新增 [watchdogd 离线回归](docs/lapis-watchdog.md)，覆盖 26C5035r 连接失败位置、IOWatchdog 启动参数和原厂 Gunyah 调用。
- 在只读挂载 Preboot 前为 cryptexd 预建状态目录。bindfs 对 mkdir 查询已有目标，缺失时仍拒绝创建。

- selector 43 复用 [OnePlus 用户钥匙包](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/111362e0bb7c404b2d177937cc21308628916277) 的权限和锁定检查，支持会话及本人钥匙包的对称引用密钥，保留设备钥匙包格式。
- 区分引用密钥拒绝原因。新增账户服务日志过滤器及脱敏回归测试。
- 参考 [AppleKeyStoreState 5b99277](https://github.com/UniXNU/AppleKeyStoreState/commit/5b99277a106ebd9b6fbf2af4009fdd4bbcab8fb3) 支持 selector 31 的系统钥匙串和无参数配置查询，保留现有锁屏宽限期与写入权限。
- 移植 [AppleKeyStoreState f08daaa](https://github.com/UniXNU/AppleKeyStoreState/tree/f08daaacce161c5eb462c5fc29fc3aded248e1a9) 的 selector 43 对称引用密钥实现和主机用例，覆盖设备钥匙包上 class 10 的数据加解密，沿用本机钥匙串权限。
- 参考 [OnePlus eafb14c](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/eafb14c8c472b68987cfedef5d3aa38cdf8a05de) 持久化服务禁用项。保留 SIP 和现有禁用记录，分别报告强制启用、仍加载、缺席和查询失败。
- 参考 [OnePlus 7e91e2a](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/7e91e2a7e05e0a7e426c2cd835a522e1a3b653d9) 使用二进制 launchd 禁用策略，移除 `lapis-absentd` 替换、配套信任条目和 watchdogd 进程替换补丁。保留关键进程退出保护。
- 参考 [1df1fdd](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/1df1fdda33e2a5b105c80b7c909e2531a848895a) 的 UTC 构建时间下限，在 ArmDTPlatform 初始化日历时应用，消除东八区构建时间再减一天造成的 16 小时偏差。
- 账户登录和 APNs 的实机结果见[已知问题](KNOWN_ISSUES.md#apple-账户与-icloud)。

## RELEASE04 之后 · 设备身份

- 移植 [747d59d](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/747d59d6a01542fa80371e0482455a824db1b3c6) 的 DRID v2 记录和设备树属性。保留原有 ECID 和 Wi-Fi 地址，由主机在打包时应用同一份安装记录。
- 同步 [73212fd](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/73212fdacfc36c8b434a8048c50b9e73acb45694) 和 [aa4896e](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/aa4896eb57240184a5bbc6d1cbee0f206773c2e0) 的 V3 NVRAM 生成器、写入器及独立读取测试，保留 MLB 和 ROM 的变量 GUID。

## RELEASE04 之后 · 音频清理

- 去除扬声器启动及缓冲耗尽后的 240 帧淡入，保留静音、音量增益和静音预填充。
- 麦克风启动时使用 1 倍补偿增益，取代固定 85% 输入音量。输入滑块继续控制补偿增益。
- 本次构建的 HAL 替换基础缓存中的旧 HAL 信任条目。镜像与插件需配套使用。
- `3a1568c` 三次临时启动实测通过。首次播放、连续启停和闲置 10 秒后恢复均未听到爆音或断音。后两次重启分别保留 30% 未静音和 36% 静音，解除静音后仍为 36%。

## RELEASE04 之后 · 扬声器音量与静音

- 移植 [b5a798d](https://github.com/limingerf/UniXNU-tb710fu/commit/b5a798de9201145850babac5eb0d6c1187588234)。CoreAudio 成对保存扬声器音量和静音状态，播放前恢复。首次使用或记录无效时音量为零并静音。
- 旧 HAL 重启后从 81% 回到 85%。新版在两次临时启动后分别保留 28% 未静音和 36% 静音。静音时无声，解除静音后保持 36%，提示音清晰、无爆音。
- 本地构建同时生成签名 HAL 和配套信任缓存。详见 [构建说明](BUILD.md#扬声器-hal-与信任缓存)。

## RELEASE04 之后 · RootPolicies 与 dyld

- 移除 XNU 0042。SourceStorage 在加载 APFS 和创建 NativeUfs 前统一验证根策略，验证失败仍停止启动。
- 移植 [c3e8526](https://github.com/limingerf/UniXNU-tb710fu/commit/c3e8526a476af4eadb7bb849344a68b4d863f8d4)，在 4 KiB 页上为符合条件的用户空间预留保持 16 KiB 对齐。实机 32 次预留和 14 个系统动态库基址均满足对齐要求。

## RELEASE04 之后 · Terminal 短横线

- 移植 [NativeMetal 0043](https://github.com/limingerf/UniXNU-tb710fu/commit/d3e08794c05c207106bf0d8666fc8c031d2db595)，在新建 IOSurface 导入前逐页预读。Adreno740 恢复上游 `fabdf173` 的只读映射策略，移除 E220 特例。
- 保留与移除 E220 两版的 27 组图面读回均无坏像素，Clear Dark 和 Lapis Opaque 的 120、128 列窗口均通过输入、退格、粘贴及滚屏验证。详见 [A/B 对照](KNOWN_ISSUES.md#terminal-横线对照)。

## RELEASE04 · 2026-12-21 · 磁吸键盘触摸板与电量显示

基于 `v0.3-release03`，本地标签 `v0.4-release04`。实测镜像取自 `20b613b`，大小 66,555,904 字节，80 MiB FAT 剩余 185,344 字节。通过 Block ABI、内核回读、FAT、AVB、插件签名和 10 组 BootShim 模拟。镜像标识见 [BUILD.md](BUILD.md)。

- 移植 [tb710fu 的触摸板处理](https://github.com/limingerf/UniXNU-tb710fu/blob/58abced63c1b03c2fe5bbbafe2eabfa22ed2621d/package/Tb710fuInput/Tb710fuInputProbe.cpp#L3053-L3192)，保留 lapis 的 UART、键盘报文和媒体键。三指纵滑按滚动处理，横滑不再切换桌面。
- 11 组主机动作回放与上游一致。实机通过键盘输入、退格、Win+C/V、微移、单指轻点、双指滚动、双指轻点及按压右键、窗口拖放和三指手势。快速双指横滑未观察到误触。

- 补齐 ARM64 `powerd` 读取的 `AppleRawExternalConnected` 布尔属性，连接状态未知时保留上次结果。充电电流策略、采样周期和容量计算保持不变。
- 更新 lapis 标准 GLINK 查询测试，新增[电源属性发布回归测试](BUILD.md#电量显示主机回归)。电量修复候选版在同一次启动内覆盖电脑 USB 净放电、拔线及原装充电器供电，129 组配对采样中 `ioreg` 与 `pmset` 电量均一致。RELEASE04 实测镜像启动后首批 13 组 `ioreg`、`pmset` 和 IOPS 读数一致。

## RELEASE03 · 2026-12-21 · NativeMetal、WebKit 与并发转码

基于 `v0.2-release02`，本地标签 `v0.3-release03`。正式临时启动镜像来自 `d72c835`，大小 66,555,904 字节，80 MiB FAT 剩余 171,520 字节。通过插件签名与信任缓存、Block ABI、内核解压回读、FAT、AVB 和 10 组 BootShim 模拟。构建与插件恢复见 [BUILD.md](BUILD.md)。

### 主要变更

- NativeMetal 固定到 UniXNU/NativeMetal `db624fa1`，配套 limingerf/UniXNU-tb710fu `627d65fa` 的 18 个补丁和 `cf03f362` 的间接绘制依赖测试。修复 IOSurface 空几何、PM4 直接派发和非整组线程尾组处理。A750 共享 BGRA8 沿用上游布局选择，默认 UBWC。
- `390ca5e` 启用系统扩展只读视图。已确认 Safari 的独立 WebKit GPU 进程从系统扩展路径加载 NativeAdrenoMetal，Canvas 2D 和 WebGL 2 像素读回通过。
- `30ea633` 将完整编码样本的分片连续入队。`20c9b2d` 在 CPU 读取码流前同步 VPU 缓存。`507d189` 避免提交不完整的输入和缺少格式描述的样本，在等待确认前释放已完成帧槽位，并通过 `ecfr` 返回交付错误。
- `d72c835` 将 selector 3 的 IOSurface 列表改为每次调用独立保存。主机交错测试确认两个客户端的编号和数量互不覆盖。新增分片、客户端交错及转码逐帧校验测试。

### TB520FU 实机验收

在 8 核、8.902 GiB 可用内存和 192 GiB 持久化 Data 上使用 `fastboot boot` 临时启动。原生六项 Metal 测试通过。修正参数传递的 JavaScript 六项测试在本分支 `14203b6` 上通过。

| 测试 | 双路轮数 | 完整输出 | 校验帧数 |
|---|---:|---:|---:|
| 分阶段对照，含锁屏和前台混合负载 | 33 | 66/66 | 5,940 |
| 原装充电器供电，三项连续重叠 30 分 25 秒 | 389 | 778/778 | 70,020 |
| 合计 | 422 | 844/844 | 75,960 |

固定片源为 1280×720、30 fps、3 秒 H.264，使用 `Preset640x480` 输出 640×360。每个任务退出码均为 0，90 个显示时间戳与原片一致，解码后的 YUV420P 与空载参考逐字节一致。未复现此前的静默缺帧或双路失败。

长测中 Safari 前台完成 1,680,624 次 WebGL 2 绘制与读回。原生程序运行 1,865 秒，共 60,964 轮、2,438,560 次计算派发和 1,950,848 次绘制。WindowServer、WebKit GPU 和压测进程 PID 保持不变。两轮测试后均已临时启动 RELEASE02，核对原插件 CDHash、签名和 WindowServer 映射。

独立 panic 停机诊断镜像通过 7 组临时启动模拟，本轮未发生意外重启，未实机启动诊断版。电量显示不同步等限制见 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。

## RELEASE02 · 2026-12-21 · P0 第一批移植

基线为 RELEASE01（`c98e45fb`）和本地构建流程（`054c4734`）。构建命令及依赖见 [BUILD.md](BUILD.md)。

- UFS 使用原子忙槽计数，PRDT 直接写入传输描述符，保留 6 槽自适应等待阈值。导出的 ShengUfs 源码应用发布补丁，移除 `native_ufs_stats_text`。
- `native-ufs-root=1` 启用按需换入 I/O 提级。可用内存超过 8 GiB 时，空闲压缩延迟 180 秒启动，目标为可用内存的 70%，在压缩池达到一半时暂停补充压缩。活跃换入期间让出 CPU，保留常规 VM 回收。
- macOS 内核保留 DEVELOPMENT 引导参数，关闭 UBSan minimal runtime 和部分跟踪。仅为未指定活动模式的 locationd 设置 `OS_ACTIVITY_MODE=off`，规避同步状态采集与可达性回调间的死锁。
- A750 发布 AppleMetalOpenGLRenderer。仅在 TTBR0 切换时对 SMMU StateMismatch 最多重试 64 次，每次间隔 3 微秒。低温时减少 TSENS 读取，缩短 HFI 和 RPMh 初始等待，保留 12 档 OPP 和 E227 熄屏限频。
- ADSP 路由配置与其他设备共用 APPS SMMU 锁，缺少可共享的路由时选取空闲上下文，保留顶部 8 个 UFS bank。音频和蓝牙用户客户端启用默认锁，蓝牙增加管理员检查和接收长度限制。

### 主机验证

Linux 离线重编、arm64e 预链接、Block ABI、FAT、两张分离镜像 AVB 校验及 10 组 BootShim 模拟通过。UFS 主机测试、音频 798 项和蓝牙 326 项检查通过。

### 实机验证

TB520FU 通过 `fastboot boot` 临时启动，内核 UUID 为 `1C2E5496-4AB9-301D-BA57-00F9A664C0F1`。8 核在线，`hw.memsize=9558818816`，192 GiB APFS Data 以 `data-persist=2` 续接。

- UFS 四路并发各写 256 MiB，禁用文件缓存并同步落盘，重新打开后逐字节回验通过。
- 4,736 MiB 低可压缩内存全量回验通过。系统换出 181,049 页、换入 123,911 页，`vm.swapin_iotier_grants` 从 0 升至 7,745，压力等级从 2 恢复到 1。计数证明换入提级路径生效，未测量换入延迟改善幅度。
- 30 分钟连续观测共 31 次采样。每次经无线 SSH 写入并读回 32 MiB，连续绘制 16 帧到共享缓冲区纹理并抽检像素。各次均通过，WindowServer、Finder、Dock 进程保持不变。另完成 10 轮无线双向回传，每轮 10,824,928 字节，逐字节比对一致。
- 实机确认扬声器发声、触控拖动、键盘输入退格、触摸板滚动、菜单粘贴与 Win+V、按键熄屏和按键及双击唤醒正常。

沿用原有 HAL、信任缓存和 Wi-Fi 附件。普通纹理读回、Metal Compute、转码与 WCN7850 高负载限制见 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。分离镜像仅完成主机校验。
