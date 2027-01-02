# 与原 Tk 程序的功能对账（代码级审计，2026-10-03）

方法：逐条读 `gui_launcher.py` 的行为，与桥/前端实现对照；能无头验证的都跑了真进程。
标注：**已修** = 本次补齐；**差异** = 已知且有意保留；**缺失** = 还没做。

> **2026-11-14 起本文里的 `main_adb.py:行号` 全部过期**：`WoaBot` 的 224 个方法按职责搬进了
> `engine/mixins/*.py`（`main_adb.py` 只剩门面：`__init__` 的四段调用 + 用到 `__file__` 的
> 4 个方法）。找代码请按**方法名**搜 `engine/`，别照行号跳。桥侧源码闸已经改成按方法名定位
> （`bridge/engine_source.py`），所以这些闸不会因为代码搬家而失明。

## 一、启动流程（最重的一条，已修）

原程序 `start_bot()`（gui_launcher.py:5468）在 `bot.start()` 前做六步：

| 步骤 | Tk 版 | 桥原先 | 现在 |
|---|---|---|---|
| 设备非空校验 | `messagebox` 警告并返回 | 无 | **已修**：返回 `NO_DEVICE` |
| save_config | 调 | 无（UI 侧负责） | UI 防抖自动保存，见下 |
| 连公网 adb 目标 | `_connect_public_adb_targets` | 无 | **已修** `engine_glue.connect_public_targets` |
| MuMu 设备换自带 adb | `_try_use_mumu_adb_for_device` | 无 | **已修** `engine_glue.try_mumu_adb` |
| set_device | 调 | 有 | 有 |
| sync_all_configs_to_bot | 31 个 setter + 6 条钳制 | **完全没有** | **已修** `engine_glue.apply_config_to_bot` |

缺失 sync 的后果是**用户改的所有配置在引擎里都不生效**，bot 拿默认值跑。
修复后无头实测，引擎自己的 setter 日志打出来了：

```
>>> [配置] 自动领取地勤: 已开启
>>> [配置] 错误频繁自动重启游戏: 已开启（5 分钟内 10 次）
```

（`5 分钟内 10 次` 即 `error_restart_threshold/window` 钳制后的值，证明配置真的灌进去了。）

## 一·B、运行中改配置（本次修复的 bug）

**症状**：bot 跑着的时候，在设置页关掉「塔台自动续延」没有任何作用，必须
停止 → 再启动才生效。

**根因**：`apply_config_to_bot()` 只有一个调用点——`bridge.py` 的 `m_bot_start`。
`METHODS` 表里的 `config.load` / `config.save` 只读写 JSON 文件，
**没有任何一条路径能把改动送到正在运行的引擎对象上**。Tk 版不会有这个问题，
因为它的设置页和 bot 在同一进程、读写同一份 Tk 变量。

**修法**：新增 RPC `config.apply`（只打改动过的键），前端 `setField` 的防抖落盘后，
若 `engine.state.running` 就跟着调一次。关键约束是**不许静默假装生效**，
所以返回体分四类：

| 分类 | 含义 | 前端表现 |
|---|---|---|
| `applied` | 已打到活对象 | 不弹条——引擎自己会打 `>>> [配置] …`，那才是真凭据 |
| `needs_restart` | 键有效，但运行中改了不生效 | toast「要下次启动引擎才生效」 |
| `unknown_key` | 引擎压根不读这个键 | toast「引擎不读这些，只写进配置」 |
| `error:Type:msg` | setter 抛了 | toast「应用失败」 |

未运行时（`bot is None or not bot.running`）返回 `{deferred, running:false}`，
不报错——配置已经写盘，下次 start 自然带上。

### 逐键审计（59 个键，不靠"全部 setter 调一遍"蒙）

先说清楚为什么不采用"运行时把所有 setter 都调一次"这种省事做法：那等于假设每个 setter
都线程安全，而这条假设错了就是让用户的挂机在半夜炸掉。审计逐个读了
`main_adb.py` 里 `WoaBot` 的实现。**`class WoaBot:` 没有基类**，运行时生效的就是
`main_adb.py` 里那一份。仓库里曾有一份 `bot/config.py` 的 `ConfigMixin` 死拷贝，
两份行为不完全一样、只看 Mixin 会得出错误结论——那份从不被执行，已于 2026-11-01 连同
`engine/bot/` 整包删除（`bot/tower.py` 里那份塔台 `recognize_number` 同样是不执行的死码）。

判定为可运行时应用的依据（31 个 setter 全部符合）：
- 不持锁、不起线程、不 join 线程；
- 新值与旧值相同一律 early-return，所以重复调用安全；
- 碰 `self.adb` 的都写成 `if self.adb:`，没连上时是 no-op 而不是炸；
- 排程类（`set_auto_delay_enabled` / `set_no_takeoff_*` / `set_category_processing`）
  本来就会重置 deadline 或 `_next_*_time`，是照"运行时可调用"写的。

`RUNTIME_KEYS` 共 30 个行为类键（`test_apply.py` 断言 35 个行为类键全部有归属）。
成对的键（`slide_min/max`、`click/swipe_jitter`、`error_restart` 三件套）单独改一个时，
另一端从**合并后的配置**取，避免把另一半打回默认值。

`NEEDS_RESTART` 三条，每条都有具体行号支撑：

| 键 | 证据 |
|---|---|
| `adb_path` | `adb_controller.py:226` 在构造时把全局抄进实例 `self.adb_path`，跑循环的四处调用（`:529/:940/:1315/:1611`）用的都是这个冻结值；`set_custom_adb_path` 只动全局，活对象看不见 |
| `public_adb_targets` | 全仓唯一调用点是 `bridge.py:296`，在 `m_bot_start` 里；运行中没有重连入口 |
| `mumu_path` | `nemu_ipc.py:393` 把 DLL 句柄缓存进 `self._lib`，而路径解析 `find_folder_and_id()` 只在 `if self._lib is None` 分支里调用。`set_mumu_path` 能把新路径透到 `self.adb`（`main_adb.py:1810`），但透过去也不会重新解析 |

`last_manual_adb_target` **不放这里**。它是真键（`gui_launcher.py:4603/4608` 存手动 IP 历史），
但只有 Tk 那个输入框读它，引擎从不读；标成 needs_restart 等于许诺"重启就生效"，
那是假的，所以让它落 `unknown_key`（`test_apply.py` 第 2 节钉住这条）。

**引擎零改动**这个前提保住了：上面没有一行改动 `engine/`，
`set_auto_delay_enabled`（`main_adb.py:1661`）本来就是照运行时可调写的。

### 顺带清掉的假键

`no_takeoff_logout_min/max` 是我先前自己发明的键。原程序把它们当遗留键主动 pop 掉
（`gui_launcher.py:5187-5188`），设置页里也没有它们。从 `design.dart` 和
`RUNTIME_KEYS` 一起删除；`test_apply.py` 与 `design_test.dart` 现在会盯住这类漂移。

### 实测（真机 127.0.0.1:16384，运行中的 bot）

`tools/verify_config_apply_rpc.py`，走的是和生产前端同一条通道
（127.0.0.1 一次性 token 指令 socket），顺序也照前端：先 `config.save` 再 `config.apply`。
日志 `tmp/ca_rpc_engine_1004_215740.log`（工作区临时目录）。10 项判据全过：

| 时刻 | 动作 | 引擎侧证据 |
|---|---|---|
| 21:57:41 | start | `每 30 分钟延长 30 分钟` + `下一次续延排在 30 分钟后` |
| 21:59:14 | 运行中 units 3→6 | `每 60 分钟延长 60 分钟` + **`下一次续延排在 60 分钟后`** |
| 21:59:16 | 运行中关开关 | **`>>> [配置] 塔台自动续延: 已关闭`** |
| 21:59:1x | 关着再改 units=9 | 间隔打成 `90`，但**不再出现**`下一次续延排在` |
| 21:59:22 | 再打开 | `>>> [配置] 塔台自动续延: 已开启` |
| 21:59:24 | units 回到 3 | `下一次续延排在 30 分钟后`（排程恢复） |

第三条那对（关着改档只打间隔、不重排程）是关键：它证明开关改变的是**调度器的活状态**
（`_tower_delay_deadline`），不只是存了个 bool。`main_adb.py:1716` 那行排在
`if self.enable_auto_delay and not self._tower_disabled` 里面，所以"关着却不出现"
是有判别力的观测，而不是"本来就没动静"。

一开始版本用"关掉以后观察 180s 没有排程行"当证据，是**错的**：那一轮 bot 因为
`⏸️ [前台检测] 前台应用为 com.android.vending，不是游戏，已自动暂停` 而 paused，
开着的时候也是 0 行，基线本来就是空的 —— 那会是个假阳性。判据因此换成上面的成对判别。

needs_restart / unknown_key 也各测了一遍：`adb_path` 返回 needs_restart 并带上理由，
`config.json` 里值确实写进去了（也照样还原）；`theme_mode` 落 unknown_key。
两轮各 11 次覆盖写之后 config.json 仍是 56 键、原值全部还原。

### 界面点击那一半为什么还缺

真点击验收（`tools/verify_config_apply.py`）这一轮**没能做**：本机只有一个显示器
（1536x864），而 `eurotrucks2.exe` 开着 1920x1080 的无边框全屏窗口，把测试窗口每一个
像素都盖住了。`safe_click.ps1` 的守卫（`WindowFromPoint` 必须命中自己进程）于是对
13 次点击全部 ABORT，`config.json` 一个字节都没被改动 —— 守卫生效，不是功能失败。
抬自己窗口到普通 Z 序最前实测压不过独占全屏（`RAISED ... topmost_bit=False` 之后裸点
仍 `hitpid=32524`）；不去动用户的游戏窗口，也不给任何窗口加 `-topmost`。
所以前端那一半改用 `app/test/config_apply_flow_test.dart`（8 项）对假引擎回包证 wiring
与文案，桌面空出来之后再补真点击。

## 二、设备扫描（已修）

Tk：`_scan_devices_with_public_targets` = 先连 `public_adb_targets`，再 `AdbController.scan_devices`。
桥原先只 `adbutils.device_list()`，**漏了公网目标和 MuMu 端口发现**。现已走同一顺序。

## 三、日志行为（已修）

Tk `redirector.write`（gui_launcher.py:577）有两条过滤：丢弃 `-> 执行动作:` 行；
5 秒内连续相同消息第 6 条起折叠成「... (后续重复消息已折叠)」。前端原先全显示，现已对齐。

**差异（有意）**：Tk 的显示上限 1200 行并裁剪；前端环形缓冲 5000。
Tk 的 `see("end")` 节流、`w.index` 每 8 批一次等是 Tk 的性能补丁，Flutter 虚拟化列表不需要。

**本次新增：写盘 tee 的摘要降噪**（`bridge/log_digest.py`）。上面那些对齐只解决了
"界面不刷屏"，没解决"通宵日志没法回看"：实测一轮 13,163 行里只有约 960 行是关键事件。
只在**文件那一路**减 —— stdout / 界面通知流一行都不少（`test_digest.py` 第 4 节直接断言
`stdout 80 == 输入 80`），因为流水行是"循环确实在干活"的唯一证据，所以折成计数而不是丢弃。
分类与计数器的模式全部从真实通宵日志里数出来，不是猜的。`WOA_LOG_RAW=1` 可整份还原。

顺带修掉一个**先前就存在**的写线程 bug：`_pump` 攒批时用
`self._q.get_nowait()` 无差别塞进 batch，把 `self._stop` 哨兵也当日志项，
`for kind, body in batch` 当场 `TypeError` 把写线程炸掉 —— 也就是 `close()` 注释里
承诺的"join 以免尾部日志被截断"其实没兑现。它只在进程退出瞬间发作，
协议完整性测试看不到，是接线测试把它逼出来的。

**面板侧新增：日志可以选择并复制**（`LogView`）。整块列表包在 `SelectionArea` 里，
拖选 + Ctrl+C / 右键复制；行是 `Text.rich`（时间戳一个 span、正文一个 span），
所以选中色走 `DefaultSelectionStyle` 而不是往全局 `logStyle` 里塞主题色。
另外工具栏加了「复制全部」：`ListView` 是懒建的，拖选**只够得到已经渲染进缓存的那几行**，
要整份 5000 行必须走 `Clipboard.setData`。抄出去的格式和面板上看到的完全一致
（共用 `_LogViewState.stamp`），否则粘给别人就认不出来了。
验收在 `test/log_selection_test.dart`：一条真拖鼠标按下-移动-抬起再触发复制意图，断言
剪贴板里就是那一行且不含下一行；另一条断言复制全部的三行与行首时间戳格式。

## 四、配置保存时机（已修）

Tk 在约 17 个事件上自动 `save_config()`（gui_launcher.py:2237/2564/2674/…），不是靠保存按钮。
前端原先只有按钮，现已在 `setField` 上做 800ms 防抖自动保存（滑块连续触发不会刷屏写盘）。

**差异（有意）**：Tk 的 `_bg_write` 直接 `open(path,'wb')` 覆盖、无锁；桥用临时文件 + `os.replace` + `fsync`。
Tk 注释里提到的 `config.json.lock` 实际从未被创建（只有 `instance_*.lock` 和 `woa_stats.csv.lock` 是真的）。

## 五、重复日志路径（已修）

引擎的 `log()` 先 `print` 再调 `log_callback`（main_adb.py:1866-1873）。
`print` 已经走 sink 变成 log 通知，桥原先在 `log_callback` 里又发一条 `state` 通知，
等于**每行日志双倍流量**。现已让 `_log_bridge` 什么都不做。

## 六、仍然缺失（未做，列出来不装看不见）

| 功能 | Tk 位置 | 说明 |
|---|---|---|
| 统计图表 UI | `_open_stats_chart` | CSV 本身**有**（写它的是引擎，见 §9.1 —— 本文件旧结论"GUI 侧写的"已更正），但没有图表入口 |
| 定时统计汇报与金币提醒 | `_do_bg_tick` + `_on_bg_tick_done` | 异常提醒已落到 `bridge/notifier.py`；周期汇报与金币提醒未启用，「通知」页只提供「立即发送统计汇报」手动按钮 |
| 配置导出/导入 bundle | `_export_config_bundle` | 多实例打包成单文件的功能没有 |
| 首次启动帮助/公告 | `_auto_show_help_on_first_launch` | 没有 |
| 跟随系统主题 | `_watch_system_theme`（30s 轮询） | 前端只有手动开关 |
| 多实例选择 | `INSTANCE_ID` / `MAX_INSTANCES` / `instance_*.lock` | 桥支持 `WOA_INSTANCE` 环境变量，但 UI 没有启动时选实例的入口 |
| 崩溃模态框 | `handle_exception` | 有意不同：两进程模型下改成日志 + 状态栏 + traceback 可见，见 PROTOCOL.md |
| 迷你窗 / 托盘 | `var_mini_top` 等 | 按你的决定不做 |

## 七、有意不同（设计决策，不是漏做）

- 窗口：Tk 用 ttkbootstrap 的 OS 窗口；Flutter 无边框自绘标题栏。已知代价是 OS 级 z 序/模态语义，
  你已接受单窗口 + 应用内模态。
- 崩溃可见性：Tk 弹模态框；Flutter 必须区分「引擎死了」和「UI 卡了」，走 `engine_error` /
  `engine_died` / 退出码 / 25s 超时四路信号。
- 日志着色规则逐条复刻 `gui_launcher.py:616-631`，包括终端底色不随浅色主题翻白。

## 八、真机实测状态

MuMu12 实例（index 0）本次已由 `MuMuManager.exe control --vmindex 0 launch` 启动，
adb 侧 `127.0.0.1:16384` 在线。已实测：

- 启动流程六步、配置灌进引擎（`bot.start` 回包 `applied:{delay_units:3,
  anti_stuck_threshold:6, route_back_minutes:5, error_restart:[10,5]}`）；
- 运行中改配置见 §一·B；
- `runtime.status` 运行中读数（`{running:true, paused:true, device:...}`）；
- 停止（`bot.stop` → `running:false`）。

仍未实测：公网 adb 目标（`public_adb_targets` 本机为空）、MuMu adb 自动切换的实际效果
（本轮回包 `mumu_adb:null`，因为设备序列号已是 16384 且 config 里 `adb_path` 指向
一个已不存在的打包目录 —— 该路径分支没被触发，不能当作"验证过")。

统计 CSV 的写入路径本轮**纠正了本文件的旧结论**：`_add_stats_to_csv_date` 其实在引擎侧
（`main_adb.py:2210`），不是 GUI 侧。详见 §六 那一条的更正与 §九。

## 九、通宵日志的两件事（2026-10-04 复查）

### 9.1 stats.csv 一夜没动：不是丢数据，是写入时机 + 收尾没走 stop()

原先记在 §六 的"CSV 是 GUI 侧写的，Flutter 跑的时候不产 CSV"**是错的**：
写 CSV 的是引擎（`main_adb.py:2210`），而且实测有产 ——
`engine/woa_stats.csv` 里有 `2026-10-03` 和 `2026-10-04` 两行。

真正的原因是 `_save_stats_to_csv` 的设计：它只在**停止时**落一次盘
（`_stats_flushed` 去重），外加跨 0 点时落**前一天**（`main_adb.py:2406`）。
所以"一夜没动"是预期行为 —— 前提是这一夜结束时走了 `bot.stop()`。
`engine/woa_stats.csv` 的 mtime 停在 03:51，正是那一轮收尾的
`safe_click(close)` 被守卫 ABORT、前端不是干净退出的结果。
这条挂在 §9.3 的收尾修复上。

### 9.2 离场一夜只成 4 次：定性为**原程序本来就有**的行为，不是迁移引进的

13,163 行里「>>> [任务] 处理离场」895 次，`✅ 离场动作执行完毕` **只有 4 次**；
`⚠️ 离场任务扫描超时` 324 次、`🛑 人力不足(缺N)，跳过本架尝试` 284 次、`验证失败` 102 次。
作为参照，Tk 时代同一份 CSV 里 9 月的 depart 是每天 39～185。差距是真的。

排除"迁移引进"的三条证据：

1. **配置确实送到了引擎** —— 那份日志里 `>>> [配置]` 有 24 行（两套各 12 行），
   含 `塔台自动续延: 每 30 分钟延长 30 分钟`。
2. **不是"扫描窗被我的默认值弄短了"** —— `handle_takeoff_task` 的
   `scan_timeout = 1.5 if sm in ('nemu_ipc','uiautomator2') else 5.0` 在
   原仓 `main_adb.py:4016` 和本仓 `engine/main_adb.py:4016` **逐字相同**（行号都一样，
   "引擎零改动"到这里是行号级证据）。日志显示 03:51:31 就发生了
   `截图方案已切换: uiautomator2 -> adb（原因: uiautomator2 截图失败）`，
   所以整夜用的是**更宽的 5.0 秒**，窗口没有被拖短。
3. **Tk 在同一个 config 下会走一模一样的路** —— `gui_launcher.py:5695` 读的是
   `self.config.get("screenshot_method", "nemu_ipc")`，而 config.json 是和 Tk 版
   **共用**的那一份，里面写的是 `uiautomator2`。换成 Tk 启动同样是 uiautomator2 失败、
   同样回退 adb。

那 4/895 到底卡在哪：实测了这台模拟器上四种截图方案的单帧耗时
（`tools/measure_shot_latency.py`，同一设备 127.0.0.1:16384）：

| 方案 | 单帧均值 | 窗口 | 一次离场扫描能看几眼 |
|---|---|---|---|
| **nemu_ipc** | **113 ms** | 1.5s | **13.3** |
| uiautomator2 | 293 ms | 1.5s | 5.1 |
| adb（通宵实际在用） | 395 ms | 5.0s | 5.1 |
| droidcast_raw | 681 ms | 5.0s | 7.3 |

关键在于**能不能撞上那个一闪即逝的动作按钮，取决于帧数而不是窗口秒数**：
整夜跑的 adb 路径每 5 秒只够看 5～6 眼，而 nemu_ipc 在这台模拟器上是**可用的**
（实测加载 DLL 成功、自动识别出 rgba 像素格式），能看 13 眼，多 2.6 倍机会。

所以最可能的病因是**截图方案的选择**，不是桥的迁移。可动的旋钮只有一个：
把设置里的「截图方案」从 `uiautomator2` 改成 `nemu_ipc`。
这改的是与 Tk 版共用的 config.json，属于用户的环境决定，**没有替他改**。
`284 次人力不足` 那部分是游戏侧资源状态，不是缺陷。

仍未证伪的另一半：`droidcast_raw` 单帧 681ms 里 `[173..3158]` 抖动极大，
`nemu_ipc` 也有 `[11..569]` 的长尾 —— 帧时抖动本身可能就是漏检的原因。
要定这条得在同一份配置下分别钉两种方案跑够样本数，尚未做。

### 9.3 收尾点击"先置前 + 失败重试 + 报警"（两处都做了）

`tools/verify_config_apply.py`：`raise_own()`（`ShowWindow(SW_RESTORE)` +
`BringWindowToTop` + `SetWindowPos(HWND_TOP, NOMOVE|NOSIZE|NOACTIVATION)`，
**刻意不用 HWND_TOPMOST**）+ 每次 ABORT 后抬窗重试 3 次 + 仍有失败就把整轮判为作废
（返回码 4）而不是把"根本没点到"报成"功能没生效"。

`tools/overnight_ui_test.py` 同步了同一份 `raise_own`（导入共用，不复制），并且：
- 收尾的「停止」「关闭」失败会写 `alarm.txt` 并让退出码变 5，不再只记一行就继续；
- 收尾后用 **stats.csv 的 mtime 是否前进**客观校验"stop 真的执行了"——
  这条正是 §9.1 那个误读的解毒剂；
- 重启路径上若旧实例关不掉就**不重开**（`continue`），避免叠出上一轮污染 15 次测量的
  那种僵尸实例。

实测这轮的守卫行为：13 次点击全部 ABORT（`hitpid=32524` 是 `eurotrucks2.exe`），
`config.json` 一字节未改，收尾自己起的实例零残留 —— ABORT 是守卫生效，
不是被测功能失败；两者在报告里被明确分成两件事。


## 十、「运行中改配置点了没反应」定案（2026-10-05）

结论：**响应帧被日志洪水挤掉了**。桥的 `respond()` 返回 True（它以为自己已经回过包），
Dart 那边 `request()` 干等 25 s 拿到 null，于是界面既没有 note 也没有 toast ——
落在窗口里就是"开关点了没反应"。只有引擎真跑起来才发作，因为要够多流水行才顶得满队列。

### 机制
`ProtocolSink._enqueue` 的满队列策略是"丢最旧"，而日志行和已编码的协议帧共用同一条队列。
RPC 响应几乎总是队列里**最老**的那条，于是第一个被牺牲。`send()` 本来有一手"阻塞 put
最多 2 s"，但那是给"塞不下"准备的，救不了"塞得下、随后被挤掉"——实测 `send_ok=true`
而帧再也不出现。

### 复现与改造（`bridge/test_sink_priority.py`，不需要设备）

| 用例 | 改造前（HEAD） | 改造后 |
|---|---|---|
| 帧先入队，随后被日志洪水挤 | FAIL：send_ok=true，帧不见 | PASS |
| 队列顶满时发响应 | FAIL：帧不见 | PASS |
| 日志照旧可丢、写端不被憋停 | FAIL：send_ok=false | PASS：墙钟 0.012 s，丢 2881 行流水，帧 0 丢失 |

同一套断言在两个版本上各跑一遍（临时把 `protocol_sink.py` 换回 HEAD 版），这才是"改造
生效"而不是"测试写歪了"。改后的规则：满队列时 `_make_room()` 只丢最旧的**日志**，
协议帧原样留在队列里；`dropped`（流水行）和 `dropped_frames`（响应）分成两个计数，
并随 `runtime.stats` 一起回给界面（每秒轮一次），于是"丢了什么"第一次能在现场看到，
不用事后猜。

### 同一轮排查顺出来的三个真 bug
1. `EngineClient.stop()` 对订阅过读端的 Socket 调 `close()` →
   `Bad state: StreamSink is bound to a stream`；异常一抛，后面的 `_proc.kill()` 被跳过
   —— 关窗口这条路上会留下桥进程。改成 `destroy()`。
2. `_onEngineGone()` 往已经 dispose 的状态控制器 add，同样 Bad state（收尾噪音）。
   统一走 `_emitState()`：控制器关了就跳过，生死判定本身照做。
3. `engine_integration_test.dart` 只要检测到模拟器在线就自己 `bot.start`，
   这轮和你的实机测试撞成两个 bot 打同一块画面（活了约 5 s，teardown 发了 bot.stop）。
   现在必须显式 `WOA_LIVE_TEST=1` 才跑。

### 顺带量到的一件慢事：开机那次 `device.scan` 会占住桥
夜跑实测：03:14:57 桥就绪，`boot()` 里的 `device.scan` 一直到 **03:21:52** 才回来
（约 7 分钟），期间界面上任何请求都排在它后面 —— 因为桥是单线程按序处理的。
`scan_devices` 会对 ~20 个候选端口逐个 `adb connect`（每个上限 8 秒），这台机器上
还挂着一台网络 adb 手机（`24129PN74C`），所以更慢。
这解释了"刚开界面点了没反应"的另一半：那会儿不是没收到点击，是请求还在排队，
而旧构建的回包又会被挤掉，两件事叠在一起就完全看不出来。
`--autostart=1` 因此只是"扫到才启动"，不是"立刻启动"；实测探针实例在扫不到设备时
会老实说「自启动放弃：没扫到设备，不猜序列号」。

### 为什么原先两套全绿的测试盖不到
`config_apply_flow_test.dart`（假引擎）证的是"前端该发就会发"，
`tools/verify_config_apply_rpc.py` 证的是"桥和引擎收到会办"，中间那段"回包能不能活着
回来"没人管。补了两个不需要设备的：`test/config_apply_rpc_test.dart`（Dart 侧真发一次
`config.apply`，看回包与耗时，实测 2–3 ms）和 `test/rpc_flush_sandbox_test.dart`
（把桥的配置文件指到临时副本，完整走"改键→防抖→save→apply"；跑前跑后各算一次
sha256，断言你真在用的那份 config.json 一字节未动）。

## 十一、2026-10-06 的三处：写回、暂停边界、领奖

### 11.1 `config.save` 改成按脏键合并（三方共用一份文件才会出这事）
`%APPDATA%\WOA_AutoBot\config.json` 由 Tk 前端、这个 Flutter 前端、手改文件三方共用，
而 `saveConfig()` 原先把内存里**整份** map 发过去，语义是"用我的快照替全世界保存"。
（上面是 2026-10-06 的现场。**2026-11-01 起本产品的配置独立到 `%APPDATA%\Better_WOA`**，
三方共用只剩"手改文件 + 多实例"两方，合并写的契约照旧；见 `docs/PROTOCOL.md` 的 `config.save`。）
实测两次后果：一个 03:14 起的实例揣着 `modules.scanner=False`，03:52 有人把它改成
True 之后，该实例某次保存又把 False 盖回去 —— `scan_and_process` 因此直接短路且一行
日志不打，界面表现就是"点了启动但完全没动作"；同一机制把 `thinking_mode` 从 int
改回了字符串 `'0'`（Tk 侧读到就 TypeError）。

现在的契约：Dart 侧对 `_loaded` 快照做**递归一层的 diff**，只下发脏键（子映射只下发
被勾动的那个子键），并带 `merge:true`；桥按同样的深度合并回去，`modules` 里没点名的
兄弟键保持盘上原值。不带 `merge` 时保留整份覆盖语义，且原来的 `SHRINK_GUARD` 照旧。
写成功才推进基线，失败时改动仍然脏着、下次保存还会带上。

凭据：`bridge/test_config_merge.py` 13 条（含"旧实例不得回滚别人改动"和嵌套子键那条），
`app/test/config_merge_test.dart` 6 条。A/B 两边都做了 —— 桥侧用不带 merge 的旧路径跑
同一场景，`thinking_mode` 确实从 2 被盖回 1、别人新增的键直接消失；Dart 侧把
`main.dart` 换回旧版后 6 条里 4 条 FAIL。

### 11.2 暂停要在架次边界生效
`scan_and_process` 末尾的执行循环没有自查 `paused`（暂停检查只在 `_do_main_loop` 顶部），
而人力不足短缺模式下 `handle_stand_task` 走的是「`stand_skip_index += 1`；`return False`」
逐架跳过 —— 于是按了暂停它还要把那一列十几架全走完才停手。Doing 那条循环早就有这句
自查，这是补齐漏掉的通用分支。`bridge/test_pause_boundary.py` 用真 `WoaBot.__init__`
（不连设备）驱动：暂停时 0 架、未暂停时 12 架全执行（正对照）、走到第 3 架才暂停就停在
第 3 架；把守卫拿掉后两条暂停用例各跑到 12 架 FAIL。

### 11.3 领奖两步要串起来
`handle_takeoff_task` 阶段0 只扫 `REGION_REWARD_RECOVERY`（中央结算弹窗），阶段1 又以
"奖励键已在上方扫过"为由跳过奖励键。拿用户真截图量过分数：左下面板那张「领取奖励」
在中央区 **0.456**、在底部动作区 **0.974** —— 也就是它谁都不点，只能等 anti_stuck 的
紧急全屏搜索兜底，中间是十几轮"扫描超时 + close_window"。现在阶段0 两处 ROI 都扫，
命中后立刻走"点第一张 → 轮询第二张确认页"，`_periodic_15s_check` 的周期兜底原样保留。
`bridge/test_reward_flow.py`（真截图 + 真 cv2 匹配，截图落到 `bridge/fixtures/`）：
第一下 (188,818) 落在底部 ROI，**0.02 s** 后第二下 (586,569) 落在中央确认页；
A/B 反例把第二个 ROI 换回中央区同一矩形后零点击、5.0 s 超时走人。

## 十二、超出 Tk 原程序的功能（2026-10-05 ~ 10-25 对账回写）

§六 列的是"Tk 有而我们没有"；这一节列反方向：**Tk 没有、我们做了**的东西，
免得对账只看得见欠账。证据一律给提交与测试数字，真机数字注明口径。

| 功能 | Tk 对应物 | 证据 |
|---|---|---|
| 机场识别 + 识别后自动切档 | 无（Tk 单配置跑到底） | `25043e5`、`29f1620`；真机一次 INN→BRI 27.1 s（NOW.md T8 行） |
| 机场配置档（17 键白名单、`airports.json` 唯一真源、编辑当前档即时打活对象） | 无 | beta 步 1–4：`43fb065`、`d520f98`、`c9adb28`、`df21b93`；活引擎三点未验（NOW.md 阻塞 3） |
| 轮转计划表 + 轮转独立页（左计划右配置、拖排序、时间轴） | 无 | `16f5a50`、`a923799`、`6d472cc`、`a0418b9`；`rotation_page_test` 等 14/14 |
| ONNX 双跑对账 + 失败裁片治理（含 `_ctx` 上下文裁片、灰区采样） | 无 | 阶段 A–D 提交串 `57ca9e5`…`731d580`、OCR-2 `0ac4260`/`c9adb28` |
| 地勤读数判定器（高置信 ONNX > 模板 > 低置信 ONNX） | 无 | OCR-3 `b8c341d`、OCR-4 `82e7cf8`、OCR-5 `3f5c191`；金标 150 张上 150/150 |
| 命令通道超时重连（UI 两次超时销毁旧连接重连；桥鉴权后保持监听） | 无（Tk 单进程无此通道） | `b0363dc`、`784a6b8`；`bridge/test_cmd_reconnect.py`、`app/test/cmd_reconnect_test.dart` |
| 设置页拆分 + MD3 令牌化 + 日志单色 | Tk 是一整页 ttk 控件 | `73276c0`、`8c4e217`、`c59e1d2`；Flutter 129/129（2026-10-25 本会话实跑） |
| 配置页机场选项卡决定整页作用域（DEFER #2 收口） | 无 | `d48e02f`；`profile_scope_test` 5 条 + `airport_profile_test` 15/15；真机截图 `tmp/ui_40_scope_tabs.png` |

真机口径补充（2026-10-25 本会话）：OCR-5 修复后双跑 **1380 次、失败率 0.1%**
（03:39–04:16 段，`tmp/sample_1011.log`）；修复前同口径是 98%（三位数总人数
`49/103` 被影子解析器拒收）。判定器 on 模式 500+ 次会改 0；10-24 的 11 次改判
经上下文裁片肉眼复核**全部改对**（真值 45/75、64/75、50/75）。
