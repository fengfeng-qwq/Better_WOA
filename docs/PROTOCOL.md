# stdio JSON-RPC 信封 v1.0

一行一帧，UTF-8。日志是 notification，命令是 request/response。

**传输（2026-10-04 改过一次，别再照旧文档理解）**：

| 方向 | 走哪条 | 为什么 |
|---|---|---|
| 前端 → 桥（请求） | **127.0.0.1 上的 socket**，端口与一次性 token 由 `engine_ready` 下发 | 实测 Dart 当父进程时会在子进程跑起来后若干秒**关掉 stdin 的写端**：桥读到 EOF → 按"没人再发指令"干净退出 → 退出码 0 → 界面上一个字都没有。同一条管道换成 Python 当父进程 30 秒不复发。句柄生死不归我们管，所以发指令不押在 stdin 上 |
| 桥 → 前端（响应 + 日志 + 通知） | **stdout 管道** | 这个方向实测稳定，且天然有序 |
| 手动跑桥（`python bridge.py`，无 `WOA_UI_PID`） | stdin 仍然是主通道 | 调试工具（`tools/rpc_probe.py`、`bridge/test_bridge.py`）照旧可用 |

只绑 127.0.0.1、只接一个连接、**首行必须是 token**，不对就拒掉继续 accept ——
否则本机任意进程都能连上来发 `bot.start`。

为什么当初选 stdio 而不是 WebSocket / gRPC：WS 要抢端口、多实例互撞、还要鉴权；
gRPC 的 protoc codegen 进 CI 不值。现在这条折中保留了 stdio 的"随父进程生、崩溃归属
清楚"，只把请求那一半挪到 socket。

**超时**（前端 `engine_client.dart` 的 `_slowMethods`）：`hello` / `device.connect` /
`bot.start` 各 120s，`device.scan` 60s，其余 25s。给这么宽是因为**冷启动首次
`import main_adb`（numpy / cv2 / OCR）实测要 32 秒**，用 25s 一刀切会把"慢"报成"卡死"。
桥因此在报 `engine_ready` 之前先在**主线程**上预热 import；不能开后台线程预热 ——
scan 的调用链也要 import，两条线程互相等 import 锁，实测把主线程钉住 90 秒以上
（Python 的 import 锁只在同一线程内可重入）。

## 帧

```jsonc
// 请求
{"jsonrpc":"2.0","id":1,"method":"device.scan","params":{}}
// 成功响应（result 里一律带 proto，前端据此判版本不匹配而不是猜）
{"jsonrpc":"2.0","id":1,"result":{"devices":[],"proto":"1.0"}}
// 失败响应
{"jsonrpc":"2.0","id":5,"error":{"code":-32601,"message":"unknown method x"}}
// 通知
{"jsonrpc":"2.0","method":"log","params":{"seq":42,"text":"...","ts":1791023414.02}}
```

`devices` 是**序列号字符串数组**（引擎 `AdbController.scan_devices()` 的原样返回），
不是对象数组 —— 前端曾经按 `{'serial':...}` 解析，结果下拉框永远是空的。

## 通知

| method | 含义 |
|---|---|
| `engine_ready` | 桥已装好 sink 与 Job Object、且引擎 import 预热完。带 `pid` / `job_object` / `config_path` / `config_exists` / **`cmd_port` / `cmd_token`** |
| `log` | 一行引擎输出。`text` 一律经 `json.dumps` 编码；前端可见性不影响桥收到的全量日志 |
| `state` | 运行态变更（`kind` = running / paused / bot_log / config） |
| `engine_error` | 某次调用或某个工作线程炸了。带 `type` / `message` / **完整 `traceback`** |
| `engine_died` | 桥自报退出。带 `reason` |
| `protocol_error` | 收到非 JSON。带 `raw` |

## 崩溃可见性

桥的临终原因**同时落盘**到 `%APPDATA%\Better_WOA\engine_exit.log`：notify 走的是
一条要排队、可能正堵在管道上、也可能根本来不及被读走的通道，只靠它就出现过的情况是
"引擎没了、退出码 0、界面一句原因都没有"。只有 start 行而没有退出行 = 没跑到清理
代码 = 被外部终止。

Flutter 前端启动桥时会强制设置 `WOA_LOG_FILE=<数据目录>/logs/engine-<时间>-<pid>.log`
与 `WOA_LOG_RAW=1`，因此产品运行时始终逐行保存全量原始日志。手动运行桥且未设
`WOA_LOG_FILE` 时不落盘；设了该变量但未设 `WOA_LOG_RAW` 时仍走摘要：

- 里程碑行（`>>> [配置]`、`>>> [模式]`、塔台续延、`❌`、`[统计]`、暂停/恢复）逐字保留；
- 流水行（`识别结果:`、`-> [动作] 拟人滑块`、`>>> [任务]`、`📊 [状态监测]`、`📋 [调度]`）
  折成每 5 分钟一条 `[摘要 HH:MM–HH:MM] 任务轮=… OCR帧=… 滑块=… 滑块均值=…ms
  地勤可用=a..b 分配=… 跳过=… 离场超时=… 验证失败=…`。

历史实测一通宵 13,163 行 → 433 行（30.4 倍）：十个计数与原文逐项对账相等，
关键行 337 条一条不丢、顺序不变（`bridge/test_digest.py` 回放真实日志证）。
流水行是"循环确实在干活"的唯一证据，所以是换成计数而不是丢弃。

`WOA_LOG_WINDOW_SEC=<秒>` 改摘要窗口长度。**stdout / 界面那一路完全不受落盘策略影响**。
普通用户前端只显示确认清单中的 85 类日志，隐藏 RPC 跟踪、扫描调试、只读抑制、启动调试、
nemu 调试截图、任务识别结果、原始点击/滑动、换机场状态重置、跨日统计落盘；开发者模式
显示全部并取消重复折叠。后端记录始终是全量的。

## 方法

`hello` · `config.load` · `config.save` · `config.apply` · `device.scan` ·
`device.connect` · `bot.start` · `bot.stop` · `bot.pause` · `runtime.status` · `runtime.stats` ·
`gold_shop.state` · `notify.test` · `notify.stats` · `bridge.shutdown`

`notify.test` 与 `notify.stats` 分别发一条测试消息和一次手动统计汇报，回包带 `mobile` /
`windows` / `message` 三个字段，逐渠道显示「未启用」「未填写地址」「已发送」或失败原因。
通知渠道全部默认关闭：`mobile_notify_enabled` 与 `windows_notify_enabled` 由用户手动开启；
引擎日志经 `ProtocolSink.on_line` 交给 `bridge/notifier.py`，按老版关键字规则识别严重错误、
运行报错与自动停止，带 25 秒节流和 90 秒同签名去重。`notify.stats` 复用 `runtime.stats` 的
现有字段。

`runtime.stats.tower` 是塔台卡片的只读快照：`state` 为 `on` / `off` / `unknown`，
`remaining_sec` 为四个活跃控制器中最短的剩余秒数（未知时为 `null`），
`active_slots` 为最近一次检测到的活跃控制器数（不是逐秒到期计数），
`detection_enabled` 表示周期检测是否启用。
`runtime.stats.dry_run` 是当前 controller 的实际只读观察状态；配置值刚改但尚未重启时为 `false`。
前端在脚本未运行、暂停或检测未启用时统一显示「未检测」；只有明确读到四行全零或
塔台图标关闭才显示「塔台未启动」，OCR 空、菜单失败、切机场过渡都不借用旧结论。

`config.apply` 的 `params.changes` 只带**改动过的那几个键**（不是全量），把值打到
**正在运行**的 bot 上；回包分四类，前端必须照实说，不许静默假装生效：

```json
{"applied": ["auto_delay_enabled"],
 "needs_restart": {"adb_path": "活 controller 在构造时冻结了 adb_path…"},
 "unknown_key": ["theme_mode"], "errors": {}, "running": true}
```

引擎未运行时返回 `{"deferred": [...], "running": false}` —— 不是错误，配置已写盘，
下次 `bot.start` 自然带上。键的分类与依据见 `docs/FUNCTIONAL_DIFF.md` §一·B。

开发者选项键：`developer_mode_enabled` 只由前端使用；`developer_rpc_diagnostics_enabled`
在保存/应用时立即接通桥级关键 RPC 诊断并返回 `applied`；`developer_dry_run_enabled`
归 `needs_restart`，下次启动映射到既有 `WOA_DRY_RUN`；`developer_cli_control_enabled`
打开后本实例把命令端口/token 写进发现文件供命令行接管（`applied`，见下节）。

## 命令行接管（tools/woa_cli.py）

`tools/woa_cli.py` 是给命令行和自动化用的遥控入口，不新增能力，只是把上表接到命令行上。
两条路：

- **无头桥**（`woa_cli.py start` / `boot`）：以 `WOA_HEADLESS=1` 拉起 `bridge.py`，不接界面、
  不读 stdin，日志落 `<数据目录>/logs/cli-<实例>-<时间>.log`。命令走 127.0.0.1 的一次性
  token socket，退出用 RPC `bridge.shutdown`（先优雅停 bot，再删状态文件退出）。
- **接管带界面的实例**：前端桥默认不写发现文件；只有开发者选项 `developer_cli_control_enabled`
  打开时才把 `port/token` 写进 `<数据目录>/bridge_state_<实例>.json`（权限仅当前用户）。
  CLI 读它连上去，和界面共用同一个桥。关闭开关立即刷新文件。

配套约束：
- 每条鉴权的命令连接只收到**自己 id 的响应**（`dispatch(req, reply=...)` 同帧回写）；
  stdout 那份照旧，前端不受影响。
- `bridge_<实例>.lock` 是单实例锁：同实例第二个桥启动即退出（退出码 3），不会两个引擎抢一台设备。
- 发现文件写的是端口和一次性 token，等同把该桥的控制权交给能读它的本机用户；
  进程退出或正常关闭时删除。陈旧文件（pid 已不在）由 CLI 按进程存活判定忽略。
- 登录会话外进程读用户目录的行为未做真机验收；本仓库对该功能只有离线用例
  `bridge/test_cli_control.py` 与本地沙箱无头起桥验证。

`config.save` 的 `params.data` 是**整份配置字典**，桥用临时文件 + `os.replace` + `fsync` 原子写，
落点 `%APPDATA%\Better_WOA\config{_N}.json`（2026-11-01 起独立，不再与 Tk 版共用一份；
老 `WOA_AutoBot` 里的 `config*.json` 与 `airports.json` 会**逐文件单向补**过来一次，
新目录里已存在的一份都不动，老目录只读）。
合并写（`merge:true` 只并脏键）的契约不变 —— 手改文件与多实例仍然会并发写同一份。

## 三条实测出来的硬约束

1. **绝不做「看起来像 JSON 就原样透传」的快速路径。** 引擎日志里一个 `{...}` 形状的行
   就能往协议流里注入任意帧。sink 里一律 `json.dumps`。
2. **`print()` 的两次 write 必须在线程内拼回整行再入队。** 否则 8 线程 2 万行每秒时
   只有 32.9% 的帧完整；拼行后 torn=0。
3. **响应不能像日志那样悄悄丢，而且"塞得下"不等于"送得到"。** 原来这一条写的是
   "队列满时响应退化为阻塞入队"，可真正的丢法发生在塞得下之后：帧和日志共用一条队列，
   而帧往往正是队列里最老的那条，被"丢最旧"第一个牺牲 —— 实测改造前三种灌法全丢，
   `send()` 却一律返回 True，调用方于是干等 25 s 超时，界面上一个字都不出。
   现在的规则：满队列时先挤掉一条最旧的**日志**腾位置，协议帧绝不主动丢弃；
   `dropped`（流水行）和 `dropped_frames`（响应）分开计数，并随 `runtime.stats`
   回给界面。验收见 `bridge/test_sink_priority.py`。

## 崩溃可见性

前端必须能区分「引擎死了」和「UI 卡了」，且要看到引擎的 traceback，不能只转圈。三条独立信号：

- `engine_error` / `engine_died` 通知（含 traceback）
- 进程退出码（**0 才是正常关闭**；这里踩过坑：`sys._exit` 不存在会抛异常变成退出码 1，
  正常关闭被误报成崩溃，已改 `os._exit`）
- 请求 25 s 超时

## 版本协商

所有 `result` 带 `"proto":"1.0"`，前端 `expectedProto` 不符就在日志里明说，不静默兼容。

---

# 字体排查记录（2026-10-03）

## 已确认为真的部分

- 源码文本干净：扫描全部 Dart / Python / markdown，繁体专用字与日文假名 **0 命中**。
- 日志面板原来只用 `Consolas`，而它**没有任何中文字形** —— 一行里拉丁走 Consolas、
  汉字各自回退，这是"各界面字体不统一"的实打实成因。现已挂上统一的 CJK 回退链，
  markdown 页也逐档指定，不再走它自己的默认回退。

## 被自己的实验否证的假设

原以为"部分字不像简体"是 DirectWrite 把中日共用汉字挑成了日文字形
（本机确实同时装了 `Noto Sans JP` / `Yu Gothic` / `MS Gothic`）。

做了 A/B：把 `cjkFallback` 强制改成只有 `Noto Sans JP` 单独构建一版，与
`Noto Sans SC` 版逐区域比灰度差，并做 ±3px 位移对齐消除截图抖动：

| 区域 | SC↔JP | SC↔改动前 | 改动前↔JP |
|---|---|---|---|
| 文字「运行时长」 | 0.861 | 3.084 | 3.138 |
| **边框对照（完全无文字）** | **1.673** | 2.346 | 1.327 |

对照组波动与"信号"同量级，且若字体真的不同 `SC↔JP` 应是最大项、实测却是最小项。

**结论：无法证明日文字形替代在这台机器上发生过，因此不能声称该问题已被修复。**
很可能一直按 zh-CN locale 回退到微软雅黑（正确的简体字形）。显式命名字体族仍然保留 ——
它消除了对回退顺序的依赖，属于结构上的改进，但**其视觉收益未经证实**。

## 未解

"部分字不像简体"的真实成因尚未定位。需要具体到是哪几个字。

---

# 字重与字阶：按 MD3 规范重做（2026-10-03）

## 规矩

调用点**不再出现裸 `fontSize` / `fontWeight`**，一律 `tx(context, (t) => t.<角色>)`
从字阶取档（`design.dart`）。规范里只有 400 与 500 两种字重，**没有 w600/bold**，
要强调就换更高的一档或用本来就是 500 的那几档（`titleMedium` / `titleSmall` / `label*`）。

`mdTextTheme()` 本身也校准过：之前 `titleLarge` 行高用了 1.45（应为 28/22=1.27），
`bodySmall` 字距 0.40、`labelMedium` 字距 0.50 是 M2 的数（应为 0.2 / 0.1）。

## 各处原来写死的值 → 归到哪一档

| 位置 | 原来 | 现在（MD3 角色） |
|---|---|---|
| 标题栏应用名 | w600 | `titleMedium` 16/500 |
| 「实验版」徽标 | 10px | `labelSmall` 11/500 |
| 配色名、状态栏 pid/job/协议/日志计数 | 12 / 11px | `labelMedium` / `labelSmall` |
| 卡片小标题（设备、本场统计、实时输出） | 12px | `bodySmall` 12/400 |
| 统计数字 | 15px w600 | `titleMedium` 16/500 |
| 配置项标签（59 个键） | 13px | `bodyMedium` 14/400 |
| 分组标题 | w600 | `titleMedium` 16/500 |
| 筛选 chip 文字 | 12px | `labelLarge` 14/500（chip 主题里定，调用点不再覆盖） |
| 日志面板 | 紧凑 11 / 常规 12.5，行高按 itemExtent 凑 | 统一 `bodySmall` 12/16，行距交给 `itemExtent` |
| 日志时间戳 | 比正文再小 1px | 与正文同档，只靠颜色退后 |
| 说明页 markdown（该页已于 2026-12-05 删除，见下方补注） | 13.5 / 24w600 / 19w600 / 16w600 / 12.5 | `bodyLarge` / `headlineSmall` / `titleLarge` / `titleMedium` / `bodyMedium` / `labelLarge` |

## 副作用（已知且接受）

- chip 文字从 12 回到规范的 14，机队/模块选择那一块整体变高。
- markdown 正文从 13.5 升到 `bodyLarge` 16，行高从 1.7 收到规范的 1.5，说明页变"密"了一点。
- 日志面板比原来更紧（12/16），一屏能看到的行数变多。

> 2026-12-05 补注：上面表格里「说明页 markdown」那一行与这条副作用说的是**已删除的旧「说明」页**
> （它用 `flutter_markdown` 渲染仓库根的 `assets/EXPERIMENT.md`）。那一页连同 `kShowAbout`
> 开关、`assets/EXPERIMENT.md` 和 `flutter_markdown` 依赖已一并移除，改成设置页里的「关于」
> 子页（版本 / 许可摘要 / 外链）。此处保留原文作为历史记录，字阶口径本身仍然有效。

