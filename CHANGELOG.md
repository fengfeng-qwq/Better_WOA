# 更新日志

只记**发布**这一层：每个 tag 放出去了什么。实现过程、验证细节、踩坑经过不写在这里
（那些看 `git log` 与仓库外的 `docs/history/`）。

规矩：

- 最新版本在最上面；**已发布的条目只增不改**，写错了就在下一版更正并说明。
- 版本号的唯一来源是 `app/pubspec.yaml` 的 `version:`。打 tag 时 CI 会比对
  tag 的数字部分（`v1.7.0-beta1` → `1.7.0`）与 pubspec，不一致当场失败。
- 发版方式：把版本改进 `pubspec.yaml`、在本文件顶部加一段、提交、打 tag 推送，
  `build-verify-package.yml` 会自动出 Windows 验证包。

## 0.1.0-beta1（2027-01-01）

切到 0.1.0 版本线后的首个公开测试版，提供 Windows x64 安装器与便携 ZIP。

### Added

- 命令行遥控：无头桥、发现文件、单实例锁与 `woa_cli`（`start / status / stop / pause / resume / close / rpc / config / log`）。
- 适配 World of Airports 3.9.0 界面改版：机场三字码位置、底部 dock 位置与地勤数字位置，均保留旧版位置回退。

### Changed

- 地勤与花费读数默认以 ONNX OCR 为主：高置信直接采用，低置信回退模板阶梯；仍可用环境变量 `WOA_STAFF_DECIDER` / `WOA_COST_DECIDER` 退回。
- 金币购买验收失败时按游戏内冷却校准下次检查，日志保留金币里程碑。
- 非开发者模式下隐藏 OCR 双跑对账汇总日志。

### Known limitations

- 这是公开测试版，不代表稳定版质量。
- 安装器与可执行文件未签名，Windows 可能显示未知发布者或 SmartScreen 提示。
- 没有自动更新器，需要手动下载新版。
- 不同游戏版本与模拟器/设备组合的适配程度不一，尚未逐一验证；如遇问题请附版本号与日志提交 Issue。
- 本版暂不提交 Winget。

## 1.0.0-beta2（2026-12-06）

首个公开测试版，提供 Windows x64 安装器与便携 ZIP。

### Added

- 每用户安装器：默认安装到 `%LOCALAPPDATA%\Programs\Better_WOA`，无需管理员权限。
- 用户级 adb 目录：`%APPDATA%\Better_WOA\adb\adb.exe`，升级与卸载时保留。
- 公开发布资产提供 SHA-256 与两份发布元数据，便于校验和排查版本。

### Changed

- 界面按 Material 3 Expressive 重新整理，设置、关于、机场档与轮转页面统一交互口径。
- 应用内版本显示与下载资产名现在包含 beta 序号，能区分 beta 1 与 beta 2。

### Known limitations

- 这是测试版，不代表稳定版质量；没有自动更新器，需要手动下载新版。
- 安装器与可执行文件未签名，Windows 可能显示未知发布者或 SmartScreen 提示。
- 当前确认环境为 MuMu 6.8.8.0 + World of Airports 3.7.3；其他组合尚未逐一验证。
- beta 2 暂不提交 Winget。

## 1.0.0-beta1（2026-11-06）

新起一条版本号线：本项目不跟 Tk 版的 `1.6.0` 走，从 `1.0.0` 自己数。
`app/pubspec.yaml` 的 `version: 1.0.0+1` 就是包内 exe 的文件版本；tag 是 `v1.0.0-beta1`，
两者的数字部分由打包流水线的第一步对上。

### Added

- `ci.yml`：每次 push 到 main 与每个 PR 跑 `flutter analyze --no-fatal-infos`、`flutter test`、
  桥侧 48 个离线用例逐脚本跑。
- `CHANGELOG.md`（本文件）：发布登记的唯一去处。
- 引擎在既没有自带 `engine/adb_tools/` 也没有系统 `adb` 时，构造设备控制器即报一行
  「未找到 adb」，不再等到设备操作一条条失败才看出头绪。
- 打 tag 触发打包时校验 tag 版本核与 `pubspec.yaml` 一致，不一致当场失败。

### Changed

- README 的 venv 建法改指仓库内 `requirements.txt`（原来写 `-r <原仓库>/requirements.txt`，
  照着敲装不起来），并补一张「还缺哪三样」表：OCR 模型、adb、MuMu 的 nemu dll 各缺了会怎样。

### 这一版没做的

- 不建 GitHub Release：`build-verify-package.yml` 只把 `WOA-verify-win64.zip` 传到
  Actions Artifacts（保留 14 天），流程里没有创建 Release 的那一步。
- 界面不显示版本号：实测 Dart 侧没有任何应用版本号，出问题时只能拿 artifact 的提交号对号。

## 本文件开始维护之前

- **2026-11-06 之前从没打过 tag**：`git tag` 为空，GitHub Releases 也没有条目。
- 已有 `build-verify-package.yml`（2026-11-01 `bef5916` 起）：手动触发或打 `v*`
  tag 即在 Windows runner 上构建前端、组装便携 Python、按 sha256 拉 OCR 模型、
  跑包内自检、上传 `WOA-verify-win64.zip` 到 Artifacts（保留 14 天）。
- 依赖清单 `requirements.txt` 已在仓库内（9 个包钉死版本）；`engine/adb_tools/`
  与 `models/ppocrv4_onnx/` 按约定不进仓库，见 README「还缺哪三样」。
