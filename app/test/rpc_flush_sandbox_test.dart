import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';

/// 「开关点了没反应」的分诊测试：把桥的配置文件指到一份临时副本上，
/// 于是可以完整地走"改一个键 → 防抖 → config.save → config.apply"这条链，
/// 而不用拿用户真在跑的 %APPDATA%\Better_WOA\config.json 冒险。
///
/// 只在显式给了 WOA_DATA_DIR 时跑（flutter test 里带这个变量就是明确授权）；
/// 没给就 skip，绝不落到真配置上。
///
/// 它要分开的三种"看起来一样"的情况：
///   1) 防抖 Timer 根本没跑      → 没有 save 请求、没有 toast
///   2) save 发出去了但回包丢了   → 有写盘（副本 mtime 变了）却没有 toast
///   3) 一切正常，只是引擎静默    → toast 和 note 都在，ring 也会推进
void main() {
  test('沙箱：改一个键之后 save/apply 两端都要有凭据', () async {
    final dir = Platform.environment['WOA_DATA_DIR'];
    if (dir == null || !Directory(dir).existsSync()) {
      debugPrint('跳过：没给 WOA_DATA_DIR，不敢碰真配置');
      return;
    }
    final src = File(
        '${Platform.environment['APPDATA']}\\Better_WOA\\config.json');
    final dst = File('$dir\\config.json');
    dst.writeAsStringSync(src.readAsStringSync()); // 副本，键数与原文件一致
    final keys0 = dst.readAsStringSync();

    final toasts = <String>[];
    final m = AppModel()
      ..onToast = toasts.add
      ..onStatus = toasts.add;
    addTearDown(() async {
      await m.engine.stop();
      m.dispose();
    });
    await m.engine.start();
    for (var i = 0; i < 120 && !m.engine.state.alive; i++) {
      await Future<void>.delayed(const Duration(seconds: 1));
    }
    expect(m.engine.state.alive, isTrue, reason: '桥没起来');
    await m.reloadConfig();
    debugPrint('沙箱载入 ${m.config.length} 键，桥报的 configPath='
        '${m.engine.state.configPath}');
    expect(m.config.length, greaterThan(20), reason: '副本没读全，不敢继续写');

    final seq0 = m.engine.ring.seq;
    final before = m.config['auto_delay_enabled'] == true;
    m.setField('auto_delay_enabled', !before);
    // 防抖 800ms，给到 3s
    for (var i = 0; i < 30 && toasts.isEmpty; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 100));
    }
    await Future<void>.delayed(const Duration(milliseconds: 500));

    final n = m.engine.ring.seq - seq0;
    final ring = m.engine.ring;
    final fresh = <String>[
      for (var i = ring.length - n; i < ring.length; i++) ring[i].text
    ];
    debugPrint('toasts=$toasts');
    debugPrint('ring 新增 $n 行：$fresh');
    final onDisk = dst.readAsStringSync();
    debugPrint('副本已被写过=${onDisk != keys0}，'
        '副本里 auto_delay_enabled=${_jsonVal(onDisk, 'auto_delay_enabled')}');

    expect(toasts, isNotEmpty,
        reason: '防抖到期后 saveConfig 一定要 _toast 一次。空 = 防抖或请求没跑，'
            '这才是"点了没反应"的机制');
    expect(onDisk != keys0, isTrue, reason: '副本没被写：请求没到桥');
    expect(_jsonVal(onDisk, 'auto_delay_enabled'), !before,
        reason: '写到副本上的值不对');
    expect(n, greaterThan(0),
        reason: 'UI 自己的 note 也没进 ring：说明 _flushConfig 没走到发消息那步');
    // 没在跑时走的是 running 闸门那一支，措辞是"引擎未在运行"；不许静默
    expect(fresh.any((l) => l.contains('引擎未在运行')), isTrue,
        reason: 'note 说了别的：$fresh');

    // ── 第二阶段：真把引擎跑起来，验"运行中"那一支 ──
    // 沙箱里没有设备，bot.start 会失败；那就如实跳过，不许拿"没跑起来"冒充"验过了"。
    await m.start();
    for (var i = 0; i < 20 && !m.engine.state.running; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 250));
    }
    if (!m.engine.state.running) {
      debugPrint('第二阶段跳过：bot.start 之后 running 仍是 false'
          '（沙箱无设备，这是预期的）');
      return;
    }
    final seq1 = m.engine.ring.seq;
    final t1 = toasts.length;
    m.setField('auto_delay_enabled', before);
    for (var i = 0; i < 40 && toasts.length == t1; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 100));
    }
    await Future<void>.delayed(const Duration(milliseconds: 500));
    final n1 = ring.seq - seq1;
    final fresh1 = <String>[
      for (var i = (ring.length - n1).clamp(0, ring.length); i < ring.length; i++)
        ring[i].text
    ];
    debugPrint('运行中：ring 新增 $n1 行 $fresh1');
    expect(n1, greaterThan(0), reason: '运行中改了键却一句话都没有');
    expect(
        fresh1.any((l) =>
            l.contains('已打到运行中的引擎') ||
            l.contains('deferred') ||
            l.contains('要下次启动') ||
            l.contains('没有回包')),
        isTrue,
        reason: '运行中这一支没交代：$fresh1');
  }, timeout: const Timeout(Duration(minutes: 3)));
}

Object? _jsonVal(String raw, String key) {
  final m = jsonDecode(raw);
  return m is Map ? m[key] : null;
}
