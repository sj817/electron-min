# WebView3 Windows x64 Release

这个版本从 Electron 47 开发分支及其锁定的 Chromium 161.0.8214.0 源码编译。它使用上游 Release 优化配置，版本号为 `47.0.0-webview3.2`。产物仅供本地验证，尚未签名，也没有发布为上游稳定版。

## 交付文件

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

## 本机验收

2026-12-12 的直接运行包为 149,343,680 字节，展开后 371,340,879 字节。离线安装包为 149,551,375 字节。已有匹配引擎时只需 104,800 字节的工作区启动包。该数字随应用内容变化，不计入引擎体积。

隔离缓存中首次安装耗时 6.93 秒，71 个运行时文件逐一通过 SHA-256 检查。LZX 将这台机器上运行时文件的存储量从 371,326,197 字节降至 151,971,032 字节，不含目录、应用数据和保留的下载包。更换为无效 ZIP 后，测试工作区仍可离线运行。另一个应用没有携带 ZIP，准备后核验了两个应用和缓存中的引擎 EXE 共享同一个 NTFS 文件。未测量普通用户账户的压缩权限。

原生冻结与后台行为的 15 项定向测试、WebRequest 的 63 项测试均通过。五轮对比中，三个独立测试工作区与共享宿主分别使用 12 和 6 个进程，私有内存之和的中位数为 446,632 和 200,224 KiB。该测试只适用于同一宿主管理的受信页面。共享磁盘文件不会自动合并应用进程。普通桌面应用另见 [massCode 的六轮测试](masscode/README.md)。
