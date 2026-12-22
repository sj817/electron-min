# WebView3 内核裁剪调查

范围为 Windows x64、Electron 47、Chromium 161.0.8214.0。目标应用使用本地界面、网络 API、普通网页登录、存储和宿主 IPC。下文按这个用途判断去留。涉及网页可选能力的项目单列，避免把未使用当成所有应用都不需要。只有第一节的改动已经写入本轮源码。

第二轮调查见[依赖链与 Shotium 对照](audit-dependencies.zh.md)、[Blink](audit-blink.zh.md)、[Content](audit-content.zh.md)和[网络](audit-network.zh.md)。

## 本轮已改

- **系统解析**。在 net/BUILD.gn 和 net/dns/BUILD.gn 同时关闭内置解析器，排除 DNS 客户端、HTTP/TCP/UDP 查询、事务实现和 Windows 地址排序器。关闭 Chromium mDNS。在 services/network/network_service.cc 和 network_context.cc 去掉 DoH 定时探测和内置解析配置，拒绝自定义解析器覆盖。Electron 去掉 app.configureHostResolver 及显式 dns、mdns 来源。
- **调用路径**。一般主机地址查询先处理 IP、localhost 和缓存，未命中走 net/dns/host_resolver_manager.cc 的 SYSTEM 任务，经 host_resolver_system_task.cc 和 address_info.cc 到 Windows getaddrinfo。保留缓存失效和网络变化通知。系统如何配置 DNS 由系统决定。不能依赖原有的内置解析器专用记录查询。Node 的 dns.resolve 系列仍有独立的 c-ares 路径。
- **设备音频**。从 content/browser 和 content/utility 切断音频服务实现及启动注册，排除 media/audio/win 下的 WASAPI 输入输出、WaveOut、设备监听和 Windows AudioManager。禁用全局回声消除。chromium_src/no_device_audio.cc 为仍在使用 AudioSystem 的媒体管理器异步返回空设备，避免初始化音频硬件。浏览器音频输出、麦克风和系统声音采集均不可用。摄像头与屏幕图像路径保留，尚未实测。Web Audio、解码器、音轨处理与 WebRTC 仍有代码。
- **其他开关**。关闭 Reporting、SQL 磁盘缓存后端和设备端翻译开关。旧缓存实现、Windows 上独立选入的模型服务仍需分别分析。

Shotium 的 shot/BUILD.gn 和 shot_network.cc 直接创建 Blink Page 和 URLRequestContext。WebView3 还有 Content、Network Service 和独立会话，所以本轮在 Shotium 的双 GN 开关之外还改了 NetworkContext、服务启动与 Electron API。继续保留 TLS 证书校验、HSTS、同源规则、公共后缀表和 Cookie 域判断。域名解析只提供地址，这些逻辑还决定 HTTPS 升级、站点隔离和登录态边界。

## 下一批优先切启动和开窗路径

下列路径相对 Chromium src，shell/ 相对 Electron。数字来自旧版构建图。优先级依据对象创建时机和宿主是否提供能力，未测耗时。

|顺序|源码证据|建议切法与影响|
|---|---|---|
|1 手柄与 MIDI|content/browser/browser_main_loop.cc 约 1569–1612 创建 MIDI 服务并启动 GamepadService。third_party/blink/renderer/modules/modules_initializer.cc 约 326 为窗口安装 NavigatorGamepad。Blink 两库分别有 10、11 个编译单元|一起移除启动、关闭、窗口初始化及 browser_interface_binders.cc 的对应注册。保留 FidoHidDiscovery 使用的 HID 管理器，避免切断硬件密钥登录。|
|2 语音识别|同一主循环创建 SpeechRecognitionManagerImpl。shell/browser/electron_speech_recognition_manager_delegate.cc 的 BindSpeechRecognitionContext 为空。content/browser/speech/speech_recognition_manager_impl.cc 约 967–1016 仍选择本地模型、SODA 或网络识别|先去掉管理器创建与销毁、识别接口和工厂。content/browser/BUILD.gn 约 3472 的条件仍会选入识别源码。再查 on_device_speech_recognition_engine_impl.cc 到 Optimization Guide 的依赖。语音合成另有入口。|
|3 预渲染|content/public/browser/web_contents_delegate.cc 默认返回 kPreloadingUnsupportedByWebContents，未发现 Electron 覆盖。content/browser/web_contents/web_contents_impl.cc 约 1492 仍创建 PrerenderHostRegistry|先裁推测导航注册和触发点，再处理 2117、4549 等直接访问与销毁路径。browser_context_impl.cc 的 PrefetchService 独立延迟创建。保留普通导航和页面显式资源预加载。|
|4 网络质量估算|shell/browser/browser_process_impl.cc 的 CreateNetworkQualityObserver 创建跟踪器。content/browser/network/network_quality_observer_impl.cc 向渲染进程转发质量变化|可去掉观察器、通知与 net/nqe 估算依赖。网页将缺少动态 RTT、带宽和有效网络类型。保留断网、切网、代理和 DNS 缓存失效通知。|
|5 WebRTC 诊断|主循环创建 WebRTCInternals。modules_initializer.cc 还注册 InspectorWebAudioAgent。content/utility/services.cc 保留 DevTools 编码服务|优先去掉诊断采集、编码服务与模拟设备接口。content/browser/devtools/protocol/browser_handler.cc 仍使用模拟摄像头，屏幕捕获和媒体流也共享实现，不能直接删整个目录。|

## 下一批按依赖裁包体

|目标|入口与判断|
|---|---|
|端侧模型、WebNN、AI|content/browser/browser_interface_binders.cc 约 326–455、1349 同时覆盖 Frame 和 Worker。components/viz/service/gl/gpu_service_impl.cc 约 692–747 另有 GPU 入口。content/utility/services.cc 注册 RunWebNNCompilerService 与 RunOnDeviceModel。services/webnn/BUILD.gn 在 Windows 单独选入 ORT。旧 webnn_service 的 23 个编译单元中 ORT 占 17 个、TFLite 占 5 个，另有编译器。优先同时去除这三处入口与 Blink ai、ml，再查 components/optimization_guide/core/BUILD.gn 对 Private AI 的引用。|
|XR、WebGPU、演示与画中画|关闭 OpenXR 和 Dawn 后仍应检查 Blink xr、webgpu 的 IDL 与生成绑定。检查 modules_initializer.cc 的 Presentation 注册。保留 WebGL、Canvas 和 D3D11 合成。依赖 GPU 计算的应用会失去 WebGPU。|
|支付、后台任务与推送|browser_interface_binders.cc 约 1118 的 PaymentRequest 是空绑定，但 PaymentManager 仍有 Frame 和 Worker 注册。可一并排查 payments、background_fetch、background_sync、push_messaging。保留普通支付网页跳转、fetch、Service Worker、Cache Storage 和 IndexedDB。依赖后台同步或推送的应用会受影响。|
|传感器与外设|services/device/device_service.cc 分别绑定设备服务。优先考虑 sensor、device_orientation、nfc、smart_card、bluetooth。串口、USB、HID 是桌面硬件软件常用接口，按产品边界单列。|
|音频余量|Blink webaudio 86 个编译单元，peerconnection 82、mediastream 65。下一步可裁 AudioContext、AudioWorklet、离线处理、输出设备选择与音频调试代理。媒体容器解析、视频时钟、摄像头和屏幕共享需保留共用类型。|
|网络协议|net 旧图有 QUIC 49、设备绑定会话 30、代理解析 30、NQE 16 个编译单元。QUIC 与 WebTransport 一起评估，裁后影响 HTTP/3 和实时传输。代理、设备绑定登录和站点规则可能被企业网络与登录依赖，暂留。|

**完整移除一个 Blink API 的顺序**。从 third_party/blink/renderer/bindings/idl_in_modules.gni 去掉接口及 partial 定义，跟进 modules/BUILD.gn、modules_initializer.cc 和生成绑定引用，再切 content/browser/browser_interface_binders.cc 的 Frame、Worker、Service Worker 注册、进程初始化与关闭、utility 或 GPU 服务和最终 GN 依赖。只关运行时特性仍可能留下绑定和服务工厂。

## 旧图计数口径

[完整 Blink 库清单](blink-modules.csv)来自 .2 的 out/WebView3Release/obj/electron/electron_app.ninja。取 build ./electron.exe 行中隐式依赖分隔符前的唯一 obj 和 lib，共 14,735 项。其中 third_party/blink/renderer/modules 下有 120 个子库和一个汇总库。CSV 按对应 Ninja 文件中生成 .obj 的 cxx 规则计数，blink_modules.lib 对应 modules.ninja。生成绑定可能在其他目标中。

- content/browser/browser.ninja 有 1,065 个 C++ 编译单元，其中 preloading 80、devtools 79、media 71、webid 34、background_fetch 29。
- net/net.ninja 有 604 个，media/audio/audio.ninja 有 56 个，services/audio/audio.ninja 有 41 个。
- 旧链接输入中 XNNPACK 1,294 项、Dawn 791 项、WebRTC 553 项、Perfetto 374 项、LiteRT 228 项。库有共享使用者，移除一个调用方不能据此推算整库消失。

这些数字只描述 .2 的链接候选和编译工作量。ThinLTO 与链接器可能丢弃未引用代码。.3 尚未生成构建图、编译或测量，不能从表中推算体积或启动收益。
