# WebView3 .4 交接文档

> **2026-12-23 当前状态：v33b**（`dist/webview3/Release-x64-v33b`，**只能测内存，不能给人用**，有一个字符串比较的错误，v34 修）。使用中不压缩：原版 massCode 129.2 → 62.3 MiB，优化包 46.0。闲置压缩全开：原版 17.2–19.3，优化包 14.7–16.3。v33 里字符串文件和只读堆映射没有生效。改动、代价和未做的检查见 [memory-report.md](memory-report.md) 第二十七、二十八节，补丁和说明在 `dist/webview3/cut/`。**已知问题：** 强制连续标记的压力模式下，一个 V8 堆会一直不压缩。
>
> **上一版 v32，2026-12-22**（`dist/webview3/Release-x64-v32`）。编辑器打开、最佳应用包，加 `--js-flags=--idle-cppheap-packing --webview3-pack-cold-memory`：连续记录 20 分钟，闲置 130 秒后平均 16.5 MiB（15.6–19.9），没有整体还原。原版应用 130–240 秒 20.5–21.6，之后多次整体还原，最高 34.7，在查。带沙箱的网页要再加 `--webview3-pack-sandboxed-memory`。只加前一个开关时（v26 测得）：空白窗口约 11，编辑器打开 25.2，原版应用 35.1。这些开关都默认关闭，因为还没跑过长时间测试。v24–v29 有一个线程名单的隐患，v30 已修正。都不靠清空工作集。同场景的官方版：空白窗口 65.4，编辑器打开 198.7。改动、代价和已知问题见 [memory-report.md](memory-report.md) 第十八到二十六节。
>
> **不要使用这些版本：** v9–v16 的 `ELECTRON_RUN_AS_NODE` 和 `fork()` 一启动就崩；v16–v18 有偶发崩溃；v22、v23 不能用于带沙箱的页面；v24 在完整回收或退出时必崩。
>
> **v25 以后都没跑过全套检查和长时间测试。** 发布前要跑 `dist/webview3/v8cut/verify.sh v33 25`。 新补丁用 [export-patch.py](export-patch.py) 导出，编译和测量用 [lock.py](lock.py) 排队。

2026-12-20 · Windows x64 · Electron 47 · Chromium 161.0.8214.0

**当前任务是降低桌面应用实际内存占用。允许修改 C++ 与 Chromium，** 但尽量保持 Electron 本身完整，避免两边分叉维护：优先用独立新文件、低剪切补丁承载改动。保留普通网站登录、系统域名解析和现有渲染隔离。暂不拆分独立功能包。

**建议接手后先做单窗口初始化分段采样。** .4 比 .3 展开少了 16.52 MB，massCode 重启后独占常驻仅少 0.90 MiB，样本范围重叠。单窗口的主要增量集中在渲染和主进程。多工作区另有一条已经验证的路径，即同一应用内共享宿主。

> **2026-12-20 更新：已出 v5 本地构建**（`dist/webview3/Release-x64-v5`，版本号仍是 `47.0.0-webview3.4`，未提交）。v5 内置三档内存预设（`shell/app/webview3_memory_preset.cc`），并且：链接去掉 CFG（`win_cfg_link=false`，补丁 `build_allow_linking_without_cfg_bitmap.patch`）、关闭 BRP、`.data` 链接排序。
>
> 实测：空白窗口 60.3 → 50.0 MiB，massCode 238.8 → 212.3 MiB，负载后私有提交 −14.4%，6 轮基准无性能劣化。lean 档空白窗口 33.4 MiB，massCode 191.3 MiB。
>
> 全部证据和后续 C 批清单见 [memory-report.md](memory-report.md) 第十节；逐页工具见 [pagemap/](pagemap/README.md)。

## 1. 当前交付状态

- 主仓库为 `D:\Github\electron`，分支为 `min-electron/core-cut`，.4 交接时 HEAD 为 `b08e5fa93a`，当时的改动未提交，只检出这个提交无法还原 .4。之后的改动已于 2026-12-21 提交。保留专用编译树。没有推送或对外发布。
- 当前版为 `47.0.0-webview3.4`，仅本地未签名包。未生成离线安装器或独立共享启动器。两个 ZIP 已重新核对 SHA-256，均与 [manifest.json](../../dist/webview3/Release-x64-v4/manifest.json) 一致。
- [桌面版 ZIP](../../dist/webview3/Release-x64-v4/WebView3-47.0.0-webview3.4-win-x64.zip) 为 100,985,386 字节，展开后 239,626,810 字节，[WebView3.exe](../../dist/webview3/Release-x64-v4/win-x64/WebView3.exe) 为 205,135,872 字节。[运行时 ZIP](../../dist/webview3/Release-x64-v4/electron-v47.0.0-webview3.4-win32-x64.zip) 为 100,979,943 字节。
- 上一版保留在 `dist/webview3/Release-x64-v3`。官方对照为 `dist/webview3/v47` 中的 `47.0.0-nightly.20261211`。文中所有 `dist` 链接均依赖本机文件，跨机器交接需另存产物、分析目录和基准镜像。

### 接手时先看这些文件

| 入口 | 用途 |
|---|---|
| [交互报告](../../dist/webview3/Release-x64-v4/analysis/index.html) | 切换三种场景、独占常驻和私有提交，查看实验及磁盘构成 |
| [正式样本](../../dist/webview3/Release-x64-v4/analysis/samples.json) · [进程明细](../../dist/webview3/Release-x64-v4/analysis/memory.csv) | 核对应用和引擎哈希、每轮数据及阶段占比 |
| [实验汇总](../../dist/webview3/Release-x64-v4/analysis/experiments.json) · [宿主测试](../../dist/webview3/Release-x64-v4/analysis/host.json) | 对照回收、软件合成和共享宿主 |
| [构建说明](release.md) · [共享宿主](host.md) | 补丁、功能边界、会话分区及生命周期 |
| [构建参数](../../build/args/webview3-release.gn) · [发布检查](check-release.py) | 版本开关、必需和排除的依赖 |

## 2. 单窗口内存基线

同一份 massCode 4.7.1 与 better-sqlite3，三版轮换全部六种启动顺序。每轮使用独立数据目录，测试新建、搜索、真实 CodeMirror 编辑保存、重启回读，再单独启动空白窗口。正式组共 54 次启动，实验组另有 27 次。窗口隐藏、关闭后台节流、限制外部域名访问，操作结束静置 5 秒后采样。

| 独占常驻 USS 均值，MiB | 官方 Nightly | .3 | .4 | .4 相对 .3 |
|---|---:|---:|---:|---:|
| 空白窗口 | 75.24 | 70.29 | 69.57 | −0.72 |
| 编辑保存 | 258.18 | 253.40 | 255.81 | +2.41 |
| 重启回读 | 254.77 | 251.37 | 250.47 | −0.90 |

重启回读时 .4 的范围为 247.43–252.42 MiB，.3 为 249.46–253.15 MiB。编辑器可用耗时中位数分别为 2932.5 和 2888.0 ms，官方为 2954.5 ms。首轮启动异常偏慢，样本保留。当前数据不足以证明 .4 普遍更快或更省内存。

| .4 进程 | 空白 USS，MiB | 回读 USS，MiB | 回读占比 | 回读私有提交，MiB |
|---|---:|---:|---:|---:|
| 渲染 | 16.97 | 132.56 | 52.92% | 292.95 |
| 主进程 | 25.83 | 86.20 | 34.41% | 132.26 |
| GPU | 20.06 | 24.80 | 9.90% | 88.39 |
| 网络 | 6.71 | 6.91 | 2.76% | 10.59 |
| 合计 | 69.57 | 250.47 | 100% | 524.19 |

- USS 为各进程独占的物理驻留页。私有提交包含可能已换出的内存。工作集相加会重复统计共享页。以上数据均未测独立显存。占比按进程均值除以总均值计算。
- 重启时，从收到渲染就绪信号到编辑器内容可用，私有提交从 267.39 升到 523.21 MiB。期间包括 API、数据库查询、搜索和编辑器加载。空白页配置与业务页有差异，不能将差额全部归因于某个库。
- 渲染线程 V8 已用堆约 34.72 MiB，主线程约 22.28 MiB，Blink 受管理堆约 4.29 MiB。这些量与进程指标重叠。当前构建已裁掉 contentTracing，无法据此精确拆分 Blink、Skia 和原生分配器的物理占用。

## 3. 下一轮优先级

1. **单窗口先定位增量。** 在 [probe.cjs](masscode/probe.cjs) 的 API 就绪、搜索前、结果选中、CodeMirror 就绪处增加 [memory.cjs](masscode/memory.cjs) 的轻量进程采样。先定位增长阶段，再对应用测试副本分批延迟加载编辑器扩展、语言包或主进程服务。原始应用镜像保留作对照，改动副本单记哈希。一起检查编辑保存、重启回读和可用耗时。
2. **多工作区优先评估共享宿主。** 三个轻量工作区各保留独立渲染 PID。三轮中位数显示进程数从 12 降到 6，私有提交从 416.42 降到 186.30 MiB，减少 55.3%，后续打开耗时从 581.3 降到 111.7 ms。收益主要来自 GPU 和主进程。下一步用同一受信应用的真实多窗口复测 USS、分区隔离、崩溃影响和恢复。独立第三方应用不共用主进程。
3. **GPU 和回收策略保留为实验。** .4 重启场景关闭硬件加速后整组 USS 少 11.63 MiB。渲染器主动 GC 扣除等时等待组后少 11.35 MiB，空白页反而增加约 1.34 MiB。各三轮，未验证组合收益、帧率、CPU、停顿与长期回涨。正式包没有默认启用这些实验。

## 4. 如何重跑

以下命令在主仓库根目录使用 PowerShell 7。需要开发版 Node.js、可从 PATH 调用且装有 psutil 的 Python，以及上文的三份运行时。已有镜像 `masscode-EimG04` 提供应用输入。[compare.mjs](masscode/compare.mjs) 会校验 ASAR 和 SQLite 扩展，生成新的临时目录。编译与测量分时运行。

```powershell
Set-Location D:\Github\electron
$env:WV3_MEMORY = '1'
Remove-Item Env:WV3_EXPERIMENT -ErrorAction SilentlyContinue
$dir = node script/webview3/masscode/compare.mjs dist/webview3/masscode-EimG04 Release-x64-v4 Release-x64-v3
if ($LASTEXITCODE) { throw '生成测试镜像失败' }
node script/webview3/masscode/bench.mjs $dir 6 *> "$dir/bench.log"
if ($LASTEXITCODE) { throw "查看 $dir/bench.log" }
$run = Get-Content "$dir/bench.log" -First 1
python script/webview3/masscode/memory-report.py "$run/report.json" "$dir/analysis"
```

结果键 `native`、`testing`、`stock` 依次对应 .4、.3、官方。保留上面的 `$dir`，独立实验只跑 .4。对照与 GC 组仅在测试副本开放 GC。共享宿主脚本另外生成 `dist/webview3/host-*/benchmark.json`。

```powershell
try {
  foreach ($mode in 'software','control','gc') {
    $env:WV3_EXPERIMENT = $mode
    node script/webview3/masscode/bench.mjs $dir 3 *> "$dir/$mode.log"
    if ($LASTEXITCODE) { throw "查看 $dir/$mode.log" }
    $run = Get-Content "$dir/$mode.log" -First 1
    Copy-Item "$run/report.json" "$dir/analysis/$mode.json"
  }
} finally {
  Remove-Item Env:WV3_EXPERIMENT,Env:WV3_MEMORY -ErrorAction SilentlyContinue
}
python dist/webview3/Release-x64-v4/analysis/wv4exp.py "$dir/analysis"
$env:WV3_REQUIRE_NO_DEBUG = '1'
$env:WV3_REQUIRE_NATIVE = '1'
node script/webview3/host-bench.mjs dist/cr161/src/out/WebView3Release/electron.exe 3
```

宿主命令使用当前编译目录的 EXE，先核对版本。历史报告的 `wv4html.py` 写死了 .4 路径和部分结论，复测时不要直接运行覆盖基准。

## 5. 构建与已知问题

本轮沿用之前完成的内核裁剪，未新增 C++ 修改。专用 Chromium 树为 `dist/cr161/src`。它内部的 `electron` 与主仓库是两份文件。交接时构建参数和 RTC 补丁一致，但编译树的 `check-release.py` 缺少主仓库中的检查。**用主仓库的 release.ps1 打包。** 专用树已应用补丁，无需重复套用。新环境先按 [构建说明](release.md#构建) 配置 .gn 根目标、工具链、PGO 和补丁。

```powershell
Set-Location D:\Github\electron
$env:PYTHONUTF8 = '1'
$env:DEPOT_TOOLS_UPDATE = '0'
$env:DEPOT_TOOLS_WIN_TOOLCHAIN = '0'
$env:PATH = "D:\Github\depot_tools;$env:PATH"
Push-Location dist/cr161/src
try {
  ./buildtools/win/gn.exe gen out/WebView3Release
  if ($LASTEXITCODE) { throw 'GN 失败' }
  ./third_party/siso/cipd/siso.exe ninja -C out/WebView3Release -offline -local_jobs=12 electron electron:electron_dist_zip
  if ($LASTEXITCODE) { throw '构建失败' }
} finally { Pop-Location }
./script/webview3/release.ps1 -Out "./dist/webview3/rebuild-$(Get-Date -Format yyyyMMdd-HHmmss)"
```

- 本机专用树将 Windows LTO 链接并发限制为 12。编译输出目录会复用，换版前保留旧 PDB 或节贡献导出。已有 `dist/cr161/wv3size.txt` 与 `wv4size.txt` 可交给 [compare-pdb.py](compare-pdb.py) 对照，第三个参数指定新输出目录。
- 首次链接快照生成器缺 6 个符号。Blink 的两个能力查询文件仍引用内部工厂，已在 [RTC 补丁](../../patches/chromium/webview3_remove_rtc_and_video_encoding.patch) 的 GN 依赖中保留 `rtc_internal_video_codecs`。两个工厂对象的 PDB 贡献共 5,990 字节，未计其他依赖。不要仅因名称带 RTC 再删掉这项。
- [功能检查](../../dist/webview3/Release-x64-v4/analysis/smoke.json) 已验证 RTC 和 VideoEncoder 构造返回 NotSupportedError、VP8 WebM 录制不支持、页面冻结和恢复正常。VideoDecoder 接口存在，未实测实际播放。Node 移除了 63 个开发模块，应用应预编译 TypeScript。PDF、打印、扩展、DevTools、Inspector 等既有裁剪继续生效。
- [组件表](../../dist/webview3/Release-x64-v4/analysis/components.csv) 基于可归属的 202,342,322 字节。Blink 占 24.9%，V8 占 15.0%，Node 占 9.8%。这些比例仅适用于链接体积。若目标是降低常驻内存，回到第 3 节的运行时实验。
