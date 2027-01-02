# Better_WOA

> **Better WOA** ——  *World of Airports* 的自动化助手：
> - 使用Flutter 桌面前端（Windows）+  Python 后端
> - 一个基于计算机视觉技术，意图让WOA变的更轻松的项目
> - 可以无人值守地处理航班合同、续塔台、收金币、按时间表轮转多机场……

<p align="center">
  <a href="LICENSE"><img alt="license" src="https://img.shields.io/github/license/fengfeng-qwq/Better_WOA"></a>
  <a href="https://github.com/fengfeng-qwq/Better_WOA/releases"><img alt="tag" src="https://img.shields.io/github/v/tag/fengfeng-qwq/Better_WOA?label=tag"></a>
  <a href="https://github.com/fengfeng-qwq/Better_WOA/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/fengfeng-qwq/Better_WOA/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows-blueviolet">
</p>

> [!WARNING]
> **项目仍在开发中**：部分功能可能不稳定、失效或随游戏更新而变化，不保证可用性与结果准确。
> 使用本工具即表示你已知悉并自行承担相关风险（包括但不限于账号处罚、数据丢失或其他损失），作者不对使用后果负责。
> 请遵守游戏服务条款；如游戏方提出异议，请立即停止使用。

## 📖 使用须知

这是一个**持续迭代**的项目，界面和行为都可能变化，遇到问题欢迎提 [Issue](https://github.com/fengfeng-qwq/Better_WOA/issues)。

- 本软件开源、免费。**请勿以任何形式倒卖或收费推广。**
- 游戏自动化存在账号风险，是否使用请自行判断；如游戏方提出异议，请立即停用。
- 本项目与游戏开发商无关，游戏及其素材版权归原厂商所有。

## ✨ 功能一览

- ✈️ **航班合同无人值守**：自动完成机位分配、地勤派遣、旅客/货机登机与起飞、领奖的整轮循环，支持不起飞模式与任务/航线相关选项。
- 🗼 **塔台自动续延**：按停机位槽位账估算到期时间自动续费；可在机场档按需开启，并支持超时贿赂选项。
- 🛫 **机场档**：每个机场可保存各自的一整套参数，自动识别并在多个机场间自动切换
- 🔄 **机场轮转**：按自定义时间表在多个机场间自动轮转
- 📂 **按类别处理**：喜爱/合约、机队、活动飞机、旅客、货机等类别可分别开关。
- 🧠 **智能识别**：文字与数字优先用 PP-OCRv4（ONNX） 识别；按钮和界面状态用图像模板定位。
- 🎯 **防检测**：点击带随机偏移、以画面帧判据替代固定 sleep、动画读完再点。
- 🛡️ **防卡死与前台检测**：游戏不在前台时自动暂停，回到游戏后自动恢复；异常卡住时有自愈路径。
- 🎨 **Material 3 界面**：全中文、五套种子色 × 深浅两套主题、快速设置抽屉、日志页按类型着色。
- 🪙 **自动领取金币**：自动用银币购买商店的 1 金币（每日刷新）与 10 金币（每周刷新）档；按游戏内刷新倒计时排程，确认弹窗核对数量与价格后再购买，银币不足时跳过对应档位。

## 📥 下载

- **公开测试版**：[v0.1.0-beta1](https://github.com/fengfeng-qwq/Better_WOA/releases/tag/v0.1.0-beta1)，提供 Windows x64 安装器与便携 ZIP。
- 安装器与可执行文件**未签名**，Windows 可能显示未知发布者或 SmartScreen 提示；下载后请用 Release 内的 `SHA256SUMS.txt` 校验。
- beta 1 暂未提交 Winget；包内不含 adb，见下方「环境要求」。

## 💻 环境要求

- Windows 10 或更高（x64）及[VC++ 2015-2022 运行库](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)。
- 一台能跑 *World of Airports* 的设备，推荐：**MuMu 模拟器** 或其他可开启 adb 调试的安卓真机/模拟器**强制要求 16：9**、最低 720p。
- 一份可用的 adb（四选一）：放到包的 `engine\adb_tools\` 下（MuMu 安装目录里就有一份）；
  放到 `%APPDATA%\Better_WOA\adb\adb.exe`；让 PATH 能直接敲到 `adb`；
  或在「设置 → 设备与方案 → ADB 路径」里指到某个 `adb.exe`。

## 🚀 快速上手

1. 启动模拟器/设备，把游戏开到机场界面。
2. 双击 `woa_better.exe`。
3. 在「设置」页选好设备ip与截图方案。
4. 在「总览」页点启动。之后就可以挂着了：切机场、续塔台、收金币都由脚本处理。

## 🛠️ 从源码运行

```powershell
# 一次性：建 venv 并装引擎依赖（9 个包钉死版本）
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r requirements.txt

# 前端
cd app
flutter pub get
flutter test                      # 前端用例
flutter build windows --release
.\build\windows\x64\runner\Release\woa_better.exe
```

OCR 模型不在仓库内，从 Hugging Face [`webnn/PP-OCRv4-ONNX`](https://huggingface.co/webnn/PP-OCRv4-ONNX)（apache-2.0）
下载 rec 模型与词表两份文件，放到默认模型目录，或用环境变量 `WOA_OCR_MODEL_DIR` 指过去；
没有模型时 ONNX 那条识别路整体停用，只剩模板兜底。

不装 Flutter 也能单独验桥与协议层：`python bridge/test_bridge.py`（期望退出码 0，末尾打印协议帧完整率与配置往返一致；2026-11-20 实测 11/11 帧、一致通过）。

命令行遥控（不开界面）：`python tools/woa_cli.py start` 拉起无头桥并挂机，`status` 看运行态，
`stop / pause / resume / close` 控制，`config get|set` 改配置，`rpc <method> '<json>'` 调任意方法，
`log --tail N` 看引擎日志。带界面的实例默认不接受接管，需在开发者选项打开「允许命令行接管」，
见 [docs/PROTOCOL.md](docs/PROTOCOL.md)「命令行接管」。

## 🏗️ 架构

```
Flutter 前端（app/，Material 3）
    │  JSON-RPC over stdio + 命令 socket（docs/PROTOCOL.md）
bridge/bridge.py（Python 桥，stdout 走协议 sink、配置原子写）
    │
engine/（无界面 Python 引擎：adb / nemu_ipc 截图 + 模板与 ONNX 识别 + 任务状态机）
```

- 前后双进程，引擎层由 GPL-3 上游副本导入后在本仓库继续开发；来源链、版本锚点与改动规模见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 📁 目录结构

```
app/        Flutter 前端（lib/pages 各页面、lib/protocol RPC 客户端、test/ 用例）
bridge/     bridge.py 桥、protocol_sink.py、离线用例 test_*.py
engine/     Python 引擎（core / adb 控制器 / 识别 / 图标模板）
docs/       PROTOCOL.md、FUNCTIONAL_DIFF.md（与 Tk 版功能对账）、FEASIBILITY.md（可行性存档）
packaging/  发布包内的《使用说明》
tools/      本机自检与测量脚本（nemu_ipc_probe、recalc_threshold 等）
.github/    CI（ci.yml）与打包（build-verify-package.yml）
```

## ❓ FAQ

- **日志报「未找到 adb」**：按「环境要求」三条出路任选一条补上即可；补好后无需重启安装，重开程序生效。
- **截图全黑或 nemu_ipc 未启用**：跑包内 `runtime\python.exe tools\nemu_ipc_probe.py`（源码环境直接 `python tools/nemu_ipc_probe.py`），把输出和生成的 `nemu_ipc_probe.bmp` 一起贴到 Issue。
- **启动后一直「自动暂停」**：前台检测发现游戏不在最前面时会暂停，把游戏窗口带到前台即自动恢复；全屏独占模式的游戏窗口盖住合成点击时同理。
- **版本号在哪看**：设置 → 关于 里的「版本 · 提交」一行；报障时请带上它。

## 🤝 贡献

- 提 Issue 请尽量附：版本号、设备类型（MuMu / GP  games / 真机）、相关日志片段。
- 改动会由 CI（`flutter analyze` + `flutter test` + 桥侧离线用例）把关；发布登记只增不改，见 [CHANGELOG.md](CHANGELOG.md)。
- 版本号的唯一来源是 `app/pubspec.yaml` 的 `version:`，打 tag 时流水线会校验两者一致。

## 📄 许可

GPL-3.0，见 [LICENSE](LICENSE)。`engine/` 下部分代码版权归原项目（Tk 版 WOA_AutoBot, GPL-3），
本仓库在其上继续开发并按同一许可发布；第三方组件清单见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
