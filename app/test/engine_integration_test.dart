import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';

/// 端到端集成测试：**真桥 + 真引擎 + 真设备**，但不碰像素。
///
/// 为什么要有这个文件：`config_apply_flow_test.dart` 用假引擎证的是"前端该发就发"，
/// `tools/verify_config_apply_rpc.py` 证的是"桥和引擎收到会办"。中间那条缝 ——
/// **真前端按了开关之后到底发没发** —— 两边都盖不到，于是"改了没反应"这个 bug
/// 在两套测试全绿的情况下活了下来。这一条专门堵那道缝。
///
/// 需要模拟器在线；不在就 skip 而不是假通过。
///
/// 另外必须显式 `WOA_LIVE_TEST=1` 才跑：它会 `bot.start`，也就是往在线的模拟器
/// 上真打指令。不带这个变量就跑整套测试时，曾和你正在跑的实机测试撞成两个 bot
/// 同时点同一个画面。
const device = '127.0.0.1:16384';

/// 等这一批改动真的发出去：`saveConfig` 无论成败都会 `_toast` 一次，所以 toast
/// 数量增长就是最早、也最不骗人的信号。
///
/// 别改成硬等几秒 —— 这个测试的第一版就是硬等 3s，把"回包还在路上"读成了
/// "config.apply 没送到"。上限 30s 是刻意盖过 request 的 25s 超时：真超时了
/// 界面会 note「没有回包」，那是结论，不是测量空洞。
Future<void> _quiesce(List<String> toasts, {int expect = 1}) async {
  final t0 = toasts.length;
  final deadline = DateTime.now().add(const Duration(seconds: 30));
  while (toasts.length < t0 + expect && DateTime.now().isBefore(deadline)) {
    await Future<void>.delayed(const Duration(milliseconds: 100));
  }
  await Future<void>.delayed(const Duration(milliseconds: 300));
}

bool deviceOnline() {
  final r = Process.runSync(
      'E:\\Better_WOA\\Better_WOA\\engine\\adb_tools\\adb.exe', ['devices'],
      stdoutEncoding: utf8, stderrEncoding: utf8);
  return (r.stdout as String).contains(device);
}

void main() {
  test('真桥真引擎：运行中改配置当场打到引擎，且 UI 的 running 标志是真的', () async {
    if (Platform.environment['WOA_LIVE_TEST'] != '1') {
      print('跳过：这个测试会真的 bot.start —— 它会往你正在用的模拟器上打指令。'
            '要跑就显式给 WOA_LIVE_TEST=1，并且当时别挂着别的实机测试。');
      return;
    }
    if (!deviceOnline()) {
      print('跳过：$device 不在线');
      return;
    }
    final toasts = <String>[];
    final m = AppModel()
      ..onToast = toasts.add
      ..onStatus = toasts.add;
    addTearDown(() async {
      try {
        await m.engine.request('bot.stop');
      } catch (_) {}
      await m.engine.stop();
      m.dispose();
    });

    await m.engine.start();
    // 预热是主线程上做的，实测 0.4~35s，给足
    for (var i = 0; i < 120 && !m.engine.state.alive; i++) {
      await Future<void>.delayed(const Duration(seconds: 1));
    }
    expect(m.engine.state.alive, isTrue, reason: '桥没起来');
    print('桥就绪 pid=${m.engine.state.pid} proto=${m.engine.state.proto}');
    // 必须先把真配置读进 model。漏了这一步，后面的 saveConfig 会拿一个只含测试键的
    // 空字典去**整份覆盖** %APPDATA% 的 config.json —— 本测试第一版就这么把用户
    // 56 个键压成 4 个。这行不许删。
    await m.reloadConfig();
    expect(m.config.length, greaterThan(20),
        reason: 'config.load 没拿到完整配置，不敢继续写盘');
    final c = await m.engine.request('device.connect', {'serial': device});
    print('device.connect -> $c');
    final s = await m.engine.request('bot.start');
    print('bot.start -> $s');
    await Future<void>.delayed(const Duration(seconds: 3));

    // ★ 关键断言：UI 侧的 running 必须被桥的 state 通知真正点亮。
    //   _flushConfig 就是拿它当"要不要发 config.apply"的闸门，
    //   它要是 false，改动就只会写盘、永远不会打到活引擎上 —— 而且以前一声不吭。
    expect(m.engine.state.running, isTrue,
        reason: '桥回了 bot.start 但 UI 的 state.running 没亮：'
            '这就是"改了没反应"的根因');

    final beforeSeq = m.engine.ring.seq;
    final start0 = m.config['auto_delay_enabled'] == true;
    // 来回各改一次：setter 同值会 early-return 不打回显行，只测一个方向的话
    // "没有回显"到底是没送到、还是本来就等于目标值，分不开。
    m.setField('auto_delay_enabled', !start0);
    await _quiesce(toasts);
    m.setField('auto_delay_enabled', start0);
    await _quiesce(toasts);
    final n = m.engine.ring.seq - beforeSeq;
    final ring = m.engine.ring;
    final fresh = <String>[
      for (var i = ring.length - n; i < ring.length; i++) ring[i < 0 ? 0 : i].text
    ];
    print('改动后 UI 侧新增 $n 行：');
    for (final l in fresh.take(12)) {
      print('  | ${l.replaceAll('\n', ' ').substring(0, l.length < 110 ? l.length : 110)}');
    }
    // 送达的两种凭据，任一即可：引擎自己的回显行，或前端拿到的 applied 回执。
    expect(
        fresh.any((l) => l.contains('>>> [配置] 塔台自动续延: 已')) ||
            fresh.any((l) => l.contains('已打到运行中的引擎')),
        isTrue,
        reason: '改了但既没有引擎回显、也没有 applied 回执 —— config.apply 没送到。'
            'UI 侧新增行见上，toast=$toasts');
    final cfg = jsonDecode(File(Platform.environment['APPDATA']! +
            r'\Better_WOA\config.json')
        .readAsStringSync()) as Map<String, Object?>;
    // 这一条同时是"别再写坏用户配置"的回归断言：saveConfig 是整份覆盖写，
    // 只要有人漏了 loadConfig 就只剩测试键，键数会当场掉下来。
    expect(cfg.length, greaterThan(20),
        reason: 'config.json 被写小了（只剩 ${cfg.length} 键）—— 覆盖写事故');
    expect(cfg['auto_delay_enabled'], start0, reason: '没改回原值');

    // 用户报的就是这两个键。逐个走一遍，看引擎回显行到不到。
    final restore = {
      for (final k in ['tower_open_stand_only', 'cancel_stand_filter']) k: m.config[k]
    };
    for (final t in [
      ('tower_open_stand_only', '>>> [配置] 塔台全开时仅停机位待处理'),
      ('cancel_stand_filter', '>>> [配置] 塔台关闭时取消停机位筛选'),
    ]) {
      final seqBefore = m.engine.ring.seq;
      final want = m.config[t.$1] != true;
      m.setField(t.$1, want);
      await _quiesce(toasts);
      final n = m.engine.ring.seq - seqBefore;
      final got = <String>[
        for (var i = m.engine.ring.length - n; i < m.engine.ring.length; i++)
          m.engine.ring[i < 0 ? 0 : i].text
      ];
      print('${t.$1} -> $want；UI 侧新增 ${n}行: ${got.map((s) => s.substring(0, s.length < 60 ? s.length : 60)).toList()}');
      expect(got.any((l) => l.contains(t.$2)), isTrue,
          reason: '${t.$1} 改了但引擎没有回显行（期望包含「${t.$2}」）');
    }
    // 这是用户真实在用的配置文件，测完还原
    for (final e in restore.entries) {
      m.setField(e.key, e.value);
    }
    await m.saveConfig();
  }, timeout: const Timeout(Duration(minutes: 6)));
}
