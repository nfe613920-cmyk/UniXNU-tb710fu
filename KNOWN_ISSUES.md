# TB520FU 已知问题与剩余限制

## Apple 账户与 iCloud

`5e43a14` 两次临时启动均读回同一组序列号、MLB、ROM 和 ECID。Wi-Fi LinkQuality 为 100，首次启动的 `apsd` 获取证书后连接 5223 端口，第二次复用证书并连接 443 端口。两次各有 49 项推送令牌获确认。

系统设置和 App Store 在提交凭据后都返回 `com.apple.AppleIDAuthSupport Code=2`，底层为 `AKAuthenticationServerError -20970`。此前的 `-7012` 出现在请求补全登录信息时。App Store 首页及搜索可用，iCloud 同步因账户未登录而未验证。AuthKit 记录 Anisette 成功、设备认证失败且该错误不阻断请求。服务端拒绝的具体原因尚未确定。

本机 AppleKeyStore 的权限表与 OnePlus 的 `KeyStoreStandIn` 一致，预链接内核包含 FairPlayIOKit 和 AppleCredentialManager。`c533631` 实机确认启动日历以 UTC 构建时间为下限，网络校时和 APNs 重连均早于登录失败。离线时旧镜像的初始时间仍会落后。

同轮系统设置于 19:28:11 返回 `-20970`，App Store 于 19:29:32 报告一次 [NSURLErrorServerCertificateUntrusted（-1202）](https://developer.apple.com/library/archive/technotes/tn2232/_index.html)，19:29:58 登录返回 `-20970`。证书错误缺少目标主机和信任评估详情，无法归因到登录请求。

关闭 Clash 后，原 Wi-Fi 和独立蜂窝热点下系统设置与 App Store 四次登录都在 SRP 阶段返回 `-20970`，未复现 `-1202`。两种网络下四个抽样域名的 TLS 校验均通过。BAA 失败链包含 MobileActivation `-1`、NSOSStatus `-26275` 和 CryptoTokenKit `-3`（TKErrorCodeCorruptedData）。

`83987d4` 两处登录均在 `SecKeyCreateRandomKey_ios` 创建引用密钥时记录 `AKSError=-536870212`（`0xe00002bc`）。该值匹配本地未实现选择器的通用错误，但日志没有给出 selector 编号。未证实 BAA 失败导致 SRP 拒绝。

[UniXNU AppleKeyStoreState](https://github.com/UniXNU/AppleKeyStoreState/tree/f08daaacce161c5eb462c5fc29fc3aded248e1a9) 在 macOS 默认关闭软件引用密钥，启用后的实现也只支持对称密钥。本分支对 selector 43 返回 `0xe00002c7`，没有提供硬件密钥。移植后的 OnePlus 主机测试覆盖此返回值、钥匙串和 FileVault 操作。`5e526f6` 实机上 AKSError 变为 `0xe00002c7`。两次登录仍返回 CryptoTokenKit `-3`、`-26275` 和 `-20970`。

### secd 与系统钥匙串

`5e526f6` 在 07:27:19 出现 21 条 `-25291` 记录，SecCritical、SecError 和 item 各 7 条。日志未保留调用者、钥匙串域或失败操作，不能据此确定独立失败次数。两次 SRP 拒绝分别在 07:27:49 和 07:28:30。主机已复现 selector 31 将系统句柄 -6 误判为用户句柄的问题。尚未确定该调用与实机错误的关系。

### 认证服务与 Cryptex

本机与 [UniXNU 26C5035r](https://github.com/UniXNU/UniXNU/blob/62815157e9bd44a910fa8c727ad0f631d834796f/profiles/os/macos-27.3-26C5035r/profile.toml) 均使用 AppleCredentialManager 软件模式。App Cryptex 通过经过验证的独立只读 APFS 卷挂载。[OnePlus 的 Preboot 方案](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/cf3b9c2f2faad4447b2fdb3a8cf56ef5333829c9) 依赖同一系统盘里的 Preboot 卷。[启动约束接口](https://github.com/yzddmr6/onepluspad-2pro-macos/commit/1fc9d07aac36b02e5de04624e9c4199b12de6b16) 针对 26C62 的 AMFI 导入。上轮 AuthenticationServicesAgent 与 PasswordBreachAgent 均出现约束不匹配记录，随后均观察到运行中的进程。

## launchd 服务重启

`5e526f6` 的二进制初始配置包含六个标签，进入桌面后运行域与磁盘文件均仅保留 CSCSupportd、mdmclient.daemon.runatboot。watchdogd、mobileactivationd 和 cryptexd 截至 07:28:44 各启动 14 次。前两者最后收到 SIGTRAP，后者为 OS_REASON_LIBSYSTEM。尚未确定改写禁用表的进程。新任务的延迟执行及各目标的卸载结果需实机确认。

`bb718fb` 的 `mobileactivationd` 和 `watchdogd` 标记为 disabled 后仍各启动 49 次，最后均收到 SIGTRAP。`83987d4` 的 `lapis-absentd` 文件签名通过，但系统任务的启动约束拒绝运行该程序，launchd 随后移除了 mobileactivationd 和 cryptexd。当前候选保留系统启动约束，使用任务禁用策略。`mobileactivationd` 曾出现 force-enabled 属性，仍有再次拉起的风险。

`83987d4` 的四次采样均未找到 watchdogd，运行域及落盘禁用列表也没有它。26C5035r 的原始任务设置了 `KeepAlive.SuccessfulExit=false`，含 IOWatchdog 匹配事件和 Mach 服务。XNU 补丁 0015 只改变进程退出后的 panic 判定，不负责停止或卸载任务。现有日志没有 watchdogd 导入、退出或移除记录，无法区分启动时跳过与后续移除。UniXNU 的 launchd 和 watchdogd 主机模拟固定了其他版本的二进制，不能用于本构建归因。

## NVRAM 持久化范围

V3 NVRAM 每次启动从镜像载入。跨构建保留的是安装记录中的设备身份，运行时对其他 NVRAM 变量的修改不会写回镜像。

## 扬声器状态持久化

`27377cb` 的 HAL 已通过临时启动的音量、静音恢复和播放验证。旧 HAL 的内存音量不会迁移。首次安装后若没有有效记录，需解除静音并从低音量开始。

清理版移除 5 ms 淡入后，实机首次播放、连续启停及闲置后恢复均未听到爆音。未刻意触发缓冲耗尽。麦克风补偿增益初始为 1 倍，输入滑块显示 42%，实际采集电平待验证。

常驻 B 槽固件仍为历史版本，未验证新版 HAL 在该固件下冷启动。Data 卷保留新版 HAL 时，使用未包含其 CDHash 的旧信任缓存可能导致扬声器消失。

## 启动与动态库验证范围

`3e9ddaf` 临时启动后，CacheDeleteExtension 出现与旧版相同的异常栈，watchdogd 仍有退出报告。切换用户后继承不可访问的 /var/root 时，JavaScript Metal 测试出现过一次 objc_retain 异常。使用桌面用户的主目录和环境后通过，触发原因尚未隔离。动态库对齐使用系统签名库验证，自签测试库因签名策略被拒绝。

## 1. 硬件与系统已知限制

1. **WCN7850 高负载 Wi-Fi 固件复位**：在持续高负载双向并发传输下偶发 firmware assertion / RDDM 复位（驱动可自动恢复重连）。该问题尚未彻底消除；本版本按要求保留 RDDM 恢复及首条 SFR 故障原因输出，不得将裁剪日志视为故障已解决。
2. **电脑 USB 口供电净放电**：连接主机普通 USB 口（500 mA SDP）时，系统可识别 `ExternalConnected=Yes`，但在较高负载下可能处于净放电状态（实机测试 73% 电量下为 `AC attached; not charging`），需使用 PD 充电器充电。
3. **深度休眠、蓝牙配对、麦克风采集**：延续 E226/E227 状态，当前配置 `platform-sleep=0`、`bt=0`，深度休眠、蓝牙配对和麦克风采集未作为本发布版已验收功能。短按电源键仅关闭双 KTZ8866 背光，系统锁屏由 macOS 管理。

### RELEASE04 实机观察

- **Terminal 内容区短横线再次出现。** E220 曾通过只读非缓存导入映射修复。此次复现原因尚未确定。历史粘贴卡死由 Block ABI 补丁单独修复，本轮 Win+C/V 验证正常。
- **触摸板。** 专用开关键是否发送 `0x0392` 尚未验证。双指横滑不产生水平滚动。主机模拟快速双指横滑可触发右键，本轮实机未复现。
- **电量。** 高电量区间已验证，仍需完成中低电量起充并复核末段跳变。详见下方对照记录。

### Terminal 横线对照

E218 曾在送显前捕获 64 字节短线，E220 使只读非缓存导入页保持 NC、外部共享。RELEASE04 的 Adreno740 仍包含这项修复。另一个风险发生在 GPU 导入之前。尚未实例化的 IOSurface 页面若在内核固定页面时经可缓存映射清零，残留缓存行可能在 CPU 非缓存写入后回写，覆盖一段 16×1 BGRA8 像素。

在 RELEASE04 上对新建图面做三组对照，下表为每组三轮合计的对齐全零短线数。

| 缓存模式 | 直接导入 | 仅读锁并查询基址 | 逐页预读 |
|---|---:|---:|---:|
| 默认 | 0 | 0 | 0 |
| WriteCombine | 5,601 | 5,842 | 0 |
| InhibitCache | 14,389 | 12,479 | 0 |

非缓存两组直接导入和仅读锁均每轮出现损坏。逐页预读的全部图面均无坏像素。该对照在独立图面复现了同类异常，未读取 Terminal 窗口内容。主分支在 RELEASE04 后移植 [上游 0043](https://github.com/limingerf/UniXNU-tb710fu/commit/d3e08794c05c207106bf0d8666fc8c031d2db595)，仅在导入新根资源前预读。

A 版（0043 + E220）和 B 版（仅 0043）使用同一个已签名插件、信任缓存、UEFI 和启动配置。两版均通过 27 组图面读回、两种 Terminal 配色与两种窗口宽度、三轮 Metal 六项及 Safari WebGL 2 各 1,800 帧校验。B 版已恢复 Adreno740 上游只读导入策略。

三次 20 秒 Metal 混合测试平均吞吐量从 40.80 升至 49.88 轮/秒。四窗口移动的平均显示回调从 99.37 升至 107.07 次/秒，最长回调间隔从 41.58 增至 60.90 毫秒。两版各启动一次，顺序和温度不同，不能将全部差异归因于 E220。

### RELEASE03 实机观察

- **RELEASE03 充电时电量显示不同步，修复后高电量区间已验证。** 使用原装充电器持续混合负载时，`ioreg -r -c IOPMPowerSource` 的 `CurrentCapacity` 从 20% 升至 78%，原始容量为 6885/8827，`IsCharging=Yes`。此时 `pmset -g batt` 仍显示 20% 和正在充电。继续充电后临时启动 RELEASE02，两处均显示 99%。切换版本时也重启了系统，尚不能判定为 RELEASE03 回归。

  `c67d74a` 将已知的 USB 在线状态同步发布为 `AppleRawExternalConnected`。修复后同一次启动内，电池供电时电量从 96% 降至 94%，接入原装充电器后依次显示 95%、96%、97%、100%。11 分 01 秒内的 129 组 `ioreg` 与 `pmset` 配对读数一致，119 次 IOPS 采样记录到相同变化，菜单栏人工核对点一致。电脑 USB 净放电时两个连接标志均为真，`IsCharging=No`。

  **待观察**　充电末段 `CurrentCapacity` 从 97% 直接跳到 100%，`pmset` 显示 `finishing charge`。上报 100% 时电池仍有正向电流。中低电量起充及末段跳变需要长测。
- **意外重启原因未明。** 此前一次重启前的日志不完整。RELEASE03 在原装充电器供电下持续混合负载 30 分 25 秒未复现。独立 `--panic-hold` 镜像仅用于区分 XNU panic 重启请求与其他复位，不能保留跨重启日志。
- **WebKit 日志。** 长测中 WebKit GPU 输出 8 条内容为私有字段的 ANGLE 错误。测试页面全程可见，未观察到上下文丢失或像素错误，错误来源仍待确认。
- **转码覆盖范围。** 早期 `30ea633` 的 24 个任务中有 3 个静默缺帧、2 个失败。RELEASE03 两轮合计 844 个任务均通过，未见 `-12731` 或 `-16151`。验收限于 [固定 H.264 片源与预设](BUILD.md)，其他编码格式、分辨率及长片仍需专项验证。

## 2. RELEASE01 原始镜像的保留诊断项与验收范围

以下项目经 `RELEASE01` 最终打包产物反向核验确认仍然存在，原因明确如下：

1. **`Tb710fuWifiNet.cpp` 周期统计输出（`TB710FU Wifi[6]: wifi-net:`）**：实机 `dmesg` 检查发现 `Tb710fuWifiNet.cpp` 在网络活跃期间仍会输出若干行 TX/RX/DMA 统计摘要。属于非阻塞观测输出。
2. **闭源/预编译附件中的内置诊断开关**：
   - `power-wifi.addon` 内的 `NativeAdrenoMetal`（`NativeAdrenoMetalV2`）与 `unixnu-wpa_supplicant` 为预编译附件，未在本次任务中从零重编，其二进制内仍包含环境变量开关（如 `MESA_LOG*`、`NATIVE_METAL_DIAG_LOG`）及 `wpa_debug_*` 函数（默认不开启日志输出）。
3. **设备现有 192 GiB Data 卷上的历史调试服务**：
   - 现有 Data 卷保留了 `/Library/LaunchDaemons/local.lapis.wlan-ssh.plist`（无线 SSH，用于实机验收）以及旧 `apfs_boot_util`（实机 `dmesg` 观察到其尝试向 `192.168.77.1:52222` 发送 UDP 报文，内核已无对应接收/发送代码）。按授权要求未擅自改写设备 Data 卷，正式分发不含任何个人 SSH 密钥、Wi-Fi 密码或 Data 卷备份。
4. **待用户人工实机确认的项目**：
   - 本次已通过无线 SSH 自动验证：34 秒直达桌面、8 核、8.902 GiB 内存、192 GiB Data 续接、`WindowServer`/`Dock`/`Finder`/`coreaudiod` 在线、`TB710FU Speakers` 48 kHz + `afplay Glass.aiff` 返回 0、电池 73%/4000 mV、Wi-Fi 自动联网与 `HTTP/2 200`、6 项已删调试 sysctl 均返回 `unknown oid`。
   - 需要人工在平板本体上确认的项目：开机画面无色带/无调试文字、动态壁纸无绿块、120 Hz 流畅度、Terminal 输入/退格无短横线、菜单粘贴与 Win+V 不卡死、触摸拖动与触控板双指滚动、音量/亮度键、短按电源键熄屏及双背光全灭、短按电源键与双击触摸唤醒、单击不误唤醒、扬声器实际出声。
