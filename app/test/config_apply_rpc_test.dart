import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

import 'interpreter.dart';

/// 真桥、**不碰设备、不写盘**：只证一件事 —— 前端这条 `config.apply`
/// 请求发得出去、回包收得到。
///
/// 为什么单独有这个文件：`engine_integration_test.dart` 拿"ring 里有没有新增行"
/// 当送达凭据，可引擎一旦静默（实测：用户的实例从 22:26:12 起 19 分钟没写一行），
/// 这个断言就退化成"引擎没出声"，和"请求没送到"长得一模一样。回包才是硬凭据。
///
/// 这里刻意不调 setField / saveConfig —— 桥的 config.save 是整份覆盖写，
/// 漏一次 reloadConfig 就会把用户 %APPDATA%\Better_WOA\config.json 写小。
void main() {
  test('真桥：Dart 侧发 config.apply，看回包与耗时', () async {
    final py = venvPy();
    final bridge = repoBridge();
    if (py == null || bridge == null) {
      stderr.writeln('跳过：${py == null ? noInterpreterReason : noBridgeReason}');
      return;
    }
    // 走 fakeEngine 这个注入口，把解释器与桥脚本两条路径都在测试里定下来：
    // 起的仍是真桥，只是不让它去抄 engine_client.dart 里那条只在这台开发机成立的兜底路径。
    final m = AppModel(fakeEngine: EngineClient(pythonPath: py, bridgePath: bridge));
    addTearDown(() async {
      await m.engine.stop();
      m.dispose();
    });
    await m.engine.start();
    for (var i = 0; i < 120 && !m.engine.state.alive; i++) {
      await Future<void>.delayed(const Duration(seconds: 1));
    }
    expect(m.engine.state.alive, isTrue, reason: '桥没起来');
    final ring = m.engine.ring;
    debugPrint('桥 pid=${m.engine.state.pid} proto=${m.engine.state.proto} '
        'configPath=${m.engine.state.configPath}');
    final texts = <String>[];
    for (var i = (ring.length - 15).clamp(0, ring.length); i < ring.length; i++) {
      texts.add(ring[i].text.replaceAll('\n', ' '));
    }
    for (final t in texts) {
      debugPrint('  | ${t.length > 120 ? t.substring(0, 120) : t}');
    }
    final viaSocket = texts.any((t) => t.contains('命令通道已连接'));
    final fellBack =
        texts.any((t) => t.contains('退回 stdin') || t.contains('命令通道'));
    debugPrint('命令通道已连接=$viaSocket 出现过通道相关行=$fellBack');

    final sw = Stopwatch()..start();
    final r = await m.engine.request('config.apply', {
      'changes': {'auto_delay_enabled': m.config['auto_delay_enabled'] == true}
    });
    sw.stop();
    debugPrint('elapsed=${sw.elapsedMilliseconds}ms reply=$r '
        'modelConfigKeys=${m.config.length}');
    expect(r, isNotNull,
        reason: '没有回包：request 超时（25s）说明请求或回包有一条路是断的');
    expect(r!['error'], isNull, reason: '桥直接拒了：${r['error']}');
    // 引擎没跑，桥应给出 deferred / applied / needs_restart / unknown_key 之一的说法
    expect(
        r.containsKey('deferred') ||
            r.containsKey('applied') ||
            r.containsKey('needs_restart') ||
            r.containsKey('unknown_key'),
        isTrue,
        reason: '回包形状不对，一个状态字段都没有：$r');
  }, timeout: const Timeout(Duration(minutes: 3)));
}
