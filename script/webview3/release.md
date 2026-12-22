# WebView3 Windows x64 Release

这个版本从 Electron 47 开发分支及其锁定的 Chromium 161.0.8214.0 源码编译。它使用上游 Release 优化配置，版本号为 `47.0.0-webview3.4`。产物仅供本地验证，尚未签名，也没有发布为上游稳定版。

## 本地构建 47.0.0-webview3.4

产物目录为 `dist/webview3/Release-x64-v4`。桌面 ZIP 为 100,985,386 字节，展开后 239,626,810 字节，其中 WebView3.exe 为 205,135,872 字节。运行时 ZIP 为 100,979,943 字节。下文保留 .3 的历史基准。

### 内核裁剪和链接

在 .3 的十五份补丁之后应用 `webview3_remove_rtc_and_video_encoding.patch`，并使用更新后的 `build/args/webview3-release.gn`。在 Node 源码树依次应用下文的两个补丁。

- 去掉生产环境的 PeerConnection 工厂、独立 RTC 传输、网络服务 P2P 套接字和 RTC 编解码能力探测。Web IDL 仍保留，创建连接会抛出 NotSupportedError。应用应处理构造失败。共享的 WebRTC 媒体类型、桌面采集、部分音频处理及 ICE 工具库仍然存在。
- 关闭视频编码。VideoEncoder 构造失败，合法配置的 isConfigSupported 返回不支持。MediaRecorder 拒绝视频轨道。去掉 Windows 硬件编码工厂与软件编码入口，保留 VideoDecoder、libvpx、dav1d 及 AVIF 图片解码依赖。
- Blink 的能力查询代码仍引用内部工厂，GN 保留 rtc_internal_video_codecs。PDB 归属于 internal_encoder_factory 和 internal_decoder_factory 的节贡献分别为 3,907 和 2,083 字节，不包括其他依赖。
- 整版链接、打包检查和测试副本验证已通过。RTCPeerConnection 与 VideoEncoder 构造均抛出 NotSupportedError，MediaRecorder 对 VP8 WebM 返回不支持。VideoDecoder 接口存在，尚未验证实际解码和播放。

### Node 内置脚本压缩实验（裁剪前）

在 Node 专用树应用 `patches/node/build_pack_cold_webview3_builtins.patch`。Windows WebView3 的 js2c 用 Brotli 质量 6 压缩七个指定模块，包括 Amaro、Undici、Acorn、Minimatch、HTTP/2 core、QUIC 和 ReadableStream。Electron 自己的 --only-js 产物不变。每个模块在首次读取时解压，按进程保留到退出。遍历全部内置源码会触发所有模块解压，七个缓冲区合计 4,913,092 字节。

在同一份输入下，464 份静态资源从 11,163,170 字节减到 7,490,500 字节。分别拼接所有资源再做 Deflate 的差值只有 234,471 字节，不能用这个差值代替安装包实测。单独用 Node zlib 解压 Amaro 的 11 次中位数约 7.45 ms。这组数据只描述中间实验。

复现时先保存修改前的 `gen/third_party/electron_node/node_javascript.cc`，再构建更新后的 node_javascript.obj 和 gen/third_party/electron_node/node_snapshot.cc。从仓库根目录执行以下命令，最后一个参数让测试通过新生成的 node_mksnapshot 两次读取并对比 V8 实际字符串。

```powershell
$build = 'dist/cr161/src/out/WebView3Release'
node script/webview3/check-node-builtins.mjs dist/wv5probe/baseline.cc "$build/gen/third_party/electron_node/node_javascript.cc" $build
```

### Node 开发工具裁剪（当前源码）

在压缩补丁之后应用 `patches/node/build_omit_webview3_development_tools.patch`，同时使用仓库中的 WebView3 Release 参数。js2c 输入移除 Amaro、测试与基准框架、命令行调试器、Inspector 内部脚本和 V8 离线性能分析脚本。保留 Undici、Acorn、正常的 util.inspect、公共 Inspector 错误入口和 TypeScript 支持检查。应用需要在构建时把 TypeScript 转换成 JavaScript，不能依赖运行时的类型擦除或 node:test。使用完整的开发版 Node 运行项目测试。

共移除 63 个模块。保留 400 个模块和一份配置，内嵌数据从 7,490,500 字节降至 5,874,437 字节。仍有六个模块按需解压，全部解压缓冲区上限合计 1,897,768 字节。对照最初未压缩版本累计少 5,288,733 字节。数值只计算脚本与配置数组。

以下命令分别使用压缩后和原始的 js2c 输出作为基线。检查仅允许删除指定模块、改变 Amaro 配置，其余脚本解压后必须逐字节一致。新生成的 node_mksnapshot 在独立进程中执行快照生成和加载器测试。后者手动初始化 ESM 后加载 .cjs 和 .mjs，验证开发入口不可用，再退出以免序列化额外的模块上下文。

```powershell
$build = 'dist/cr161/src/out/WebView3Release'
$js = "$build/gen/third_party/electron_node/node_javascript.cc"
node script/webview3/check-node-builtins.mjs dist/wv6probe/node_javascript.cc $js $build --trim-tools
node script/webview3/check-node-builtins.mjs dist/wv5probe/baseline.cc $js $build --trim-tools
```

### .4 内存对照

`dist/webview3/Release-x64-v4/analysis/index.html` 汇总本地数据。官方对照为 47.0.0-nightly.20261211。同一份 massCode 4.7.1，每版六轮，隐藏窗口，静置五秒后统计。重启回读后各进程独占常驻量之和均值为 .4 250.47 MiB、.3 251.37 MiB、官方 254.77 MiB。编辑保存后分别为 255.81、253.40 和 258.18 MiB。两版 WebView3 的样本范围重叠。

在 Windows x64 上准备带 psutil 的 Python、三个运行时以及已有的 massCode 测试镜像目录。下例使用本机的镜像，bench.mjs 第一行打印本轮采样目录。WV3_MEMORY 只影响临时测试副本。

```powershell
$env:WV3_MEMORY = '1'
$dir = node script/webview3/masscode/compare.mjs dist/webview3/masscode-EimG04 Release-x64-v4 Release-x64-v3
node script/webview3/masscode/bench.mjs $dir 6
# python script/webview3/masscode/memory-report.py <本轮采样目录>/report.json <新输出目录>
```

独立实验另设 WV3_EXPERIMENT 为 software、control 或 gc，各运行三轮，仅测试第一个镜像。后两项在测试环境中暴露 GC，分别等待两秒或回收后等待两秒。正式对照前应清除 WV3_EXPERIMENT。host-bench.mjs 的三工作区测试采用私有提交量中位数，不能和独占常驻均值混用。

## 本地构建 47.0.0-webview3.3

本节记录已编译的 Windows x64 配置。已有 Chromium 树需要按 .patches 的顺序补上末尾十五份补丁。前四份处理内部诊断页、远程调试、系统解析和设备音频。其余十一份按清单顺序应用，后面的补丁基于前面的修改。当前工作区的 dist/cr161/src 已包含这些改动。

本机产物放在 `dist/webview3/Release-x64-v3`。桌面包 `WebView3-47.0.0-webview3.3-win-x64.zip` 为 107,156,342 字节，展开后 256,145,466 字节。运行时包 `electron-v47.0.0-webview3.3-win32-x64.zip` 为 107,150,903 字节。本次没有生成离线安装器或共享启动器。

- 关闭 `enable_supervised_users`，移除 Electron 的家长控制实现和 Chrome 监督命令接口。链接输入仅剩该目录下的共享功能定义 features.obj。打包时检查生成的开关和设备家长控制对象。
- 移除自定义拼写接口 webFrame.setSpellCheckProvider。Windows 设备音频和自动降低其他应用音量的代码不再参与构建。上游分发清单仍带 vk_swiftshader.dll、对应的 ICD 文件和 vulkan-1.dll。
- 从 content/browser 去掉内部页面控制器、相关 Mojo 注册、共享 WebUI 资源入口和 DevTools HTTP、管道、前端宿主。保留 IndexedDB、Service Worker、WebRTC 和常规网络功能。底层调试协议及部分共用的 DevTools 视图代码仍在。
- Electron 去掉指标服务、后台跟踪、启动采样、调试文件索引与拖动区域调试。webContents.debugger、contentTracing、内置拼写检查和本地 Prompt API 不再提供。原生冻结入口保留。
- 图形走 ANGLE D3D11 和 Skia Ganesh。关闭 Dawn、SwiftShader、ANGLE Vulkan 和桌面 OpenGL 后端、OpenXR、WebNN 的 TFLite 和 LiteRT 后端。无可用 D3D11 时的表现尚未验证。Windows WebNN 的 ORT 实现仍在源码中。
- 去掉视频画中画、Widevine、库式 CDM、媒体远程播放、Dolby Vision 和原生 HLS 解复用。保留视频、摄像头和屏幕图像捕获路径。仅重打包 en-US、zh-CN 和 zh-TW 三种界面语言，网页内容不受此语言列表限制。

- Chromium 主机地址查询交给 Windows。移除内置 DNS 客户端、DoH 探测、mDNS 和 app.configureHostResolver。Node 的独立 DNS 接口不在这次改动范围内。
- 当前只有一套配置。移除 Windows 音频设备后端和音频服务启动入口，应用无法播放声音、录音或采集系统声音。第三批继续移除了 Web Audio 网页接口与专用处理代码。详见[内核裁剪调查](core-audit.zh.md)。

### 第二批内核改动

本批直接修改 Chromium 专用树，部分裁剪没有 GN 反向开关。需要完整 Electron 功能的构建应使用独立源码树。以下改动已进入 Release 构建，未对所有被裁功能单独测试。

- 拆分 Cookie 来源判断与站点模型功能开关。站点数据模型不再直接依赖浏览器的清理数据计数器。自动填充、密码、历史、书签和同步仍可能由其他目标引入。
- 去掉 MIDI、手柄和语音识别启动及关闭流程，保留硬件密钥所需的 HID 绑定。停止创建分区后台下载、同步、推送、内容索引、Cookie 订阅和支付应用上下文。保留 Cookie 本体、Service Worker 基础路径和 Cache Storage 配额类型。旧注册不会自动恢复，未做存量数据迁移。
- 移除 HTTP 事务弱网包装与 NetworkContext 推测预取匹配。session.enableNetworkEmulation、session.disableNetworkEmulation 和宿主网络质量观察器已去掉。CORS 与真实网络状态通知保留，底层 socket 模拟和部分质量估算代码仍存在。
- Blink 去掉部分检查器、内存报告、页面内容提取、传感器与 PWA 注册，移除 WebGPU 画布工厂。右键菜单、指针锁、表单验证、拼写、文本建议与音频图追踪改为首次使用时创建。第三批进一步排除整个 Web Audio 模块。
- 切断 WebNN 渲染进程、GPU、编译服务和权重创建入口，当时保留的 ML.createContext 拒绝调用，第三批已同步排除前端 ML 绑定。去掉端侧模型与 DevTools 媒体编码服务注册。关闭原生 Skottie、WebDriver BiDi mapper 与监督用户开关。
- 部分 Blink 接口和 Mojo 类型仍可见。被裁掉的服务可能断开连接，不能据此假设所有 JS 特性检测都返回 false。普通网页登录、存储、摄像头和屏幕图像仍需在合并构建后验证。

### 第三批 Blink 显式选入

Windows 专用配置现在从 third_party/blink/renderer/webview3_modules.gni 同时决定 modules/BUILD.gn 的直接依赖及 bindings/idl_in_modules.gni 传入 AST 收集的接口。118 个 Windows 功能目标选入 77 个，未选入 41 个。汇总库、绑定和生成辅助目标不计入这个口径。[模块明细](blink-selection.csv)列出每个目标的选择和旧版手写源对应的对象数。

- 排除 Web Audio、XR、WebTransport、Direct Sockets、AI、ML、蓝牙、串口、NFC、MIDI、手柄、智能卡、传感器、形状检测等。保留常规 WebGL、视频帧回调、WebSocket、WebUSB、HID、文件和存储接口。WebTransport 的旧序列化标签保留编号，遇到旧数据拒绝恢复。
- 从 WebCodecs 拆出原有声道上限，移除 Web Audio 的音频流适配、混响、卷积、滤波、FFT、HRTF 和 Composite.flac。保留共享媒体缓冲、必要的重采样与 WebCodecs 音频编解码。未完全移除 WebRTC、WebGPU、QUIC、V8 调试器或所有音频库。
- 从 Frame 与 Worker 撤去已删除网页接口的服务绑定，移除 GPU 与 Utility 的形状检测服务注册和直接依赖。普通系统输入法与 Windows 手写输入路径保留。宿主接口与网页接口分别维护。
- 以已有 .2 Windows IDL 输入按目录筛选，生产文件从 1,308 份减到 945 份。用 Blink 的 Web IDL 数据库和 PathManager 推导文件差集，移除 614 对生成文件声明，其中 611 对位于 Modules，3 对位于 Core。旧版主程序链接输入中能对应到其中 610 个生成对象，另外 41 个模块对应 369 个手写源对象。这些均为旧图统计，不能推算最终体积。
- 改动模块清单时要一并维护 union_name_map.conf、generated_in_modules.gni 和 generated_in_core.gni，处理保留代码中的直接引用。清单控制直接目标及 IDL，不会自动消除所有传递依赖。独立的上游测试目标仍含已移除功能的测试，专用树仅面向 Windows WebView3 运行时。

## .3 本机验收

massCode 使用与 .2 实测相同的应用归档和 SQLite 原生插件。每个引擎六轮，轮换三者的全部六种顺序，每轮使用新用户目录写入并重启读回。下表为中位数。首次可操作包含创建条目、搜索并打开编辑器，重启可操作包含读回与搜索。私有内存按进程汇总。

| 指标 | .3 | .2 | 官方 47.0.0-nightly.20261211 |
| --- | ---: | ---: | ---: |
| 首次渲染就绪，ms | 823 | 799 | 885.5 |
| 首次可操作，ms | 3007 | 3125 | 3157 |
| 重启可操作，ms | 3011 | 3088 | 3057.5 |
| 首次私有内存，KiB | 536762 | 573808 | 568524 |

单机结果受后台负载和应用搜索延迟影响。原始报告在 `dist/webview3/masscode-vU34dc/test-XSbaHA/report.json`，native 对应 .3，testing 对应 .2，stock 对应官方版。宿主测试开启 WV3_REQUIRE_NO_DEBUG 和 WV3_REQUIRE_NATIVE，验证隔离、冻结计时器、恢复和画面读回。结果见 `dist/webview3/host-7frhjV/benchmark.json`。

## 历史交付文件（.2）

- 解压 `WebView3-47.0.0-webview3.2-win-x64.zip`，打开 `WebView3.exe` 查看工作区。这个包自带完整运行所需文件。使用自己的程序时，可将 `resources/app.asar` 替换为应用归档，并按应用需要提供解包的原生模块。
- `electron-v47.0.0-webview3.2-win32-x64.zip` 是共享引擎，内含 `electron.exe` 和公共文件。它没有默认开发应用，需要搭配应用入口。
- `WebView3-47.0.0-webview3.2-offline-win-x64.zip` 包含启动器、工作区 app.asar 和 runtime.zip。解压后启动 WebView3.exe，会在当前用户的本地应用数据目录安装一次引擎，并尝试启用 Windows LZX 压缩。之后可以直接复用缓存。使用同一台机器上同一用户的 NTFS 卷。
- `WebView3-47.0.0-webview3.2-launcher-win-x64.zip` 只含启动器和工作区 app.asar。仅适用于已经缓存相同 SHA-256 运行时的用户，或自行将匹配的运行时命名为 runtime.zip 放在启动器旁边的用户。未发布的本地版本不会向 GitHub 请求文件。
- `manifest.json` 记录了两个归档的体积、摘要和裁剪检查。每个归档里的文件均与打包输入逐一比对 SHA-256。测试、构建日志、符号文件和完整源码目录位于交付包之外。

## 功能边界

保留渲染、多进程沙箱、IPC、独立 session、WebRequest 和原生 `webContents.setPageFrozen()`。正式工作区不带 CDP 冻结回退、冒烟测试入口或开发者菜单。

关闭 DCHECK、V8 调试特性、Node Inspector、DevTools 界面和远程调试启动入口。运行时不提供扩展加载、内置 PDF 查看、打印预览、网页打印、打印机枚举及 PDF 导出。使用这些 API 的应用需要自行调整。没有引入可选 PDF 阅读器。

没有打包 Chrome 的个人资料登录与同步服务或登录诊断页。网页仍可使用自身的登录、Cookie 和存储。Chromium 的网络、权限及语言库仍间接引用部分身份管理代码，WebRequest 仍使用 Chromium 扩展目录下的请求数据类型。打印消息定义和 PDF 通用工具也仍存在于共享依赖中。未移除所有协议类型或与调试有关的底层 Chromium 代码。

## 构建

在单独的 Chromium 源码树中按 Electron 的 DEPS 同步依赖、应用补丁并安装构建依赖。使用 PowerShell 7、VS x64 C++ 工具、Windows SDK 和 depot_tools。以下命令从 Chromium 的 `src` 目录运行。

Chromium 的 Windows 全量构建图会加载依赖 PDF 和书签的 Chrome 桌面测试。只在这个专用源码树的 `.gn` 文件末尾加入下列设置，使 Node 生成配置时调用的 `gn args` 与编译器使用同一根目标。

```gn
root = "//electron:electron"
root_patterns = [
  "//electron:electron",
  "//electron:electron_dist_zip",
]
```

```powershell
$env:DEPOT_TOOLS_WIN_TOOLCHAIN = '0'
$env:PYTHONUTF8 = '1'
python3 electron/script/pgo/download-profiles.py --targets win-x64,v8-builtins
New-Item -ItemType Directory -Force out/WebView3Release | Out-Null
'import("//electron/build/args/webview3-release.gn")' | Set-Content out/WebView3Release/args.gn -Encoding ascii
./buildtools/win/gn.exe gen out/WebView3Release
./third_party/siso/cipd/siso.exe ninja -C out/WebView3Release -offline -local_jobs=24 electron electron:electron_dist_zip
./electron/script/webview3/release.ps1 -Build ./out/WebView3Release -Out ./out/WebView3Packages
```

本机为 24 物理核、32 线程和 32 GB 内存。为控制链接峰值，专用源码树中将 `build/config/compiler/BUILD.gn` 的 Windows `/opt:lldltojobs=all` 改为 `/opt:lldltojobs=12`。根据本机资源调整并发。独立目标下 GN 可能提示 Linux 安装器选项未使用。

打包器使用 Chromium 自带的 7-Zip 生成标准 Deflate ZIP。只选运行时文件和明确列出的工作区资源，不发布构建目录中的 PDB、默认开发应用或测试入口。每次使用新的输出目录。

### 生成共享启动器和离线版

继续在同一个 Chromium 的 src 目录中执行。发布到自己的 GitHub Releases 后，可按[分发与缓存](README.md#分发与缓存)使用锁定发布地址和摘要的 `-Runtime` 配置替代 `-ReleaseManifest`。应用使用的原生模块需要额外解包，目前这个小启动器只接收单个 app.asar。

```powershell
$out = (Resolve-Path ./out/WebView3Packages).Path
$release = Get-Content "$out/manifest.json" -Raw | ConvertFrom-Json
$zip = "$out/$($release.runtime.file)"
$name = "$out/WebView3-$($release.version)"
./electron/script/webview3/build.ps1 -ReleaseManifest "$out/manifest.json" -App "$out/app" -Out "$out/launcher" -CompactRuntime
Copy-Item -LiteralPath "$out/launcher/bundle.zip" -Destination "$name-launcher-win-x64.zip"
Copy-Item -LiteralPath $zip -Destination "$out/launcher/runtime.zip"
Compress-Archive -LiteralPath "$out/launcher/WebView3.exe","$out/launcher/app.asar","$out/launcher/runtime.zip" -CompressionLevel NoCompression -DestinationPath "$name-offline-win-x64.zip"
./electron/script/webview3/compact-test.ps1 -ReleaseManifest "$out/manifest.json" -Zip $zip
```

## 历史本机验收（.2）

2026-12-12 的直接运行包为 149,343,680 字节，展开后 371,340,879 字节。离线安装包为 149,551,375 字节。已有匹配引擎时只需 104,800 字节的工作区启动包。该数字随应用内容变化，不计入引擎体积。

隔离缓存中首次安装耗时 6.93 秒，71 个运行时文件逐一通过 SHA-256 检查。LZX 将这台机器上运行时文件的存储量从 371,326,197 字节降至 151,971,032 字节，不含目录、应用数据和保留的下载包。更换为无效 ZIP 后，测试工作区仍可离线运行。另一个应用没有携带 ZIP，准备后核验了两个应用和缓存中的引擎 EXE 共享同一个 NTFS 文件。未测量普通用户账户的压缩权限。

原生冻结与后台行为的 15 项定向测试、WebRequest 的 63 项测试均通过。五轮对比中，三个独立测试工作区与共享宿主分别使用 12 和 6 个进程，私有内存之和的中位数为 446,632 和 200,224 KiB。该测试只适用于同一宿主管理的受信页面。共享磁盘文件不会自动合并应用进程。普通桌面应用另见 [massCode 的六轮测试](masscode/README.md)。
