import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 运行中改配置这条路的**前端半**。
///
/// 引擎半（配置真的打到活的 bot 上、日志出现「>>> [配置] …」）由
/// tools/verify_config_apply_rpc.py 在真机真引擎上证；这里证的是：
/// 未运行时绝不发 config.apply、发出去的是"这一批脏键"而不是全量、
/// 以及 needs_restart / unknown_key 必须被**说出来**而不是静默假装生效。
class _FakeEngine extends EngineClient {
  _FakeEngine();

  final calls = <MapEntry<String, Map<String, Object?>?>>[];
  final toasts = <String>[];

  /// 下一次 config.apply 的回包，由各个用例自己摆
  Map<String, Object?> applyReply = {'applied': ['auto_delay_enabled']};

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.save') return {'path': 'fake/config.json'};
    if (method == 'config.apply') return applyReply;
    return {'ok': true};
  }

  Map<String, Object?>? lastApplyChanges() {
    for (final c in calls.reversed) {
      if (c.key == 'config.apply') {
        return (c.value?['changes'] as Map?)?.cast<String, Object?>();
      }
    }
    return null;
  }

  int get applyCount => calls.where((c) => c.key == 'config.apply').length;
}

/// setField 之后等防抖跑完（400ms 定时器 + 两次 await；等 1100ms 是留余量，防抖改小时这条不用改）
Future<void> settle() async {
  await Future<void>.delayed(const Duration(milliseconds: 1100));
  await Future<void>.delayed(const Duration(milliseconds: 200));
}

void main() {
  late _FakeEngine fake;
  late AppModel m;

  setUp(() {
    fake = _FakeEngine();
    m = AppModel(fakeEngine: fake);
    m.onToast = (s) => fake.toasts.add(s);
    m.onStatus = (s) => fake.toasts.add(s);
    m.config = {'auto_delay_enabled': true, 'auto_delay_units': 3, 'adb_path': 'x'};
  });
  tearDown(() => m.dispose());

  test('引擎没在跑：只落盘，绝不发 config.apply', () async {
    fake.state.running = false;
    m.setField('auto_delay_enabled', false);
    await settle();
    expect(fake.calls.map((c) => c.key), contains('config.save'));
    expect(fake.applyCount, 0,
        reason: '未运行时发 config.apply 会被桥 deferred，白搭一次往返');
  });

  test('运行中：这一批脏键一起发过去，而不是全量 59 个键', () async {
    fake.state.running = true;
    m.setField('auto_delay_enabled', false);
    await settle();
    final ch = fake.lastApplyChanges();
    expect(ch, isNotNull);
    expect(ch!.keys, ['auto_delay_enabled']);
    expect(ch['auto_delay_enabled'], isFalse);
  });

  test('防抖合并：连续改三个键只发一次 config.apply，含全部三个', () async {
    fake.state.running = true;
    m.setField('auto_delay_enabled', false);
    m.setField('auto_delay_units', 6);
    m.setField('slide_min', 300);
    await settle();
    expect(fake.applyCount, 1, reason: '拖一次滑块会连着改十几个值，逐个发会在引擎'
        '日志里刷出一串重复行');
    expect(fake.lastApplyChanges()!.keys.toList()..sort(),
        ['auto_delay_enabled', 'auto_delay_units', 'slide_min']);
  });

  test('applied 不弹提示条 —— 引擎自己会打「>>> [配置] …」，那才是凭据', () async {
    fake.state.running = true;
    fake.applyReply = {'applied': ['auto_delay_enabled'], 'running': true};
    m.setField('auto_delay_enabled', false);
    await settle();
    // 只剩 saveConfig 自己那条"已写入"，不许有第三种提示混进来
    expect(fake.toasts.where((t) => t.contains('生效') || t.contains('不读')), isEmpty);
  });

  test('needs_restart 必须明说"下次启动才生效"，不许静默', () async {
    fake.state.running = true;
    fake.applyReply = {
      'applied': <String>[],
      'needs_restart': {'adb_path': '活 controller 在构造时冻结了 adb_path'},
      'running': true,
    };
    m.setField('adb_path', 'E:/other/adb.exe');
    await settle();
    expect(fake.toasts.any((t) => t.contains('下次启动引擎才生效')), isTrue,
        reason: 'fake.toasts=${fake.toasts}');
    // 提示里用的是中文标签，不是裸键名
    expect(fake.toasts.firstWhere((t) => t.contains('下次启动')),
        contains('ADB 路径'));
  });

  test('unknown_key 说成"引擎不读"，而不是许诺重启生效', () async {
    fake.state.running = true;
    fake.applyReply = {
      'unknown_key': ['ui_seed'],
      'running': true,
    };
    m.setField('ui_seed', '0xFF008577');
    await settle();
    final t = fake.toasts.firstWhere((s) => s.contains('引擎不读'));
    expect(t, contains('只写进配置'));
    expect(t, isNot(contains('下次启动')),
        reason: '对引擎根本不读的键许诺"重启生效"是假话');
  });

  test('errors 也要报出来', () async {
    fake.state.running = true;
    fake.applyReply = {
      'errors': {'control_method': 'error:ValueError:bad method'},
      'running': true,
    };
    m.setField('control_method', 'minitouch');
    await settle();
    expect(fake.toasts.any((t) => t.contains('应用失败')), isTrue,
        reason: 'fake.toasts=${fake.toasts}');
  });

  test('桥报错时不乱弹"已生效"提示', () async {
    fake.state.running = true;
    fake.applyReply = {'error': '桥没连上引擎', 'code': 'NO_ENGINE'};
    m.setField('auto_delay_enabled', false);
    await settle();
    expect(fake.toasts.where((t) => t.contains('下次启动') || t.contains('引擎不读')),
        isEmpty);
  });
}
