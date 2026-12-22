# pagemap：逐页内存归类

对进程的每个已提交页调用 `QueryWorkingSetEx`，归到 映像段 / 匿名共享段 / 线程栈 / NT 堆 / 私有保留区。独占合计与 psutil USS 逐字节一致。

```powershell
python script/webview3/pagemap/run.py dist/webview3/Release-x64-v4/runtime            # 隐藏空白窗口
python script/webview3/pagemap/run.py dist/webview3/Release-x64-v4/runtime --show     # 可见窗口
python script/webview3/pagemap/run.py <runtime> -- --in-process-gpu                   # 透传启动参数
python script/webview3/pagemap/pagemap.py <pid> [<pid> ...] --json out.json           # 分析任意进程
```

列含义：`private` 独占驻留（=USS）；`sole` 可共享但只有本进程映射；`commit` 私有提交。
`big pool` / `reservation` 按保留区大小分组，PartitionAlloc 与 V8 的具体归属为推断（带 `?`）。

## .4 空白窗口基线（2026-12-20，隐藏窗口，静置 5 秒）

| 进程 | 独占 MiB | 线程 |
|---|---:|---:|
| 主进程 | 23.56 | 46 |
| GPU | 19.86 | 72 |
| 渲染 | 10.31 | 10 |
| 网络 | 6.77 | 23 |
| 合计 | 60.49 | 151 |

| 归属（四进程合计） | 独占 MiB |
|---|---:|
| 32 GiB 池（推断 PartitionAlloc） | 15.70 |
| CFG 位图（每进程约 2.4） | 9.61 |
| 4 GiB 池（推断 V8 指针压缩笼） | 4.14 |
| NT 堆 | 3.13 |
| electron.exe `.data` 写时复制 | 2.09 |
| 线程栈（151 个线程） | 2.01 |
| NVIDIA 驱动 `.data`（GPU） | 1.62 |
| 其余小保留区 | ~17 |

## 其他工具

| 脚本 | 用途 |
|---|---|
| [calibrate.py](calibrate.py) | 分配已知类型内存，校准各保留区身份 |
| [exp.py](exp.py) | 空白窗口启动参数变体对比 |
| [hold.py](hold.py) | 启动空白应用并保持，供调试器/工具挂载 |
| [heapwho.py](heapwho.py) | NT 堆块按虚表和持有者指针归因（cdb） |
| [umdh.py](umdh.py) | UMDH 栈归因（需提权；本机栈数据库报满，未成功） |
| [datamap.py](datamap.py) | `.data` 脏页按目标文件归因（需 llvm-pdbutil 导出） |
| [pawalk.py](pawalk.py) | 读 PartitionAlloc 元数据，按槽大小/根/虚表统计 malloc |
| [paslots.py](paslots.py) | 抽样指定大小的 PA 槽内容 |
| [masscode-hold.mjs](masscode-hold.mjs) | 跑 massCode 写入+重启回读并保持 |
| [mcexp.py](mcexp.py) | massCode 启动参数变体对比 |
| [single/skips.cdb](single/skips.cdb) | 调试器里跳过单进程模式的前两处断言 |

PDB 导出必须与被测 exe 同一次构建：`dist/webview3/pdbdump` 对应 .4，`dist/webview3/pdbdump-v5` 对应 v5。重新导出：

```powershell
$u = 'dist/cr161/src/third_party/llvm-build/Release+Asserts/bin/llvm-pdbutil.exe'
& $u dump --section-contribs dist/cr161/src/out/WebView3Release/electron.exe.pdb > dist/webview3/pdbdump/contribs.txt
& $u dump --modules dist/cr161/src/out/WebView3Release/electron.exe.pdb > dist/webview3/pdbdump/modules.txt
& $u dump --publics dist/cr161/src/out/WebView3Release/electron.exe.pdb > dist/webview3/pdbdump/publics.txt
```
