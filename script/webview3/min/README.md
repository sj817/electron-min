# 用 Min 验证自编译运行时

选择 [Min 1.35.8](https://github.com/minbrowser/min/tree/ef39979f39a6cc6b578736d951eac7f5aa31db93)。这个版本在 main 和 js 下有 116 个 JavaScript 文件，共 17,013 行。它用 BaseWindow 和 WebContentsView 组合浏览器界面和网页标签，涉及自定义协议、预加载、沙箱、持久化和 IPC。原项目指定 Electron 45.3.2。这里分别验证官方 Nightly 和自编译版本。

## 准备源码

从 Electron 仓库根目录运行 PowerShell 7。不要在已有工作副本上执行 clone。使用 Node 24 和 npm，安装依赖时跳过安装脚本。Min 的开发环境安装脚本会更改所安装的 Electron 的文件协议权限，这里改由上游 afterPack 在应用私有副本上设置。

```powershell
git clone https://github.com/minbrowser/min.git dist/webview3/min-src
Push-Location dist/webview3/min-src
git switch --detach ef39979f39a6cc6b578736d951eac7f5aa31db93
npm install --ignore-scripts --no-audit --no-fund
npm run build
Pop-Location
```

上游没有提交 lockfile。保留安装生成的 package-lock.json，重复安装用 npm ci --ignore-scripts 并确认 dragula 的修订号。本次使用 4e4ad9c5fbe9f90ec8395c91dcc5ec8e7ce7f55b。构建包含主进程、浏览器界面、样式和 preload。

## 打包和回归

两个参数目录均为解压后的 Windows x64 发行包，含 version、electron.exe、resources 及 locales。自编译版使用 electron:electron_dist_zip 生成的 dist.zip。不能直接传入包含完整 obj 和 gen 的编译目录。

```powershell
node script/webview3/min/pack.mjs dist/webview3/v47/runtime
node script/webview3/min/pack.mjs dist/webview3/native/runtime
```

脚本使用 Min 的 scripts/createPackage.js，指定本地运行时和全新的输出目录，关闭签名和 exe 图标编辑。保持 Min 的 asar=false 和文件协议 fuse 设置，验证原始运行时哈希不变。每次打印一个 win-unpacked 目录。使用实际输出路径替换以下两个示例目录。

```powershell
$env:WV3_NATIVE_INDEX = '1'
node script/webview3/min/bench.mjs 5 dist/webview3/min-package-STOCK/win-unpacked dist/webview3/min-package-NATIVE/win-unpacked
Remove-Item Env:WV3_NATIVE_INDEX
```

测试逐轮交替顺序，在独立副本中隐藏主窗口并加载 probe.cjs。每次启动都用新目录和空会话，禁用外部名称解析，跳过首次联网导览，不安装浏览器或更改默认程序。通过 Min 自带的 addTab 消息打开两个本机网页，在界面的标签元素上触发切换和关闭。核对网页沙箱、上下文隔离、同源 localStorage、未提交的表单内容、Canvas 像素及 Min 自带缩略图 IPC。只在检测到原生接口时主动冻结后台标签并检查冻结期间的计时器和恢复事件，指定 WV3_NATIVE_INDEX 可防止定制版缺少绑定却通过。原始应用未开启自动冻结策略。

结果保存在本次打印目录的 report.json。readyMs 和 firstTabMs 从启动进程计到标签栏可用和首张测试网页标题出现，switchMs 包含切换事件、轮询和像素验证。privateKiB 为两个页面均驻留时 app.getAppMetrics() 的私有内存之和。原始包和测试副本分开保存。隐藏窗口下 Min 定时获取预览可能报告无可读画面，测试另外在计时结束后临时激活绘制，明确要求返回一张 100 × 70 PNG。未覆盖联网服务和全部浏览器功能。
