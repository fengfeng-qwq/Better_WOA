import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 轮转页（DEFER 第 3 项）：左边"轮转计划"与实时状态，右边选中段的详情。
///
/// 左边那一栏存在的理由只有一个：**轮转什么时候会动**。所以钉四件事：
///   · 段表按顺序列出来，当前那一段标出来
///   · 下一步给的是具体钟点 + 还剩几分钟（数据来自桥的只读快照，不在本地算）
///   · **暂停中不给钟点**，只说"恢复后再计时"——那个时刻会一直往后跑
///   · 拿不到快照就说"读取中…"，不补 0 也不补 N/A
class _Quiet extends EngineClient {
  _Quiet({this.cfg});
  final Map<String, Object?>? cfg;
  Map<String, Object?>? statusRotation;
  final calls = <String>[];

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(method);
    if (method == 'config.load') {
      return {
        'data': cfg ??
            {'airport_rotation_enabled': true, 'airport_rotation': _seg}
      };
    }
    if (method == 'runtime.stats') return {'ok': true};
    if (method == 'runtime.status') return {'rotation': statusRotation};
    return {'ok': true};
  }
}

const _seg = [
  {'airport': 'ZRH', 'minutes': 45},
  {'airport': 'HKG', 'minutes': 30},
];

Future<(_Quiet, AppModel)> boot(WidgetTester tester,
    {Map<String, Object?>? rotation,
    String? current = 'ZRH',
    bool running = true,
    Map<String, Object?>? cfg}) async {
  await tester.binding.setSurfaceSize(const Size(1400, 1200));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final e = _Quiet(cfg: cfg);
  e.state.running = running;
  e.state.airport = current;
  final m = AppModel(fakeEngine: e);
  m.onToast = (_) {};
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  await m.reloadConfig();
  m.rotation = rotation;
  m.setPage(navIndexOf('轮转'));
  await tester.pumpAndSettle();
  return (e, m);
}

Map<String, Object?> snap({
  bool enabled = true,
  bool paused = false,
  int? index = 0,
  num? nextAt,
  num? left,
  double? elapsed = 12.5,
  bool fired = false,
  String? current = 'ZRH',
}) =>
    {
      'enabled': enabled,
      'active': enabled,
      'segments': _seg,
      'current': current,
      'index': index,
      'next_target': 'HKG',
      'next_at': nextAt,
      'seconds_left': left,
      'paused': paused,
      'elapsed_min': elapsed,
      'fired': fired,
    };

void main() {
  testWidgets('左边列出段表，当前段标出来，下一步给出钟点与剩余分钟', (tester) async {
    final at = DateTime.now().add(const Duration(minutes: 12)).millisecondsSinceEpoch / 1000.0;
    final (_, m) = await boot(tester,
        rotation: snap(nextAt: at, left: 720));
    expect(find.text('轮转计划'), findsOneWidget);
    expect(find.text('已开启'), findsOneWidget);
    expect(find.text('ZRH'), findsWidgets);
    expect(find.text('HKG'), findsWidgets);
    expect(find.text('当前'), findsOneWidget, reason: '第 1 段是当前段');
    expect(find.textContaining('（12 分钟后）'), findsOneWidget,
        reason: '720 秒该说成 12 分钟（${find.textContaining("（").evaluate().length} 处）');
    expect(find.textContaining('已跑 12.5 分钟'), findsOneWidget, reason: '本段已跑要给一位小数');
    m.dispose();
  });

  testWidgets('空行夹在中间时，当前段标在真正有码的那一行', (tester) async {
    // 引擎的 index 数的是"能用的段"，界面行里可能夹着还没填码的行；
    // 直接拿 i == index 会把当前段标到空行上。
    final (_, m) = await boot(
        tester,
        cfg: {
          'airport_rotation_enabled': true,
          'airport_rotation': [
            {'airport': '', 'minutes': 30},
            {'airport': 'ZRH', 'minutes': 45},
            {'airport': 'HKG', 'minutes': 30},
          ]
        },
        rotation: snap(index: 0, current: 'ZRH'));
    expect(
        find.descendant(
            of: find.byKey(const ValueKey('rot-row-1')),
            matching: find.text('当前')),
        findsOneWidget,
        reason: '引擎的第 1 段是 ZRH，它在界面第 2 行');
    expect(
        find.descendant(
            of: find.byKey(const ValueKey('rot-row-0')),
            matching: find.text('当前')),
        findsNothing,
        reason: '空行不是当前段');
    expect(
        find.descendant(
            of: find.byKey(const ValueKey('rot-row-2')),
            matching: find.text('下一段')),
        findsOneWidget);
    m.dispose();
  });

  testWidgets('暂停中不给钟点，只说恢复后再计时', (tester) async {
    final at = DateTime.now().add(const Duration(minutes: 12)).millisecondsSinceEpoch / 1000.0;
    final (_, m) = await boot(tester,
        rotation: snap(paused: true, nextAt: at, left: 720));
    expect(find.textContaining('暂停中，恢复后再计时'), findsOneWidget);
    expect(find.textContaining('还剩'), findsNothing,
        reason: '暂停时那个时刻会一直往后跑，写死一个钟点就是骗人');
    expect(find.textContaining('下次'), findsNothing);
    m.dispose();
  });

  testWidgets('拿不到快照（引擎没在跑）就说还没数据，不补 0', (tester) async {
    final (_, m) = await boot(tester, rotation: null);
    // 引擎在跑、只是还没轮到取（轮转页才取）—— 措辞不许说成"引擎没在跑"
    expect(find.textContaining('读取中…'), findsOneWidget);
    expect(find.textContaining('还剩'), findsNothing);
    m.dispose();
  });

  testWidgets('表里没有段时明确说"至少两段"', (tester) async {
    final e = _Quiet();
    await tester.binding.setSurfaceSize(const Size(1400, 1200));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    e.state.running = true;
    final m = AppModel(fakeEngine: e);
    m.airportProfiles = {};
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    // 不 reloadConfig → config 为空，段表为空
    m.rotation = snap(index: null, current: null);
    m.setPage(navIndexOf('轮转'));
    await tester.pumpAndSettle();
    expect(find.text('还没有段。至少填两行，轮换才会真的动。'), findsOneWidget);
    m.dispose();
  });

  testWidgets('到点正在切的时候要有一行说清', (tester) async {
    final (_, m) = await boot(tester, rotation: snap(fired: true, left: 5));
    expect(find.textContaining('切换机场中…'), findsOneWidget,
        reason: '这一段可能持续一两分钟，界面不能看起来像卡住了');
    m.dispose();
  });

  testWidgets('脚本没启动：计时静止，但开关照样能点', (tester) async {
    final at = DateTime.now().add(const Duration(minutes: 12)).millisecondsSinceEpoch / 1000.0;
    // 就算快照里还留着上一轮的钟点与"已跑"，界面也不许把它们显示成正在流逝
    final (_, m) = await boot(tester,
        running: false, rotation: snap(nextAt: at, left: 720, elapsed: 47.0));
    expect(find.textContaining('脚本未启动，轮转计时静止'), findsOneWidget);
    expect(find.textContaining('分钟后'), findsNothing);
    expect(find.textContaining('已跑'), findsNothing);
    // 灰只能是因为"轮转开关关着"，不许因为脚本没启动就锁住整页
    expect(m.get('airport_rotation_enabled'), isTrue);
    await tester.tap(find.byKey(const ValueKey('switch:airport_rotation_enabled')));
    await tester.pump();
    expect(m.get('airport_rotation_enabled'), isFalse,
        reason: '未启动时轮转开关必须还能用');
    m.dispose();
  });

  testWidgets('暂停中与未启动是两句话，不许混成一条', (tester) async {
    final (_, m) = await boot(tester, rotation: snap(paused: true));
    expect(find.textContaining('暂停中，恢复后再计时'), findsOneWidget);
    expect(find.textContaining('脚本未启动'), findsNothing);
    m.dispose();
  });
}
