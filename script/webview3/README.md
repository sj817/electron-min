# WebView3 共享运行时实验

接手当前 Windows 版本请先读 [WebView3 .4 交接文档](HANDOFF.md)，其中包含本地构建、内存基线和后续实验建议。

最新的 [Windows x64 Release 构建说明](release.md)记录了从源码编译的无调试版本及其功能边界。下文的 Electron 45 和 Nightly 数字仅适用于早期共享启动器实验。

第二阶段的[共享进程与页面冻结](host.md)使用 Electron 47 Nightly 验证多个受信前端共用浏览器和 GPU 进程，同时保留独立的渲染器与存储分区。下面是第一阶段的文件共享实验。

WebView3 是这里的项目代号。Windows x64 启动器使用完整的 Electron 发行包，在同一用户的 NTFS 卷上共享引擎文件。应用各自拥有主进程、渲染进程和 app.asar。请为不同应用设置不同的 package.json name 和 productName，避免 Electron 的默认用户数据目录重名。

## 构建和运行

需要 PowerShell 7、Visual Studio x64 C++ 工具、Windows SDK、Node.js 和仓库声明的 @electron/asar。从仓库根目录运行。

```powershell
./script/webview3/build.ps1 -App ./script/webview3/probe -Out ./dist/webview3/release
```

### 可选的安装压缩

给 build.ps1 增加 `-CompactRuntime` 后，首次解压时对至少 64 KiB 的文件尝试使用 [Windows Overlay Filter 的文件压缩](https://learn.microsoft.com/en-us/windows/win32/api/wofapi/nf-wofapi-wofsetfiledatalocation)。仅在临时目录中使用 LZX，随后才创建清单、发布运行时和建立硬链接。某个文件不适合压缩、权限不足或系统不支持时仍可按原样使用。已安装的同摘要运行时直接复用，不重新压缩，也不为不同压缩选项创建另一份引擎。

压缩增加首次安装和读取时的 CPU 成本，默认关闭。可运行以下测试，逐文件核对 ZIP 内容及 [GetCompressedFileSizeW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getcompressedfilesizew) 返回值，然后破坏测试目录内的 ZIP 副本，离线启动打包应用并验证工作区恢复和淘汰。

```powershell
./script/webview3/compact-test.ps1 -Zip ./electron-v47.0.0-nightly.20261211-win32-x64.zip
```

2026-12-12 本机 Windows x64 的官方 Nightly 运行时共 73 个文件，SHA-256 全部一致，逻辑大小 394,798,567 字节，压缩存储 165,668,041 字节，约节省 58%。其中 electron.exe 从 271,345,664 字节降至 116,785,152 字节。仅计运行时文件，不含目录项、缓存清单和应用。下载 ZIP 仍为 168,525,565 字节。并发编译 Chromium 期间从本地 ZIP 安装用时 14.94 秒，单次观测。未测量无管理员权限的系统是否可以启用压缩。

### 分发与缓存

解压 `dist/webview3/release/bundle.zip`，保持 `WebView3.exe` 和 `app.asar` 在同一目录。启动 WebView3.exe 可以查看通信测试。用自己的应用目录替换 -App 参数时，只传入可分发的应用内容，包含 package.json、入口文件和运行依赖。构建器会打包整个输入目录，暂不处理需要解包的原生扩展或额外的 resources 文件。不要把密钥或开发目录放进输入目录。

- 默认从 [Electron 45.7.0](https://github.com/electron/electron/releases/tag/v45.7.0) 获取 win32-x64 ZIP。首次使用也可把完全相同的 ZIP 命名为 runtime.zip 放到启动器旁边。启动器使用系统 curl.exe 和 tar.exe，无需用户安装 Node。
- 自建 GitHub Releases 时用 `-Runtime ./my-runtime.json` 指定与 runtime.json 相同结构的锁定文件。标签为 `v<version>`，资产名为 `electron-v<version>-win32-x64.zip`，解压布局须兼容 Electron。核对可信来源的字节数与 SHA-256 后重新编译。启动器内嵌两个摘要，不跟随 latest。
- 缓存位于 `%LOCALAPPDATA%\WebView3\win-x64\<运行时摘要>`。准备过程对同一运行时加文件锁，校验下载包和应用，临时目录准备完成后重命名。runtime 子目录保存公共文件，每个应用摘要目录通过硬链接复用这些文件，并用 WebView3App.exe 启动打包模式。已安装的应用可以直接运行这个文件，跳过启动器检查。
- 热启动只比对清单、文件长度和修改时间，可检测常规损坏。缓存目录属于当前用户的信任范围。它不能防止有同一用户写权限的进程恶意替换缓存。共享文件禁止原地改写，包括图标、签名、fuses 和引擎自更新。不同版本并存，旧版本没有自动回收。启动器创建子进程后退出，不代理其退出码。
- 交付包尚未签名。发布前还需明确签名、更新与卸载策略。此分支的 min-electron 属于旧实验，WebView3 未启用它。下文第一阶段的数据来自官方预编译二进制。自编译的 WebView3 47 可通过 `-ReleaseManifest` 从本地 ZIP 安装，参见[正式版与离线分发](release.md)。

## 复测

```powershell
./script/webview3/test.ps1 -Zip ./electron-v45.7.0-win32-x64.zip -Count 21
```

如果通过独立工具目录安装了 @electron/asar，两个脚本都可以用 -Asar 指定 bin/asar.mjs。测试构建只允许使用单独的 WV3_TEST_CACHE。测试生成两个不同的应用，校验错误包拒绝、并发安装、离线复用、共享文件身份、应用修复和缺失硬链接恢复。结果和测试目录保留在 dist/webview3/test-* 下，每次约占用 1 GB，可在测试结束后清理。

在相同引擎上将同一应用分别打包成独立版和共享版。两边各预热一次，交替执行 21 对独立进程启动。隐藏窗口使用独立测试配置目录，从启动进程之前计时，到页面完成两次 requestAnimationFrame 回调。这个检查点不能代表屏幕实际显示时间。另检查打包模式、沙箱预加载、上下文隔离、IPC、Canvas 像素、截图、PDF、WebAssembly 和 WebRTC 接口存在性。没有覆盖全部 Chromium 功能或真实音视频通话。

### 2026-12-12 本机记录

Electron 45.7.0，Chromium 156.0.8078.129。下表为中位数，另列绘制检查点的 P95。

| 项目 | 独立版 | 共享版 |
| --- | ---: | ---: |
| app.whenReady | 212 ms | 229 ms |
| 页面绘制检查点 | 698 ms | 744 ms |
| 页面绘制检查点 P95 | 1,261 ms | 1,705 ms |
| 10,000 次 Canvas 绘制及回读 | 20.8 ms | 24.2 ms |
| JavaScript 整数循环 | 29.8 ms | 30.3 ms |
| 进程私有内存合计 | 161,808 KiB | 162,800 KiB |
| 进程数 | 4 | 4 |

同一应用用 Compress-Archive 压缩，独立 ZIP 为 162,630,573 字节。共享版测试时为 102,646 字节，最终重新编译的交付 ZIP 为 102,647 字节，约相差 1,584 倍。示例 app.asar 只有 9,222 字节，实际应用越大，倍数越低。首次安装另需下载 158,514,720 字节，公共引擎及清单占 374,953,222 字节。第二应用缓存独占数据 15,365 字节，另计分发目录的启动器、应用文件和 NTFS 元数据。引擎本身没有缩小。最终交付包在本机首次联网运行到绘制检查点用时 25.973 秒，阻断下载后第二次运行用时 0.923 秒，各测一次。

probe/read-table.cjs 提供限定窗口、主框架和本地页面的只读批量接口。在共享版中读取同样的 4,096 个 Uint32 表项，逐条等待为 280.2 ms，每组并发 64 条为 41.0 ms，一次批量为 0.9 ms。按顺序逐项校验返回值。相对逐条等待约快 311 倍，相对分组并发约快 46 倍。独立版也能使用同一接口。批量接口适合可以合并的读取，对有顺序依赖的请求没有这样的保证。未实现 Chromium 通用性能提升 100 倍或引擎本体缩小 1,000 倍。
