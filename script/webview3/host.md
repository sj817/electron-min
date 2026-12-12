# 共享进程与页面冻结

这套主进程模块面向同一发布者维护的多个受信 Web 前端。三个前端共用 Electron 主进程、GPU 进程及公共服务，每个前端在自己的 BrowserWindow 和 session 分区中运行。示例保留 Chromium 的多进程架构，显式开启渲染器沙箱与上下文隔离。每个窗口的 preload 只暴露读取状态和按固定 ID 切换页面的能力。

共享会引入故障关联。主进程退出会影响所有窗口，主进程拥有所有分区的访问权。独立的第三方 Electron 应用不能直接把各自的 main 脚本放入这个进程。继续使用独立应用时，可以复用上一级的引擎文件共享方案。

## 运行

在仓库根目录使用 PowerShell 7 构建示例。依赖和 -Asar 参数见[打包说明](README.md)。

```powershell
./script/webview3/build.ps1 -App ./script/webview3/host -Out ./dist/webview3/host-release -Runtime ./script/webview3/nightly.json
```

解压 bundle.zip 并打开 WebView3.exe。示例用三个工作区展示同源页面的独立本地存储，每个工作区写入的笔记只在本机保存。切换到第二个工作区，再切回第一个，观察渲染器 PID 和恢复次数。切换到第三个工作区时，缓存只保留最近一个后台页面。被淘汰的工作区会在下次打开时重新加载笔记。示例为未签名实验包，运行时固定在 Electron 47.0.0-nightly.20261211，版本与第一阶段的稳定版分开安装。

## 接入

在 app.whenReady() 后创建一个 ViewHost。每个 ID 都应在同一用户数据目录内保持唯一、稳定。entry 和 preload 为受信的本地文件路径。需要自定义 IPC 时通过 setup 在 loadURL 前注册处理器，范围限定在对应 webContents，并验证主框架与页面 URL。

```js
const { ViewHost } = require('./host/view-host.cjs')
const host = new ViewHost({
  editor: { entry: editorPath, preload: editorPreload, canDiscard: true },
  meeting: { entry: meetingPath, preload: meetingPreload }
}, { capacity: 1 })

await host.open('editor')
// 在编辑器确认重要状态已保存后才允许挂起
await host.park('editor')
await host.open('meeting')
await host.open('editor')
```

- 默认使用持久分区。指定 ephemeral 为 true 会使用内存分区。新的应用 ID 会在首次打开时创建对应 session。不要在同一主进程里把不同的应用映射到相同 ID。相同 ID 的操作串行执行，不同 ID 可以同时加载。
- park 仅处理声明了 canDiscard 的页面。对仍在录音、通话、执行交易或同步的应用不要调用它。调用方须自行确认任务可以暂停。冻结保留内存中的页面，只有销毁窗口才会回收渲染器。
- park 成功返回 native 或 cdp，不适用时返回 false。容量为零时，允许丢弃的页面直接关闭。超过容量时销毁最早暂停的窗口。close 和 closeAll 直接销毁对应窗口。需要保存状态的应用必须先完成保存。
- 新增的 webContents.setPageFrozen 调用 Chromium 的 WebContents::SetPageFrozen。只允许对明确隐藏的页面发出请求，并拒绝冻结正在加载、播放声音、捕获、需要绘制或禁止后台节流的页面。返回值表示请求是否被接受。窗口恢复可见时，Chromium 会自动解冻。
- 官方 Nightly 没有此新增接口。宿主默认不附加调试器。示例及测试显式设置 allowDebugger，使用当前进程内的 Page.setWebLifecycleState 做对照，不启动远程端口。已有调试会话时拒绝接管。CDP 验证无法代替对新原生绑定的编译与测试。
- 宿主限制弹窗及顶层导航，面向固定的本地文档。它没有自动接管其他 Electron 应用，也没有合并跨应用的渲染器。

## 对照实验

```powershell
node script/webview3/host-bench.mjs ./dist/webview3/v47/runtime/electron.exe 9
```

传入解压后的标准 Electron 可执行文件，保留 resources/default_app.asar。测试生成独立用户目录，将记录写到 dist/webview3/host-*/benchmark.json。可换用编译后的 electron.exe 复测，检查报告中的 backend 是否为 native。示例包另有 --wv3-smoke 参数，使用内存分区验证工作区状态、淘汰和恢复，结果写入用户数据目录的 wv3-smoke.json。

2026-12-12 本机使用 Chromium 161.0.8211.0，后端为 CDP。每轮按顺序打开三个同负载的隐藏窗口，对照组启动三个独立 Electron 实例，实验组启动一个宿主。两组分别有三个不同的渲染器 PID。第三个窗口完成后等待 800 ms，汇总 app.getAppMetrics() 的 privateBytes。9 轮交替执行，表中使用中位数。

| 指标 | 三个独立实例 | 一个共享宿主 |
| --- | ---: | ---: |
| 进程数 | 12 | 6 |
| 私有内存合计 | 455,352 KiB | 207,756 KiB |
| 首个前端 | 1,427.2 ms | 1,420.4 ms |
| 第二、三个前端 | 1,316.5 ms | 321.6 ms |

另在同一宿主内交替恢复和重建相同内容的隐藏页面，各测 15 次。恢复中位数 2.87 ms，重建中位数 329.35 ms。重建时间从旧窗口已销毁后开始计时。终点均为完成 JS、IPC 和 Canvas 像素核对，未测量屏幕呈现时间。恢复复用了已驻留的渲染器和 DOM。此结果不代表冷启动或 Blink、V8 通用运算加速。另一次 5 轮复测得到 453,700 与 207,348 KiB，首个前端分别为 857 和 1,010 ms，首启未体现稳定提升。

改为按 ID 并发调度后，在本机展开 Chromium 源码期间又跑了 3 轮。独立组与共享组私有内存分别为 456,492 和 203,224 KiB，进程数仍为 12 和 6。恢复和重建的中位数为 3.48 和 350.45 ms。各轮受到后台磁盘活动影响，不能用不同批次的耗时判断调度改动本身的收益。

回归覆盖 Cookie 和 localStorage 隔离、重复打开、不同页面同时加载、沙箱、调试器占用、冻结期间计时器停止、恢复后继续执行、淘汰与重建、渲染器异常退出后其他页面可用、调试会话丢失后的恢复。原生接口对应测试位于 spec/api-web-contents.spec.ts。
