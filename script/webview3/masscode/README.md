# massCode 桌面应用验收

用 [massCode 4.7.1](https://github.com/massCodeIO/massCode/tree/034f6c267b153d75305851293b09562bc512aa6b) 验证自编译的 Electron 能否运行真实的编辑器和 SQLite 原生扩展。上游项目使用 AGPL-3.0。所选修订的 src 下共有 264 个 TypeScript、Vue 和 JavaScript 文件，约 3.1 万行。此处只保存构建和测试脚本。生成的应用是本机验收用的未签名改版，未发布。

## 构建

Windows x64，PowerShell 7，Visual Studio 2026 C++，Node 24.22.1，npm 自带 node-gyp 12.4.0，pnpm 9.15.9，Python 3.11。先完成[原生运行时编译和验收](../host.md)，将定制 dist.zip 和 nightly.json 指定的官方 Electron 发行包分别解压至 dist/webview3/native/runtime 和 dist/webview3/v47/runtime。两者的根目录应包含 electron.exe 和 version。

从仓库根目录执行。build.ps1 汇总本次实际运行的构建步骤，要求使用新的 mc-stage。已有构建产物时可用 pack.mjs 单独重打包。

```powershell
./script/webview3/masscode/build.ps1
node script/webview3/masscode/bench.mjs ./dist/webview3/masscode-XXXXXX 5
node script/webview3/masscode/bench.mjs ./dist/webview3/masscode-XXXXXX 1 --compact
```

把 XXXXXX 替换为打包脚本输出的后缀。每次运行在输出目录下新建 test-\*，包含副本、用户配置和 report.json。压缩测试在测试副本上应用 Windows LZX，复核文件哈希和存储大小后再运行。

## 相对上游的改动

- 使用上游锁文件编译 Vite 界面、TypeScript 主进程和预加载脚本。上游指定 Electron 34，锁定的 better-sqlite3 12.4.1 无法用 Electron 47 头文件编译，报错涉及已变化的 V8 External、Context 和 PropertyCallbackInfo 接口。独立发行目录改用 [better-sqlite3 13.2.0](https://github.com/WiseLibs/better-sqlite3/releases/tag/v13.2.0)，用校验过的 Nightly 开发文件和 force_build 编译 Node-API 原生模块。两组共用相同的 addon 和 app.asar，逐个校验 SHA-256。
- 使用上游 electron-builder 配置生成 Windows 目录包，跳过签名、安装器、更新检查和协议注册。仅再次打包主进程、preload 和它们需要的运行依赖，Vue 和 CodeMirror 等渲染依赖由 Vite 打包。定制版 EXE 经 electron-builder 写入 ASAR 完整性资源，记录原始和打包后的哈希。
- 主题和默认存储位置指向用户数据目录。preload 使用 electron-store 已有的 IPC 获取该目录。本地 API 绑定 127.0.0.1。应用保留上游的 Node 集成和 webSecurity 配置，不宜用于打开不可信内容或保存敏感信息。实际回归用独立目录、临时端口和 SQLite 设置。普通手动启动沿用上游默认的 Markdown 存储。
- 基准在私有副本里为 ASAR 改名，使用独立测试入口加载归档内原来的主模块。用进程 IPC 隐藏窗口、跳过版本提示，并关闭后台节流来执行前台编辑测试。原始输出包不包含测试入口。另直接运行未改名的定制版原包，验证 API 返回 HTTP 200 和 SQLite 文件已创建。

## 2026-12-12 本机结果

两组交替进行 5 轮，每轮每组启动两次。第一次通过应用本地 API 新建片段，在 Vue 搜索框输入名称、选中匹配项，通过 CodeMirror 的输入事件替换代码，等待应用的 PATCH 自动保存成功。第二次复用同一配置目录，验证数据库文件头、API 查询和界面中的编辑器都能读回输入值。两组各 5 次写入和 5 次重启均通过。较早的测试有一次自动保存超时，最终测试增加了资料库、选中状态和绘制就绪检查。未验证所有界面操作和后台长时间运行。

| 中位数或包大小                 | 官方 47.0.0-nightly.20261211 | 定制 47.0.0-webview3.1 |
| ------------------------------ | ---------------------------: | ---------------------: |
| 首次收到 renderer-ready        |                     1,620 ms |               2,781 ms |
| 重启收到 renderer-ready        |                     1,622 ms |               2,661 ms |
| 初次完成建档、搜索和编辑器读值 |                     4,129 ms |               5,856 ms |
| 自动保存含轮询等待             |                       583 ms |                 615 ms |
| 写入后私有内存之和             |                  562,448 KiB |            624,176 KiB |
| 进程数                         |                            4 |                      4 |
| 目录文件字节数                 |                  438,457,520 |            586,066,499 |
| 两组均启用 LZX 后的存储字节数  |                  176,118,086 |            220,805,444 |

renderer-ready 由 Vue 初始化时发出，早于可交互状态。搜索与读值包括等待动画帧，隐藏窗口下约有两秒的调度等待。数据是完整测试路径的耗时。LZX 组另做各一次编辑和重启验证，两组都通过。文件存储量不含目录和文件系统元数据。定制版启用了 DCHECK，Chromium 修订号也不同，不能据此把性能差距归因于单个补丁。此应用没有调用冻结功能，不能从宿主复用测试外推其性能。
