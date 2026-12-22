# WebView3 网络内核第二轮调查

本文是候选清单，未改变构建。路径相对 Chromium 161 src，electron/ 对应本仓库。以普通桌面应用的 HTTPS、网页登录、系统代理、WebSocket 和本地资源为基线。优先移除正常请求也会经过的包装层，再缩减只在特殊页面触发的实现。

## 第一批，去掉请求路径与会话创建的固定工作

### 1. 网络模拟会包装真实 HTTP 事务

- services/network/network_context.cc:3974 无条件安装 SetWrapHttpNetworkLayerCallback。throttling/throttling_network_transaction_factory.cc 的 CreateTransaction 每次都把底层事务包进新建的 ThrottlingNetworkTransaction。这里计的是经过该工厂的网络事务，缓存命中不一定经过。
- 从 electron/shell/browser/api/electron_api_session.cc:861、884、1886 移除 enableNetworkEmulation 和 disableNetworkEmulation。同步切断 DevTools Network 协议模拟入口、NetworkContext::SetNetworkConditions、独立模拟会话的创建与清理、url_loader.cc:558 的 token、websocket.cc:620 的模拟会话选择和 P2P 模拟拦截。再撤掉工厂包装、services/network/BUILD.gn:228–241、286 的 8 个实现。保留真实网络调度、拥塞控制及 WebSocket 并发限制。
- 代价是应用不能模拟弱网和离线。更适合先做这一组，因为删调试界面后底层依然参与真实请求。

### 2. 预取关闭后仍保留一层工厂

services/network/network_context.cc:937、1099 的缓存和初始化受 kNetworkContextPrefetch 控制，但 1329 仍构造 PrefetchMatchingURLLoaderFactory。prefetch_matching_url_loader_factory.cc 的构造函数另建 CorsURLLoaderFactory 并持有 Mojo receivers、断线处理和调度队列。可先保留最小接收器外壳，将请求直接送给现有 CORS 工厂，移除缓存命中、匹配和预取客户端。再把接收器、Clone、重置及断线生命周期移入同一所有者，删除 services/network/BUILD.gn:132–139 的四个实现。同步关闭 Content 推测预取调用，保留显式 preload、普通导航、跨域校验和资源优先级。

### 3. 私密状态令牌有独立数据库

electron/shell/browser/net/network_context_service.cc:108 为持久会话指定 trust_token_database_name。services/network/network_context.cc:3693–3712 创建 PendingTrustTokenStore，有路径时安排 SQLiteTrustTokenPersister 和 BLOCK_SHUTDOWN 任务，否则创建内存实现。network_service.cc:517 另建 TrustTokenKeyCommitments。切掉参数、初始化、查询和清除回调、url_loader_factory.cc:306 的请求辅助工厂、Blink 令牌接口及 services/network/BUILD.gn:398 的 trust_tokens 目标。保留 cors/cors_url_loader_factory.cc:79 对不支持请求的明确拒绝。令牌反滥用流程将不可用，部分站点可能追加验证。Cookie、OAuth 跳转和 HTTP 认证走各自路径，不要删除已有用户库。

### 4. 网络质量估算必须切到服务端

除 Electron 观察器外，services/network/network_service.cc:498 创建 NetworkQualityEstimatorManager，958 提供 Mojo 绑定，990 还有直接取估算器的路径。一起移除访问、URLRequestContext 注入、资源调度对估算结果的依赖，改用无估算结果时的调度默认值，再移出 net/nqe。保留连接变化通知和 DNS 失效。影响 navigator.connection 的 RTT、带宽和自适应资源加载。

## 第二批，把重复实现交给系统或收敛到单一后端

|候选|源码路径与切法|损失及边界|
|---|---|---|
|V8 PAC 代理脚本服务|electron/shell/browser/net/system_network_context_manager.cc:196 为上下文装入 ChromeMojoProxyResolverFactory。移除该注入、electron/chromium_src/BUILD.gn:63、electron/shell/utility/electron_content_utility_client.cc:95、160 和 electron/BUILD.gn:717。services/network/url_request_context_builder_mojo.cc:113–127 已有无工厂分支，进入 net/proxy_resolution/configured_proxy_resolution_service.cc:882，Windows 工厂在 262 选择 WinHTTP。随后收掉 ProxyResolverFactoryMojo 和专用脚本取回分支。|保留系统代理、显式代理和绕过列表。WinHTTP 对 PAC、WPAD、认证和脚本兼容性可能不同。创建 Mojo 工厂不等于已启动进程。Shotium 的 shot/shot_network.cc:149 直接连接，联网桌面应用不宜照搬。|
|主机名映射实验|services/network/network_context.cc:3981 起的 kHostResolverRules、kHostRules 和 kDnsHostMappingExperiment 在进入系统查询前改写名字。去掉参数解析、实验校验、builder 的映射注入后再排查 MappedHostResolver 其他调用。|失去命令行测试映射，Windows hosts 仍由系统解释。不要误删代理绕过匹配。|
|共享压缩字典|content/browser/storage_partition_impl.cc:3722 可打开 shared_dictionary_enabled。services/network/network_context.cc:979–1006 决定磁盘或内存实现。移出 url_loader_factory.cc:344、cors/cors_url_loader_factory.cc:309、响应字典写入、清理回调和 net/shared_dictionary 的事务包装。|不再协商 dcb、dcz，失去跨请求字典复用。普通 gzip、Brotli 可保留。|
|Zstd 网页响应|Shotium build/args/shot.gn:224 设置 disable_zstd_filter。WebView3 还需撤掉 electron/shell/browser/net/system_network_context_manager.cc:192 的 enable_zstd，确保不声明支持已删除的编码。net/BUILD.gn:1411、2096、2259 有条件分支。|强制返回 zstd 的服务器会失败。其他模块可能仍使用 zstd，不能按整个库估算。|
|磁盘缓存只留一种格式|net/disk_cache/disk_cache.cc:159–221 在 Windows 对 DEFAULT 走 blockfile，显式 SIMPLE 走 SimpleBackendImpl。SQL 开关已关。全局收集显式 SIMPLE 和 blockfile 调用，按使用者需求选择一个磁盘后端，保留内存后端。|影响 Service Worker、代码缓存和旧缓存格式。不要把可再生 HTTP 缓存与离线站点数据一并清理。|
|Kerberos 协商|Shotium build/args/shot.gn:207 的 use_kerberos=false 对应 net/BUILD.gn:1762 的 Negotiate。NTLM Win 在 1729 独立选入。|企业域登录及认证代理可能失败。默认保留，不能用普通表单登录覆盖这项需求。|

## 第三批，协议和后台服务

- **域可靠性上传**。services/network/public/mojom/network_context.mojom:547 默认关闭，但 services/network/BUILD.gn:373 仍直接依赖 components/domain_reliability。删除 network_context.cc:4123 的监控和内置配置、1243 的关闭、2281 的清理、3402 的测试接口、4276 的上传授权回调。独立于 enable_reporting。预期优先减少构建输入，不能宣称省掉默认上传。
- **网络日志导出**。electron/shell/browser/api/electron_api_session.cc:1442、1954 暴露 netLog。沿 NetworkContext::CreateNetLogExporter、NetworkService::StartNetLog、AttachNetLogProxy 和 StartNetLogBounded 去掉外部捕获、临时目录、文件观察者和跨进程日志代理。保留大量 socket 与请求代码共用的 NetLogWithSource 接口。失去线上网络抓取诊断。
- **Web Bundle 子资源**。services/network/cors/cors_url_loader_factory.cc:434 创建 WebBundleURLLoaderFactory，url_loader_factory.cc:232–243 转发子资源。一起移除 Blink 加载入口、这两处分发、上下文管理器和 services/network/BUILD.gn:263–269。明确拒绝未支持的 bundle 请求。Electron ASAR 走宿主文件层，独立于 WBN。
- **Oblivious HTTP**。NetworkContext::GetViaObliviousHttp 位于 network_context.cc:1425，处理器在 services/network/BUILD.gn:123。先清点调用该 Mojo 方法的专用客户端，再移除方法和实现。不可将原请求改为明文直连。普通 fetch 不用这个入口。
- **WebRTC P2P**。Shotium build/args/shot.gn:84 使用 is_p2p_enabled=false。services/network/BUILD.gn:274、431 和 NetworkContext::CreateP2PSocketManager 是直接切口。联动 Content、Blink 的 PeerConnection、ICE 和数据通道，保留独立摄像头捕获、WebSocket 和普通 UDP 使用者。会失去实时通话和 P2P 数据通道。
- **HTTP/3 与 WebTransport**。NetworkContext::CreateWebTransport、services/network/web_transport.cc、QUIC 提示缓存与 net/http/http_network_session.cc:115、146 的默认工厂和会话池必须一起处理。还要清理流竞争、Alt-Svc 的 h3 选择与 QUIC 代理 socket。保留 HTTP/2、HTTP/1.1 和 QUICHE 内被 HTTP/2 共用的代码。不能只把 enable_quic_proxy_support 设为 false，net/BUILD.gn:1101 仍有客户端实现。仅支持 h3 的服务会不可用。
- **设备绑定会话列为保留项**。net/BUILD.gn:1499 虽有 enable_device_bound_sessions，但 services/network/BUILD.gn:44 与 318 的条件不同，network_context.cc:1103 及 4054 还涉及管理器与单点登录。裁剪可能影响登录续期。保留 HTTPS 证书校验、CT、HSTS、Cookie 加密、跨源控制、网络隔离键和代理策略。

## 旧版输入规模

取 .2 的 out/WebView3Release/obj 下对应 Ninja 目标中生成 .obj 的 cxx 行，按源目录归类。仅反映编译工作量，无法推导最终体积或启动收益。

|目标|编译单元|候选子集|
|---|---:|---|
|services/network/network_service|145|共享字典 15、网络模拟 8、P2P 5、Web Bundle 3。模拟中的 1 个仅用于 P2P。|
|services/network/trust_tokens/trust_tokens|26|私密状态令牌|
|components/domain_reliability/domain_reliability|11|域可靠性监控|
|services/proxy_resolver/lib|5|专用代理脚本服务，另有上层工厂|
|net/net|604|QUIC 含子目录 49、NQE 16、共享字典 4、blockfile 16、simple 14、SQL 21。SQL 已在新配置关闭。|

第一轮真正值得做的是去掉真实 HTTP 事务上的模拟包装、收缩预取工厂、移除令牌持久化和合并系统代理路径。这四项分别影响请求、工厂、会话与专用服务，不需要改变站点隔离或证书校验规则。
