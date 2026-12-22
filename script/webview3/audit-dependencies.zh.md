# 从链接输入追到 WebView3 的最小依赖

这轮只调查，基线为 Windows x64 的 .2。前一轮写入 .3 的改动见[第一轮记录](core-audit.zh.md)。其他三份调查按[渲染器](audit-blink.zh.md)、[浏览器进程与分区](audit-content.zh.md)、[网络](audit-network.zh.md)分开。

## 第一刀建议拆浏览数据计数器

保留摄像头授权和 Cookie 判断也可以动这一刀。最小改动落在一个工具函数和两条 GN 依赖上。

1. Electron 的 shell/browser/web_contents_permission_helper.cc 187 调用 MediaStreamDevicesController::RequestPermissions。BUILD.gn 694 选入 //components/webrtc。其 BUILD.gn 55 依赖 //components/permissions，后者 141 选入 //components/content_settings/browser。
2. components/content_settings/browser/BUILD.gn 14–15 同时依赖 browsing_data/content 和 browsing_data/core。page_specific_content_settings.cc 713–716 有允许与阻止两套 BrowsingDataModel，915 读取 core/features.h。这里追的是构建依赖，没有证据表明每次摄像头请求都会执行后面的计数逻辑。
3. components/browsing_data/content/browsing_data_model.cc 577 需要判断 Cookie 来源。IsHttpsCookieSourceScheme 位于 core/browsing_data_utils.cc 430。同一个文件 19–21 包含自动填充、历史、密码计数器头文件，还负责拼出密码清理提示文案。
4. core/BUILD.gn 把功能开关、Cookie 工具、历史通知、策略和整组计数器放在同一静态库，依赖自动填充、书签、历史、密码管理、同步和 WebData。旧图中仅 autofill/core/browser/browser.lib 就有 404 个成员。

**切法**。原样移动 IsHttpsCookieSourceScheme 到单独的轻量目标，保留 kUnset 分支。将 features.cc 与必要的 pref_names 单独编译。让 browsing_data/content 只依赖 Cookie 工具，让 content_settings/browser 只取模型和开关。原 core 目标可向其他调用者转发这些定义。保留 Content 的清除站点数据、配额管理、宿主权限回调和安全上下文判定。

旧图中 components/autofill 437、sync 183、password_manager 137、history 50、bookmarks 23 个对象。其他引用包括 Optimization Guide 对 autofill/core/common 的依赖和语音路径对 password_manager/core/common 的依赖。应优先移除 browser 层，再缩小 common，不能把上述数字全算作这次拆分的收益。

## 下一批按调用频率排序

|什么时候付出成本|建议成组移除|保留边界|
|---|---|---|
|HTTP 事务与创建加载工厂|弱网模拟包装、预取匹配层与调试协议写入端|直接交给原 CORS 工厂，保留跨域判断和显式预加载|
|每个存储分区|后台下载、后台同步、推送、内容索引及恢复任务|保留 Service Worker 拦截、IndexedDB、普通下载与旧数据清理|
|每个窗口、文档、根帧|拼写与建议对象、传感器、音频追踪、检查器探针、文本片段常驻对象|输入法、编辑、普通锚点和 preload 隔离世界|
|启动与进程注册|手柄、MIDI、语音识别、WebRTC 诊断、AI 模型工厂和 WebNN 编译服务|剪贴板、文件、正常视频渲染、用户授权|
|特定网页|FedCM、WebOTP、数字身份、支付、XR、WebGPU、WebMCP、WebTransport、签名交换、演示、设备 API|依赖这些 API 的应用会失去能力。保留普通 OAuth 跳转、WebAuthn、WebSocket 与 WebGL|

## 比开关更深的五组依赖

**实时通信与采集分家**。third_party/webrtc 有 1,193 个对象，其中 modules/audio_processing 146、audio_coding 72、rtp_rtcp 100、video_coding 73、desktop_capture 61。services/network/public/cpp/features.gni 15 提供 is_p2p_enabled，涉及 services/network/BUILD.gn 274、431 与 content/browser/BUILD.gn 2572。同步撤 PeerConnection、DataChannel、ICE 和序列化绑定，再缩小 Electron 对 webrtc_component 的直接依赖。shell/browser/api/electron_api_desktop_capturer.cc 382 和 521 仍用 Windows DXGI 枚举。让屏幕截图只引用捕获部分。libaom 236、libvpx 226、Opus 152、OpenH264 65、dav1d 53 个对象需按编解码方向拆，AV1 视频、AVIF 图片和 RTC 编码有不同消费者。

**跟踪系统**。第三方 Perfetto 源码 269 个对象，其中 trace_processor 136，另有 gen/third_party/perfetto 531 个生成对象。services/tracing/perfetto/consumer_host.cc 184、421、431 负责旧 JSON 格式的转换和存储。先去掉旧 JSON 导出及对应协议，再缩 services/tracing/BUILD.gn 38–40 和 third_party/perfetto/BUILD.gn 336–341 的 export_json、storage_minimal。保留基础追踪宏和必要的原始事件通道。

**Skia**。third_party/skia 1,075 个对象，Ganesh 241、Graphite 126、Skottie 73、SkSG 23。第一轮已经关闭 Dawn，Graphite 须按新图重算。skia/features.gni 34 直接由平台推导 skia_support_skottie，不能只往 args.gn 填 false。cc/paint/BUILD.gn 164–177 已有 skottie_wrapper_stub.cc，可沿该入口排除原生 Lottie 动画、资源解析和传输缓存。网页 CSS 动画和 JS Canvas 可独立保留。XMP 涉及 HDR 增益图，单列。

**Node 的第二套解析**。third_party/electron_node/deps/cares 有 91 个对象。lib/dns.js 30、233、291 同时通过 cares_wrap 访问系统 getaddrinfo 和 getnameinfo。先把 lookup、lookupService、地址族常量及异步请求封装从解析通道中分离，再删 Resolver、resolve 系列、独立服务器配置与 c-ares 依赖。还要同步 promises 和 src/node_binding.cc 61。直接删绑定会损坏 Node 普通联网。此项会改变 Node API，前一轮未动。

**国际化**。third_party/icu/source 有 457 个对象。Shotium 的 third_party/icu/README.shotium.md 记录了从 cast 数据重打包、静态表压缩与按需解压。现有三种界面语言限制只影响界面包。可独立缩小未用的数据表，但应保留中文分词、Unicode 归一化、时区和 Intl。静态压缩还会改变多进程共享与首次使用开销，不能直接认定更快。

## 可以按字节定位的资源

从 .2 的三个 pak 读取 v5 偏移表，按 .info 对应实际资源。只计主条目的存储长度，别名不重复计，未计算 ZIP 压缩后大小。

|旧资源|载荷字节|处理|
|---|---:|---|
|六段 Chrome 引导 FLAC|4,823,369|第一轮已从 WebView3 打包列表排除 browser_resources.pak，不重复计入下一批|
|Tracing 页面 JS|578,463|第一轮已排除该页面包|
|USB 厂商与产品名表|232,315|移除 WebUSB 设备展示和 services/device/public/cpp/usb/usb_ids.cc 的读取者，再去掉 build/electron_paks.gni 对应输入|
|空间音频 HRTF|136,404|排除 renderer/platform/audio/hrtf_database.cc 77 对应读取者和 Blink 资源。关闭扬声器后离线音频仍可能用它|
|WebDriver BiDi mapper JS|118,134|components/bidi_mapper/buildflags.gni 由平台推导。一起处理 components/resources/BUILD.gn 102、components_resources.grd 34 和宿主注册|
|阅读模式资源|56,859|按 web_distiller_resources.grdp 排除|
|受监督用户页面|25,406|按 supervised_user_resources.grdp 排除，保留网络错误与证书错误页|

后两项及 BiDi 仍可能随 components_resources.pak 进入新包。不要直接删除整个共享资源包。

## 可复用的调查数据

[构建源目录统计](source-groups.csv)和[Shotium 路径对照](shotium-paths.csv)配合使用。从旧版 electron.exe 的显式输入取 13,016 个对象、1,719 个静态库，展开 alink 后合并去重共 34,614 个对象，按对象路径计数。它们包含可能被 ThinLTO 和链接器丢弃的代码。统计不覆盖单独生成的 DLL、Rust 内部模块和运行时动态加载。

排除 gen、electron 和上级目录引用后，26,440 个对象对应的源路径中，20,012 个在当前 Shotium 目录下找不到同路径文件。Blink modules 为 1,285 / 1,286，core 为 711 / 2,733，platform 为 319 / 883。路径差异包含版本、改名、外部依赖和架构差异。Shotium 没有同路径的 V8、Content、ANGLE 等代码，不能把这 20,012 项当删除清单。

本地从仓库根目录执行以下命令可再次读取已有 Ninja 和 pak，不调用 GN 或编译器。units.csv、archives.csv 和 payloads.csv 分别保留对象、库和资源明细。

    python script/webview3/inspect-ninja.py dist/cr161/src/out/WebView3Release dist/webview3/audit D:/Github/chromium
