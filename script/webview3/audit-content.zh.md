# 从 StoragePartition 到每次导航的裁剪清单

调查对象为 Windows WebView3 的 Chromium 161。路径默认相对 content/browser，electron/ 和 content/public/ 相对 Chromium src。以下均为源码候选，未修改内核。数字取自 .2 的 out/WebView3Release/obj/content/browser/browser.ninja，按 cxx 规则的源码子目录计数。对象创建不代表已经产生磁盘访问，编译单元也不能换算成节省的字节或毫秒。

## 第一批　宿主没有实现，分区仍在做事

**最优先切掉每个分区的后台任务恢复。** Electron 可为不同 session 使用不同存储分区。以下工作在分区初始化时发生，多窗口共用同一分区时不重复按窗口计。四个目录 background_fetch、background_sync、push_messaging、content_index 合计 46 个编译单元。可保留页面的 fetch、Service Worker 请求拦截、Cache Storage 和 IndexedDB。

|入口与规模|宿主证据|要一起处理的路径|
|---|---|---|
|Background Fetch 29|electron/shell/browser/electron_browser_context.cc 709 的 GetBackgroundFetchDelegate 返回空|storage_partition_impl.cc 1557 建上下文。storage_partition_impl_map.cc 465 在 PostCreateInitialization 直接解引用并 Initialize。background_fetch/background_fetch_context.cc 65 添加观察者并 GetInitializationData，background_fetch_data_manager.cc 59 还调 Cleanup。切掉两处初始化、Frame 和 SW 的 BackgroundFetchService、数据清理配额类型与 Shutdown。失去网页后台下载注册，普通下载管理器单独存在。|
|Background Sync 11|同文件 714 的 GetBackgroundSyncController 返回空|storage_partition_impl.cc 1561 调 Init，background_sync/background_sync_context_impl.cc 62、185 创建管理器。移除一次和周期同步、Dedicated Worker 与 SW 入口、background_sync_launcher.cc、renderer_host/render_process_host_impl.cc 2957 和 2966，以及 devtools/protocol 下 service_worker_handler.cc 与 network_handler.cc 对同步状态的访问。离线应用需自行在恢复联网时重试。|
|Push 3|同文件 699 的 GetPushMessagingService 返回空|分区 1540 创建 PushMessagingContext。browser_interface_binders.cc 1359、2110 分别绑定页面与 SW，push_messaging_router.cc 仍访问后台调试服务。切断网页远程推送，保留宿主主动发出的通知。|
|Content Index 3|browser_context.cc 488 默认 GetContentIndexProvider 返回空，未见 Electron 覆盖|分区 1554 创建 ContentIndexContextImpl，1345 关闭。browser_interface_binders.cc 1579、2092 分别注册 Frame 与 SW。移除离线内容目录，不影响网页缓存本身。|

同一个 PostCreateInitialization 在持久分区还会投递一个后台任务，递归清理已废弃的 WebSQL 目录。新建专用数据目录可以省去这次调度。复用历史配置时改为一次性迁移，避免遗留旧数据。

## 第二批　把附加服务从基础存储剥离

- **Cookie 变更订阅，3 个单元。** storage_partition_impl.cc 1599 创建 CookieStoreManager 并 LoadAllSubscriptions。cookie_store/cookie_store_manager.cc 117、145 注册 SW 观察者并请求所有注册项中的订阅数据。storage_partition_impl_map.cc 361 还直接调用 ListenToCookieChanges。同步处理 Frame、Worker 绑定和管理器 739、755 的直接解引用。移除的是 SW 的 cookiechange 订阅与恢复路径，保留网络 CookieManager、登录态、document.cookie 和 Electron session.cookies。保留订阅但等到网页首次打开才初始化会漏掉更早的事件。
- **支付处理器，10 个单元。** storage_partition_impl.cc 1565 创建 PaymentAppContextImpl 并 Init。browser_interface_binders.cc 1342、1834、1971、2098 分别注册四类入口。payments/payment_app_provider_impl.cc 373 仍引用后台调试上下文。整组删后不提供基于 SW 的支付应用，常规 HTTPS 收银台页面保留。
- **持久通知。** notifications 目录共 11 个单元，部分为普通通知共用。分区 1546 无条件初始化 PlatformNotificationContextImpl，notifications/platform_notification_context_impl.cc 126 创建代理并请求 GetDisplayedNotifications。electron/shell/browser/notifications/platform_notification_service.cc 143–162 的两个枚举函数为空实现，明确不支持持久通知。优先切持久通知存储、定时触发、SW 通知路由，保留临时网页通知和 Electron 的原生通知。不要将此路径计作已证实的数据库读写。
- **后台调试服务最后切。** 分区 1550 的 DevToolsBackgroundServicesContextImpl 被后台下载和同步以引用传入。还需移除 notifications/devtools_event_logging.cc、payments/payment_app_provider_impl.cc、push_messaging/push_messaging_router.cc、devtools/protocol/background_service_handler.cc 的调用。单独把服务指针置空会留直接解引用。
- **本机字体枚举，4 个单元。** 分区 1646 调 FontAccessManager::Create，browser_interface_binders.cc 1212 另有特性判断。content/public/browser/content_browser_client.cc 1340 默认 GetFontAccessDelegate 返回空。可移除 queryLocalFonts 暴露与本地字体表读取。保留 DirectWrite、字体回退和 CSS 字体渲染，设计工具依赖的枚举接口会缺失。

## 第三批　从窗口和导航去掉浏览器产品逻辑

|对象|源码入口与切法|影响|
|---|---|---|
|声明式性能上报，3 个单元|web_contents/web_contents_impl.cc 4744 直接创建 DeclarativePerformanceObserverCoordinator。其实现监听可见性、帧销毁、BFCache 和导航。分区 1662 的持久化存储才有特性判断。同步裁 browser_interface_binders.cc 1142 的 Host、按文档观察器、存储清理及窗口协调器。|保留常规 JS PerformanceObserver。关闭声明式报告会影响依赖该响应头的站点。|
|签名交换 SXG，20 个单元|loader/navigation_url_loader_impl.cc 792 在满足条件时加入 SignedExchangeRequestHandler，2097 创建处理器。content/public/browser/content_browser_client.cc 541 默认允许。一起移除 web_package 下的预取缓存、内层响应加载器、子资源工厂、DevTools 代理与格式协商。|不再接受 SXG，普通 HTTPS 不依赖这组实现。禁用整个格式后拒绝其内容，不把封装字节当网页执行。|
|FedCM 34，数字身份 5，短信 7|browser_interface_binders.cc 1622–1630 的 WebOTPService、DigitalIdentityRequest、FederatedRequestService。content/public/browser/content_browser_client.cc 1744–1752 返回默认身份对话框及空数字身份提供者。content/public/browser/webid/identity_request_dialog_controller.cc 99 在无拦截时取消账户选择。另查 browser_context_impl.cc 398 的惰性权限上下文、web_contents_impl.cc 2419 的 OnFedCmFederatedLogin、DevTools 身份模拟及短信服务。|不再支持依赖 FedCM、数字证件或自动短信验证码的网站。保留普通 OAuth 跳转、手填验证码、WebAuthn 与通行密钥。三个目录合计 46，短信代码是否共享需单独复核。|
|Fenced Frame 3 与广告标记|renderer_host/page_impl.h 376 直接内嵌 FencedFrameURLMapping。renderer_host/navigation_request.cc 2730、2923、2959 处理映射、取表和完成回调。先从 Blink 停止创建 fenced frame，拒绝对应专用导航，再去掉映射表、reporter 和配置。|只支持普通 frame 和 iframe。renderer_host/render_frame_host_impl.cc 19884 起的广告标签仍涉及下载策略，不能用统一返回非广告代替。旧 browser.ninja 没有独立的 interest_group、attribution_reporting、browsing_topics 目录，不将它们算作收益。|
|跳转链与 BTM，9 个单元|web_contents_impl.cc 4742–4743 连续调用 RedirectChainDetector 和 BtmWebContentsObserver。btm/btm_bounce_detector.cc 155 中前者对非 guest 窗口直接创建，后者 145 要求前者存在。browser_context_impl.cc 80、115、458 还包含清理任务和惰性 SQLite 服务。|仅在确定无需跨站跟踪防护的受控本地界面考虑整组退出。当前允许外部登录，建议保留。只关 kBtm 仍可能创建检测器并触发旧数据库清理。|

## 合并改动时的约束

先撤网页接口与各类 Worker 绑定，再移除分区创建、后置初始化、数据清理、关闭与调试协议调用，最后减 content/browser/BUILD.gn 的源和依赖。对旧分区保留对应的清除数据能力或明确迁移方案。不要拿掉 IndexedDB 所需的默认存储桶、配额系统、Cookie 本体和源隔离。库式 CDM 的存储初始化已由 ENABLE_LIBRARY_CDMS 控制，不重复计入下一轮。
