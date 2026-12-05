import 'dart:io';

/// 真桥 / 假桥用例共用的解释器找法。
///
/// 顺序与 CI 的约定绑在一起，改动要同时看 `.github/workflows/ci.yml`：
/// ① `WOA_PYTHON` 环境变量点名（CI 里由 workflow 建好 `.venv` 后写进来）；
/// ② 仓库根的 `.venv`（`flutter test` 的工作目录是 `app/`，所以是 `../.venv`）。
///
/// 刻意不再抄 `engine_client.dart` 里那条兜底绝对路径：那只在这台开发机上成立，
/// 拿它当 CI 的前提就会得到「假桥没起来」这种假故障（run 114357087149 即如此）。
String? venvPy() {
  for (final c in [
    Platform.environment['WOA_PYTHON'] ?? '',
    File('../.venv/Scripts/python.exe').absolute.path,
  ]) {
    if (c.isNotEmpty && File(c).existsSync()) return c;
  }
  return null;
}

const noInterpreterReason = '没有可用解释器：既没给 WOA_PYTHON，也没有仓库根的 ../.venv';

/// 桥脚本的位置，找法与上面同一条约：`WOA_BRIDGE` 点名 > 仓库根 `../bridge/bridge.py`。
///
/// 刻意不依赖 `engine_client.dart` 里那条兜底绝对路径：run 114373887126 就是在 runner 上
/// 拿着 `E:\Better_WOA\Better_WOA\bridge\bridge.py` 去起进程，工作目录不存在，
/// 直接 `ProcessException: The directory name is invalid`。
String? repoBridge() {
  for (final c in [
    Platform.environment['WOA_BRIDGE'] ?? '',
    File('../bridge/bridge.py').absolute.path,
  ]) {
    if (c.isNotEmpty && File(c).existsSync()) return c;
  }
  return null;
}

const noBridgeReason = '没有桥脚本：既没给 WOA_BRIDGE，也没有仓库根的 ../bridge/bridge.py';
