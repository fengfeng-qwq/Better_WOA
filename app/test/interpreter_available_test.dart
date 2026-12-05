import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'interpreter.dart';

/// 真桥 / 假桥那几条用例是「找不到解释器就打一行跳过」的，这条负责让它在 CI 里不敢静默：
/// CI 环境下解释器必须真找得到，否则这里直接红，而不是让那几条假装通过。
/// run 114357087149 就是三条一起红才暴露的 —— 要它们当时是静默跳过，我们会一直以为绿。
void main() {
  test('CI 里必须有可用解释器', () {
    if (Platform.environment['CI'] != 'true') {
      stderr.writeln('跳过：不在 CI 里，本地没建 .venv 也不拦');
      return;
    }
    expect(venvPy(), isNotNull, reason: noInterpreterReason);
    expect(repoBridge(), isNotNull, reason: noBridgeReason);
  });
}
