# 从渲染器开始反向选入 Blink 能力

调查对象是 Chromium 161 Windows x64。路径相对 third_party/blink/renderer，行号对应本地树。以下均为源码调查和下一轮建议，未编译。标为注册的地方只证明添加了回调，不等于创建了整套服务。

## Shotium 真正砍到了哪里

D:/Github/chromium 同路径的 modules 目录只剩五个顶层文件，已经没有功能子目录。modules/modules_initializer.cc 的 Initialize 只调用 CoreInitializer，InstallSupplements 为空，画中画工厂返回空指针。对照 WebView3 旧 core/core.ninja 中的源路径，Shotium 找不到全部 36 个 workers、26 个 streams、8 个 script_tools、11 个 fragment_directive 文件，也找不到 inspector 下 71 个文件中的 67 个。比较的是同路径文件存在性，可能包含版本差异和迁移。

WebView3 可以复用这个拆法。以 modules/modules_initializer.cc 为边界，先把默认初始化列表改为显式选入，再沿引用关闭绑定与 GN 目标。第一版选入 DOM 事件与绑定、访问性、拖放、Canvas 2D、ImageBitmap、字体、存储、剪贴板、网络、文件与 Worker。保留 preload 隔离世界、应用现用的 WebGL、视频和图像采集。对接普通网页登录时保留凭证与 WebAuthn。不要照搬静态截图路径对 Fetch、Streams、DOM 消息和脚本的裁剪。

## 第一批直接触及对象分配和注册

|生命周期|定位|动作与代价|
|---|---|---|
|每个渲染进程|controller/blink_initializer.cc 244–332|移去 LeakDetector、V8DetailedMemoryReporter、CallStackGenerator、WebNNIntrospection 接收器，联动浏览器侧请求者。HighestPmfReporter 在 Windows 初始化后从首次导航开始报告，可单独删。CrashMemoryMetricsReporter 还在 OOM 路径使用，需同时清理回调。保留 MemorySaverController 与分配器。|
|每个渲染进程|modules/modules_initializer.cc 170–221|移除两处 GPUCanvasContext 工厂，分别服务 HTMLCanvas 与 OffscreenCanvas。WebGL 1/2 是另外四个入口，可独立保留。若放弃实时通信，继续追 InitializeWebRtcModule 与媒体采集共享初始化。|
|每个页面|modules/modules_initializer.cc 378–385 与 core/page/page.cc 277–298|删 AudioGraphTracer，保留同函数的 SessionStorage。将 PointerLockController、ContextMenuController 和 ValidationMessageClientImpl 改成首次使用时分配。验证气泡、右键菜单均有宿主用途，销毁时不可因访问器而新建对象。|
|每个本地根帧|core/frame/local_frame.cc 2238–2258、972–975|成对去掉 InspectorIssueReporter 与 InspectorTraceEvents 的创建、探针注册和注销。PerformanceMonitor 与 CoreProbeSink 有独立消费者。AdTracker 和 LCPScriptObserver 受条件控制，不计入必然创建。|
|每个窗口|core/frame/local_dom_window.cc 243–270 与 modules/modules_initializer.cc 243、319–346|Electron 关闭拼写服务后这里仍创建 SpellChecker、TextSuggestionController。先断 TextSuggestionBackendImpl，再处理 local_frame.cc 4472、4482、4746 的引用返回接口和编辑器直接调用。保留 InputMethodController、中文输入法和文本选择。再去掉三个传感器控制器、手柄和 ManifestManager 的主世界初始化。|
|每个文档|core/dom/document.cc 1059、5156、7440|FragmentDirective 直接分配。先将普通 URL 快速路径改为不分配，保留对指令片段的剥离语义。若放弃文本定位，再切 core/page/scrolling/fragment_anchor.cc 29–34 和 controller/blink_initializer.cc 346 的 AnnotationAgent。普通 #id 定位仍需工作。|
|各类帧|modules/modules_initializer.cc 224–282 与 controller/blink_initializer.cc 334–362|切 DocumentMetadataServer、AIPageContentAgent、InnerTextAgent、InnerHtmlAgent、DictationAgent、FrameMetadataObserverRegistry 与 DevToolsFrontendImpl 的绑定和窗口回调。保留 DOM 的 innerText、innerHTML 与读屏支持。去除 AudioRendererSinkCache 窗口监听时保留 UserMediaRequestProvider 的摄像头路径。|

## 第二批把 core 内嵌的浏览器业务整体拔出

下列数值只计 .2 的 core/core.ninja 中相应子目录 C++ 编译单元。core/BUILD.gn 277–342 可见这些源列表独立并入 core，删 modules 目录不会触及它们。

|候选|入口、闭环与代价|
|---|---|
|WebMCP 与声明式表单工具，script_tools 8|core/html/forms/html_form_element.cc 187–507、845–928、1775 包含模型上下文注册、执行、取消和工具自动提交。core/dom/document.cc 8258 也引用 ModelContext。一起移除工具属性处理、IDL 和检查器代理，普通表单 submit、校验、自动填充保留。|
|PWA 安装及启动协议|modules/modules_initializer.cc 234–242、341、DidChangeManifest 联动 LaunchQueue、InstallationServiceImpl、AppBannerController、ManifestManager。再处理 core/html/link_manifest.cc、html_install_element.cc 和 install_result_event.cc。失去网页安装提示、启动文件队列及 manifest 消费，Service Worker 缓存可独立保留。|
|推测导航，speculation_rules 8|core/script/script_loader.cc 486、992、1334 与 core/dom/document.cc 2917、5229、5381。移除规则解析、变更监听与候选上送。未知类型脚本仍须保持不可执行。独立保留 preload、modulepreload 和常规资源加载。|
|锚点预测与性能训练，lcp_critical_path_predictor 3|core/html/html_anchor_element.cc 586、620 通往 anchor_element_metrics_sender.cc 45–82。另一路经 core/frame/local_frame.cc 1081、2254 与 core/dom/document.cc 4672、10681，去掉预测器和子资源统计。保留正常点击、History、PerformanceObserver 与 LCP 指标。|
|移动适配统计及内容采集，mobile_metrics 2、content_capture 5|core/frame/local_frame_view.cc 381、3582 创建检查器并包围绘制，工厂可返回空。local_frame.cc 2566、2753、2799 按 WebContentCaptureClient 创建内容采集器。先砍无消费者的上报，再切绘制钩子。不同于 getDisplayMedia。|
|文本引用与注释，fragment_directive 11、annotation 6|沿第一批文档入口去掉文本选择器匹配、标注接口与定位代理。代价是链接不能再高亮指定段落。保留普通查找、选择和 CSS 高亮。|
|广告观测，ad_tracker 9|local_frame.cc 2251、2288、3134 涉及脚本归因。先拆纯统计，再追踪干预策略是否读取标记。保留用于资源限制和隔离的判定，不能据此直接删全部九个。|
|诊断协议，inspector 71|从 LocalFrame 的两个探针开始，跟进 modules_initializer.cc 296–318 的主线程和 Worker 代理，以及 core/BUILD.gn 192 的 generated 目标。Console、异常与性能观测共用基础类型，保留宿主日志回调。|
|更激进的兼容取舍|core/view_transition 14、navigation_api 7、geolocation 7 均在旧图中。可分别舍弃视图过渡、Navigation API、网页定位。视图过渡影响部分 SPA 动画，Navigation API 不能误删 History，定位也有独立 HTML 元素和权限入口。|

## 第三批按生成绑定规模重排

旧图 bindings/core/v8/v8.ninja 有 1,101 条 C++ 规则，bindings/modules/v8/v8.ninja 有 1,777 条。用生成文件 v8_X.cc 的 X 匹配 bindings/idl_in_core.gni 或 idl_in_modules.gni 的 X.idl，只有唯一对应一级子目录时计入。分别能归类 791 和 1,144 个名称。其余含联合类型、迭代器等，未强行分摊。下表给出匹配名称数，不能视为可节省的对象数或字节数。

|按用途分组|匹配数量|裁剪边界|
|---|---|---|
|WebGPU、XR|110、77|先砍这两项。WebGL 另有 81，许多图表、地图和编辑器仍使用它。|
|PeerConnection、Web Audio、WebCodecs|75、67、65|优先实时通信和声音。视频编辑应用会使用 VideoFrame，不能把 WebCodecs 与设备音频捆绑移除。|
|支付、WebTransport、蓝牙、语音、USB|37、21、19、18、17|切专用 API，分别保留普通网络支付、WebSocket、操作系统音频以外的普通输入设备路径。|
|传感器、加密媒体、MIDI、手写识别、NFC、Presentation|14、11、11、10、10、10|加密媒体绑定与 Widevine 分开裁。手写识别 API 与系统输入法分开裁。|
|凭证、File System Access、旧 FileSystem|49、23、21|这些数量也很大，但登录、用户文件选择、拖放目录与 OPFS 均可能使用，放在最后。|

### 三处容易漏掉的硬引用

1. **生成列表与数据库**。bindings/BUILD.gn 83–126 将各组 IDL 汇入同一 web_idl_database，bindings/modules/v8/BUILD.gn 17–30 又显式枚举 generated_in_modules.gni 中的字典、联合、迭代器等。同步修改 IDL、partial 接口、生成输出清单、modules/BUILD.gn 依赖和事件工厂。避免直接编辑 gen 产物。
2. **结构化克隆**。bindings/modules/v8/serialization/v8_script_value_serializer_for_modules.cc 124–149、274–309 直接引用 VideoFrame、AudioData、RTCDataChannel、MediaStreamTrack、RTCCertificate 等。反序列化与传输列表必须同步修改。保留旧标签编号，对无法读取的历史数据明确失败，不能把编号转给另一种对象。
3. **主世界与隔离世界**。bindings/modules/v8/v8_context_snapshot_impl.cc 61–75、125–146、470–475 涉及 Window、Document、Node、EventTarget 等安装函数和引用表。启用上下文快照的构建需使用同一批绑定再生成快照。保留 preload 上下文隔离与 BindingSecurity，避免把设备 API 的删减扩大成宿主隔离变化。
