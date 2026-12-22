# 内存挖掘发现清单

编译一次很慢，先攒够发现再统一编译对比。每条记录：现象、证据、预计收益、改法、代价。
基线：.4 隐藏空白窗口，四进程独占 60.44 MiB，152 线程（可见窗口 62.94 MiB）。工具见 [README.md](README.md)。

| # | 发现 | 收益（空白，MiB） | 改法 | 需编译 | 状态 |
|---|---|---:|---|---|---|
| 1 | CFG 位图每进程约 2.4 MiB | 9.6 | 链接去掉 `/guard:cf` | 是 | 待编译 |
| 2 | GPU 进程 + D3D/NVIDIA 驱动 | 15.6 | 软件合成 + viz 进程内 | 否（参数已实测） | 待固化为默认 |
| 3 | 网络服务独立进程 | 6.0 | `NetworkServiceInProcess2` | 否（参数已实测） | 待固化为默认 |
| 4 | 单进程模式有 3 处阻塞 | 预计 5+ | cppgc 重复初始化 / 陷阱处理器 / Node 平台未登记隔离实例 | 是 | 根因已定位 |
| 5 | 所有 malloc 都落在 BRP 池 | 待测 | 关 BackupRefPtr | 是 | 待编译 |
| 6 | 主进程 NT 堆约 3 MiB 属于豆包输入法 | 每线程 42 KiB | 减少主进程线程；输入法本身无法去掉 | 部分 | 已查清 |
| 7 | 合并后主进程仍有 52 线程，约 25 个可砍 | 约 0.6（有输入法 1.6） | 线程池封顶、去掉追踪/采集/音频线程组、`--single-threaded-gc` | 部分 | 已查清 |
| 8 | `.data` 脏页 650–710 KiB/进程，实写仅 150–170 KiB | 约 0.5/进程 | 链接时把启动写入的全局排在一起 | 是 | 已查清 |
| 9 | 主进程 V8：123 个内置模块、代码空间空转 | 0.8（jitless 已实测）+ 约 0.7 | 主进程 `--jitless`；裁掉启动时无用模块 | 部分 | 已查清 |
| 10 | PA malloc：根证书库、UMA 直方图、Mojo、Node 选项表 | 约 1–1.5 | 证书懒加载、直方图禁录、渲染不建 Node 选项 | 是 | 已查清 |
| 11 | 关 GPU 后仍建 D3D11 WARP 设备 | 待测（0.5–2 噪声内） | 软件输出下不初始化 ANGLE/D3D | 是 | 已查清 |
| 12 | V8 新生代长到上限不收缩（massCode） | **24.3**（已实测） | `--js-flags=--max-semi-space-size=1` | 否 | 待固化为默认 |
| 13 | ASAR 归档头解析成 `base::Value`，每进程一份 | **6.3/进程**，massCode 12.6 | 紧凑索引 / 直接引用文件里的 JSON / 渲染进程不解析 | 是 | 已查清 |
| 14 | 大脚本源码按 UTF-16 常驻 | massCode 约 4 | 应用打包 `charset: ascii`；或引擎侧改存储 | 应用侧否 | 已查清 |

已实测组合（#2 + #3，仅启动参数）：**39.05 MiB（隐藏）/ 40.45 MiB（可见），−35%**，进程 4→2，线程 152→63。

## 归属已校准

[calibrate.py](calibrate.py) 在主进程和渲染进程里分别分配已知类型的内存，看哪块保留区增长：

| 保留区 | 身份 | 校准证据 |
|---|---|---|
| 32 GiB（上半有提交） | PartitionAlloc 常规池+BRP 池（malloc） | 渲染 50k DOM 节点时 +10 MiB |
| 32 GiB（上半无提交，仅渲染进程） | Oilpan / Blink GC 堆 | 渲染 50k DOM 节点时 +98 MiB |
| 4 GiB | V8 JS 堆（指针压缩笼） | 主/渲染各分配 100 万对象 +72/+74 MiB |
| 16 GiB | ArrayBuffer/Buffer 池（V8 沙箱内） | 主 `Buffer.alloc(64M)`、渲染 `Uint8Array(64M)` 各 +64 MiB |

## 1. CFG 位图

- 现象：每个进程一块 2 TiB 匿名映射视图，独占约 2.4 MiB，四进程合计 9.61 MiB（占空白 16%）。
- 来源：`dist/cr161/src/build/config/win/BUILD.gn:389` 无条件给链接加 `/guard:cf`。位图大小与代码体积成正比（WebView3.exe 205 MB）。
- 改法：链接去掉 `/guard:cf`。不改运行时代码。
- 代价：失去 Control Flow Guard 防漏洞利用保护。
- 验证：编译后 `section: CFG bitmap` 归零。与 #2、#3、#4 叠加时收益按剩余进程数缩小（每进程 2.4）。

## 2. GPU 进程与显卡驱动

- 现象：GPU 进程 19.9 MiB、72 线程，其中 57 个无名线程。NT 堆 6.3、驱动 `.data` 1.6（nvgpucomp64/nvwgf2umx）、32 MiB 写合并保留区 1.8、两个 1 GiB 保留区 1.5，均为 D3D/驱动所有。
- 实测：`--disable-gpu` GPU 进程降到 10.1，总量 −10.2；再加 `--in-process-gpu` 总量 44.8（−15.6），线程 152→86。可见窗口结果一致。
- 单开 `--in-process-gpu`（仍用硬件）无意义：驱动搬进主进程，主进程 40.9。
- 改法：WebView3 默认软件合成 + viz 进程内；应用可显式要求硬件加速时再开 GPU 进程。
- 代价：WebGL、硬件视频解码、大面积动画改由 CPU 光栅。需测帧率和 CPU（massCode 编辑、滚动）。
- 结果因显卡驱动而异，本机为 NVIDIA。

## 3. 网络服务进程

- 实测：`--enable-features=NetworkServiceInProcess2` 网络进程（6.7）消失，主进程只 +0.5，总量 −6.0。
- 代价：网络栈崩溃会带走主进程；失去网络服务沙箱。

## 4. 单进程模式

`--single-process` 启动即退出（0x80000003）。用 cdb + `electron.exe.pdb`（与运行时哈希一致）逐个定位，前两处在调试器里跳过后可继续（脚本 [single/skips.cdb](single/skips.cdb)）：

1. **cppgc 重复初始化**。主进程 `gin::IsolateHolder::Initialize → v8::V8::Initialize` 里 V8 发现 cppgc 未初始化，自行调用 `cppgc::InitializeProcess`，但没有经过 gin 的引用计数 `g_init_count`。进程内渲染线程 `blink::Platform::InitializeBlink → gin::InitializeCppgcFromV8Platform` 计数为 0，再次初始化，撞上 `CHECK(!g_page_allocator)`（`v8/src/heap/cppgc-internal/platform.cc`）。
   改法：Electron `JavascriptEnvironment` 在 `IsolateHolder::Initialize` 之前调用 `gin::InitializeCppgcFromV8Platform()`，让计数从 1 开始；或让 gin 在计数为 0 且 `cppgc::IsInitialized()` 时直接返回。
2. **WebAssembly 陷阱处理器重复启用**。`content::RenderProcessImpl::Create` 调 `v8::internal::trap_handler::EnableTrapHandler`，主进程 V8 已读取过状态，`TH_CHECK(can_enable)` 失败（`v8/src/trap-handler/handler-outside.cc:377`）。
   改法：单进程时跳过渲染侧的启用（与主进程共享同一份状态）。
3. **Node 平台不认识 Blink 的隔离实例**。整个进程的 V8 平台是主进程设置的 `node::NodePlatform`。渲染线程 `blink::V8PerIsolateData::Initialize → v8::Isolate::Initialize → NodePlatform::GetForegroundTaskRunner → ForIsolate` 找不到登记记录，`node::Assert` 后以退出码 86 结束。调试器无法伪造，需要写代码。
   改法：包一层平台，已向 Node 登记的隔离实例交给 `NodePlatform`，其余（Blink 主线程、Worker）回落到 `gin::V8Platform` 的行为（当前线程的 `SingleThreadTaskRunner`）。

三处之后是否还有更多，需要编译修完再跑。预期收益：去掉渲染进程固定成本（CFG 2.4 + `.data` 1.1 + 系统 DLL 写脏页 + 线程/TEB），约 5 MiB 起。

## 5. BackupRefPtr

- 现象：四个进程的 PartitionAlloc 内存几乎全部在 BRP 池（15.0 MiB），常规池接近 0，说明所有 malloc 都带 BRP 槽内引用计数。
- 改法：`enable_backup_ref_ptr_support = false`。槽内元数据消失，部分分配可落入更小的桶。
- 代价：失去 MiraclePtr 的释放后使用防护。收益需编译实测。

## 6. NT 默认堆：主进程大头是豆包输入法

- UMDH 不可用：提权后 `+ust` 生效，但栈跟踪数据库调到 512 MB 仍报满。改用 [heapwho.py](heapwho.py)：cdb 非侵入挂载列出所有堆块，读每块首个指针，落在模块内就按虚表用 PDB/微软符号解析；没有虚表的块反查持有者指针链。
- 主进程默认堆共 7256 个存活块，5.49 MiB（含 LFH 容器）。归属：
  - **豆包输入法（`tsf_oime_core.dll` 等，经 TSF 注入）约 3 MiB**：一个 1 MiB 清零缓冲（全部驻留）、43 个每线程 42,976 字节的块（1.8 MiB，几乎全零，均指向同一个 14 KiB 的 `tsf_oime_core` 对象，该对象还复制了环境变量字符串），另有约 70 KiB 小对象。
  - ucrt 每线程数据 43 × 1.9 KiB、COM/RPC、DirectWrite（64 KiB 事件缓冲 + 字体对象）、MSCTF 等系统组件合计不到 1 MiB。
- 输入法只注入主进程（有窗口的 UI 进程）；渲染、网络、GPU 进程没有。
- 结论：
  - 这部分与 Electron 无关，但用户机器上真实存在，且**按线程数线性增长（每线程 42 KiB）**。#7 砍主进程线程在装了这类输入法的机器上收益翻倍。
  - 本机基准都含这约 3 MiB；跨机器比较时要注意，或在无第三方输入法的环境复测。
  - 不能简单阻止注入：中文输入依赖它。
- GPU 进程的 6.3 MiB NT 堆属于显卡驱动，#2 关闭硬件加速后随之消失。

## 7. 线程

在目标配置（#2 + #3，两进程）下用 `cdb ~*kc` 抓全部线程栈逐个认身份（`stacks-*.txt` 由 [hold.py](hold.py) 启动后抓取）。主进程 52–53 个，渲染 10 个。

- **成本**：每线程栈约 15 KiB + TEB 8 KiB ≈ 23 KiB 驻留，另加 ucrt 每线程 2 KiB、PartitionAlloc 线程缓存（未单列）。装豆包输入法的机器每线程再 +42 KiB（#6）。
- **主进程可砍清单**（估计约 25 个）：
  - ThreadPoolForegroundWorker ×9：上限为 `max(3, 核数-1)`（`base/task/thread_pool/thread_pool_instance.cc:93`），本机 32 核。空闲 30 秒才回收，45 秒静置复测仍是 53 个。改法：WebView3 给线程池封顶 2–3。
  - node-V8Worker ×4：`shell/browser/javascript_environment.cc:304` 用 `RecommendedMaxNumberOfThreadsInThreadGroup(3, 8, ...)`。改法：降到 1。
  - ThreadPoolAudioWorker、ThreadPoolPresentationWorker：每个进程无条件创建（`base/task/thread_pool/thread_pool_impl.cc:119/129`），音频设备已裁。改法：不建这两个线程组，任务落到前台组。
  - PerfettoTrace（每进程，`services/tracing/.../perfetto_traced_process.cc:208`）、MemoryInfra（`base/trace_event/memory_dump_manager.cc:315`）：tracing 已裁，线程仍在。
  - VideoCaptureThread：`content/browser/renderer_host/media/media_stream_manager.cc:1559` 启动即建。
  - CacheThread_BlockFile：HTTP 磁盘缓存的块文件后端。可换内存缓存或 simple cache。
  - BrokerEvent（`device::TimeZoneMonitor`）、DManip Delegate Thread（触摸板 DirectManipulation）、Window owner thread（`ui/gl/child_window_win.cc`，软件输出下可能用不到）、7 个 ThreadPoolSingleThread*（COM STA 等，按需创建，需逐个查调用方）。
  - Windows 线程池工作线程 ×8（`ntdll!TppWorkerThread`，RPC/COM/输入法等系统组件），不可控。
- **渲染进程**：10 个，可砍 PerfettoTrace、Audio、Presentation、SingleThreadSharedForegroundBlocking，前台池封顶 1。
- **GC 线程爆发**：强制 10 次 GC 后渲染进程线程 10→21（V8 并发/并行 GC 拉起线程池工作线程），驻留 +0.9 MiB，30 秒内不回收。加 `--js-flags=--single-threaded-gc` 后保持 11 个。真实应用一定会 GC，这一项在 massCode 场景需要复测。
- 收益（空白、本机）：主进程砍 25 个约 0.6 MiB，含输入法约 1.6 MiB；渲染约 0.1 MiB；GC 线程爆发另计。

## 8. electron.exe `.data`

工具 [datamap.py](datamap.py)：`llvm-pdbutil dump --section-contribs/--modules/--publics` 导出 PDB（目标文件级归属），每个脏页按重叠比例分给目标文件；再与磁盘镜像逐字节比对，得出真正改写的数据量。

- `.data` 虚拟 1908 KiB（文件内 758 KiB，其余为 .bss）。
- 主进程 162 页 = 648 KiB 脏（其中 .bss 92 页），**与文件不同的 qword 只有 153 KiB**；渲染 177 页 = 708 KiB 脏，实写 170 KiB。
- 大头：V8 `interface-descriptors`（48 KiB，启动时填表）、V8 `flags`（31–35 KiB）、PartitionAlloc 分配器垫片分发表（33 KiB）、Blink `wtf/partitions`（30 KiB，仅渲染）、Node `node_javascript`（19 KiB，渲染进程不跑 Node 也被写）、gin `array_buffer`（15 KiB）、PartitionAlloc 内部分配器/保留区偏移表/GWP-ASan（约 30 KiB）。
- 改法：
  1. 链接顺序：把启动会写的全局（按 publics 定位）用 `/order` 排到连续页，脏页可从约 170 页降到约 45 页，每进程省约 0.5 MiB。
  2. 能 `constexpr` 的启动填表（V8 接口描述符）移进 `.rdata`。
  3. 渲染进程里 Node/Electron 主进程专用的全局被写，说明有跨进程的静态初始化，可改成按需初始化。

## 9. 主进程 V8 堆

`WV3_PAGEMAP_V8=1` 时空白应用导出 `v8.getHeapSpaceStatistics()` 和堆快照。

- 堆已用 3.46 MiB，物理 4.75 MiB：old 2.25、trusted 1.25（字节码在这里）、new 0.75、**code 0.50（只用了 0.04）**。字节码与元数据 0.70 MiB。外部脚本源码 2.45 MiB 是指向镜像 `.rdata` 的外部字符串，不算私有。
- 快照：`code:system`（SharedFunctionInfo/BytecodeArray/ScopeInfo 等）1.38 MiB、对象形状 0.38 MiB、FunctionTemplateInfo 0.08 MiB。根源是启动加载了 **123 个内置模块**（`ELECTRON_RUN_AS_NODE` 纯 Node 模式 117 个），含 ESM 加载器、TypeScript 剥离、worker_threads、child_process、net、dgram、readline/repl history、fs/promises、diff 等空应用用不到的模块。
- 实测（目标配置，2 轮）：
  - `--js-flags=--jitless`：主进程 −0.75 MiB、提交 −1.6 MiB（代码空间与编译器不再分配）。代价：JS 无 JIT，热点代码慢数倍。主进程只做调度时可接受，渲染进程不宜。
  - 强制 10 次全量 GC：主进程无收益（字节码未到老化阈值）。
  - 半空间限到 1 MiB、`--lite-mode`：空白下无可测收益。
- 改法：主进程默认 jitless（需能单独对主进程生效，现在 `--js-flags` 同时作用于渲染）；查清 Electron 主进程初始化为何拉起 child_process/net/dgram/readline 等并改为懒加载，预计再省约 0.7 MiB。

## 10. PartitionAlloc malloc 堆

工具 [pawalk.py](pawalk.py)：直接读 PA 元数据。本构建开了 `move_metadata_outside_gigacage`，元数据在池外一块 16 GiB、非对齐的保留区：`metadata(S) = 区基址 + (S − 池基址) + inner`，inner 为常规 4 KiB / BRP 12 KiB / 可配置 20 KiB。每个 16 KiB 分区页 32 字节 `PartitionPageMetadata`：+16 桶指针（桶 +24 为 `slot_size`），+24 低 15 位为存活槽数，末字节 bit6 有效、低 6 位为到槽跨度首页的偏移。再对存活槽首 qword 做虚表普查（PDB publics 里 21,879 个 `??_7` 虚表）。

- 修正 #0：主进程有两块 32 GiB 保留区。另一块只在 +16 GiB+32 MiB 处提交 512 KiB，是 **Electron 主进程自己的 cppgc 笼**，之前被 pagemap 误标为 BRP 池（约 0.5 MiB）。识别规则改为"能在元数据区找到有效槽跨度的那块才是 PA"。
- 目标配置空白：主进程存活 7.42 MiB（槽跨度容量 13.3 MiB，驻留约 9 MiB），渲染 3.73 MiB。主进程 91% 在 root `0x…5e80`（malloc），渲染另有 Blink 的分区。
- 小对象为主：主进程 80/48/96/64/112/32 字节槽合计约 2.8 MiB、4.6 万个对象。
- 按类认出的大户（仅对象本身，不含其指向的缓冲）：
  - **`bssl::ParsedCertificate` ×255，223 KiB**：启动即解析整套根证书（证书 DER 未在 PA 槽首出现，推测引用静态数据）。本地应用可能从不发 HTTPS。改法：证书验证器/信任库懒加载到首次 TLS 握手。
  - **UMA 直方图**：主进程 `SampleVector` ×530–553、`Histogram` ×208；渲染 `SampleVector` ×350。指标从不上传却在记录。改法：直方图宏编译为空，或 `StatisticsRecorder` 不建样本。估计含计数数组主进程 0.2–0.4 MiB、渲染 0.1–0.2 MiB。
  - **Mojo 接口**：`MultiplexRouter` ×210、`InterfaceEndpointClient` ×229、`MojoTrap` ×218、`ipcz::Router` ×119，对象本身约 0.3 MiB，另有消息缓冲。下一步按接口名归因，找启动时绑定却用不到的服务。
  - **Node 选项解析器**：`OptionsParser` 的 `AdaptedField`/`BitFieldOptionField` 约 500 个对象，主进程和**渲染进程都有**（沙箱渲染不跑 Node）。约 20 KiB/进程。
  - 无障碍：`views::ViewAXPlatformNodeDelegateWin` ×34、`ui::AXPlatformNodeWin` ×35。
  - `--disable-gpu` 下仍有 ANGLE 对象：`rx::Image11` ×128、`angle::ObserverBinding`（见 #11）。
- 大块：主进程 576 KiB、渲染 640 KiB 各一块，只有 6–7 页被写过，驻留很小；渲染 320 KiB 是 Blink 原子字符串表，正常。
- 碎片：主进程槽跨度容量 13.3 MiB 对存活 7.4 MiB。PA 的 `PurgeMemory(kDiscardUnusedSystemPages)` 能回收跨度内空闲页，Chromium 只在内存压力时调用。可在窗口静置/隐藏时主动触发，需编译验证。

## 11. 软件合成下仍有 D3D11 WARP

- 目标配置（`--disable-gpu --in-process-gpu`）主进程仍加载 `d3d11.dll`、`dxgi.dll`、`dcomp.dll`、`d3d10warp.dll`、`d3dcompiler_47.dll`：没有 SwiftShader 时 Chromium 用 D3D11 WARP（CPU 模拟的 D3D 设备）做 GPU 合成。
- 再加 `--disable-gpu-compositing --disable-software-rasterizer`：`d3dcompiler_47.dll` 与 ANGLE 对象消失，但 `d3d10warp.dll` 仍在（GPU 线程初始化时的 D3D 探测）。可见窗口两轮测得 38.2–39.8 MiB 对目标 40.6–42.5 MiB，差异在噪声范围内，需多轮确认。
- 改法：软件输出模式下不初始化 ANGLE/D3D11，不做 DirectComposition 探测。

## massCode 实测（2026-12-20）

工具：[masscode-hold.mjs](masscode-hold.mjs) 用 .4 运行时（硬链接，exe 改名以满足 `app.isPackaged`）加已验证的 massCode 4.7.1 归档，跑完基准的写入阶段（新建 SQLite 库、搜索、CodeMirror 编辑、自动保存），再跑重启回读并保持进程，`WV3_HOLD_V8=1` 时导出 V8 统计和主进程堆快照。[mcexp.py](mcexp.py) 按启动参数变体重复测量。`probe.cjs` 增加了 `WV3_HOLD` 分支，不影响原基准。

### 变体结果（重启回读，窗口隐藏，各 2 轮均值，MiB）

| 变体 | 合计 | 渲染 | 主进程 | GPU | 网络 | 搜索+编辑器可用 |
|---|---:|---:|---:|---:|---:|---:|
| .4 默认 | 250.4 | 132.3 | 86.2 | 25.0 | 6.9 | 2005 ms |
| + 新生代 1 MiB | 226.2 | 118.6 | 75.5 | 25.2 | 6.8 | 2004 ms |
| + 新生代 2 MiB | 229.1 | 121.0 | 76.7 | 24.5 | 6.9 | 1958 ms |
| 两进程配置（#2+#3） | 228.1 | 134.4 | 93.8 | — | — | 2003 ms |
| **两进程 + 新生代 1 MiB** | **201.0** | 119.5 | 81.5 | — | — | 2003 ms |
| 两进程 + 新生代 1 MiB + 单线程 GC | 204.5 | 124.3 | 80.2 | — | — | 2007 ms |

两进程 + 新生代 1 MiB 比默认少 **49.4 MiB（−19.7%）**，全部是启动参数，耗时不变。单线程 GC 把渲染线程 42→28，内存差在噪声内。

### 页面归属（.4 默认，单次 240.7 MiB）

渲染：PA malloc 55.6、V8 堆 44.4、Oilpan 4.4、一块 8 GiB 保留区 4.0（未认出）。主进程：V8 堆 33.4、PA malloc 30.9、NT 堆 5.1。

## 12. V8 新生代不收缩

- 主进程 V8：new space 物理 15.25 MiB，实际只用 1.83 MiB；old space 16.0/14.4；代码空间 1.75；加载 299 个内置/应用模块。
- 启动期间大量短命对象让半空间长到上限（默认 16 MiB），之后空闲不收缩。
- `--js-flags=--max-semi-space-size=1`：渲染 −13.7、主进程 −10.7，合计 −24.3 MiB，耗时无变化。2 MiB 上限效果接近。
- 改法：WebView3 默认给主进程和渲染进程设新生代上限（或空闲后主动收缩半空间）。代价是新生代 GC 更频繁，需在长时间编辑、大文件打开等场景复测 CPU 和停顿。

## 13. ASAR 归档头

- massCode 的 `app.asar` 头是 1,674,962 字节 JSON：6,428 个文件、726 个目录、6,416 个完整性块（每个文件都带 SHA256 和分块哈希）。
- Electron 把整个头解析成 `base::Value` 字典并缓存。主进程和渲染进程各一份：PA 里 48 字节槽各约 13–14 万个、96 字节约 3 万、144 字节约 2.9 万，内容是 `integrity`/`algorithm`/`blockSize`/`blocks`/`offset`/`size` 键和文件名。
- 对照实验：空白应用主进程只 `readdirSync` 一次该归档，主进程 28.7 → 35.0 MiB，三轮一致。**每份 6.3 MiB，是 JSON 原文的 3.8 倍。**
- 改法（由大到小）：
  1. 不把头解析成通用 `Value` 树：建紧凑索引（路径哈希 → 偏移/大小/是否解包），字符串直接引用映射进来的头部原文；完整性哈希只在开启 ASAR 完整性校验时按需读取。预计每份降到 1 MiB 以内。
  2. 渲染进程不解析（massCode 渲染开了 Node 集成才会打开 asar）。
  3. 打包侧：把 node_modules 里用不到的文件剔除（date-fns 等几千个文件）。

## 14. JS 源码按 UTF-16 常驻

- 渲染进程 PA 里 MB 级大块是脚本源码：主包 4,052 KiB、Vite 分块 2,844 KiB 和 1,300 KiB，均为 **UTF-16**。脚本里只要有一个非 Latin-1 字符，V8/Blink 就按每字符 2 字节保存整份源码。另有十几个 256–512 KiB 的 tmLanguage 语法定义（单字节）。
- V8 惰性编译需要源码常驻，不能简单丢弃。
- 改法：应用打包时 `esbuild charset: 'ascii'`（转义非 ASCII 字符），主包与分块减半，约省 4 MiB；语法定义按语言懒加载。引擎侧可考虑存 UTF-8 外部字符串，改动较大。
- 渲染 PA 里还有 `blink::StringResource8` ×1001、`TextResourceDecoder` ×396、`SourceStream` ×180，与脚本资源数量对应。

## 尚未认出

- massCode 渲染进程一块 8 GiB 保留区，驻留 4.0 MiB。

- 主进程一块 1 GiB 只保留（NOACCESS）区，驻留 0.95 MiB（不是 PA 元数据区，后者为 16 GiB）。

- 多处 64 KiB 保留区（只读/读写成对出现，相隔 512 MiB），合计约 1.5 MiB。
