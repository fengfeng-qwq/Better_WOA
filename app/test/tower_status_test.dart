import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _QuietEngine extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async => {};
}

Map<String, Object?> tower({
  String state = 'unknown',
  int? remaining,
  int activeSlots = 0,
  bool detectionEnabled = true,
}) =>
    {
      'state': state,
      'remaining_sec': remaining,
      'active_slots': activeSlots,
      'detection_enabled': detectionEnabled,
    };

Future<AppModel> openOverview(
  WidgetTester tester, {
  required Map<String, Object?> status,
  bool running = true,
  bool paused = false,
}) async {
  await tester.binding.setSurfaceSize(const Size(1180, 900));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: _QuietEngine());
  m.stats = {'tower': status};
  m.engine.state
    ..alive = true
    ..running = running
    ..paused = paused
    ..pid = 4321
    ..jobObject = 'ok'
    ..proto = 'python'
    ..airport = 'ZRH';
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pumpAndSettle();
  return m;
}

Future<void> closeOverview(WidgetTester tester, AppModel m) async {
  m.dispose();
  await tester.pumpWidget(const SizedBox());
}

void main() {
  testWidgets('不足一小时按分秒显示', (tester) async {
    final m = await openOverview(tester,
        status: tower(state: 'on', remaining: 3599, activeSlots: 4));
    expect(find.text('剩余 59分59秒'), findsOneWidget);

    for (final entry in const [(0, '剩余 0分0秒'), (59, '剩余 0分59秒')]) {
      m.stats = {'tower': tower(state: 'on', remaining: entry.$1, activeSlots: 4)};
      m.poke();
      await tester.pump();
      expect(find.text(entry.$2), findsOneWidget);
    }
    await closeOverview(tester, m);
  });

  testWidgets('达到一小时按小时分秒显示', (tester) async {
    final m = await openOverview(tester,
        status: tower(state: 'on', remaining: 3600, activeSlots: 4));
    expect(find.text('剩余 1小时0分0秒'), findsOneWidget);

    for (final entry in const [(3723, '剩余 1小时2分3秒'), (7265, '剩余 2小时1分5秒')]) {
      m.stats = {'tower': tower(state: 'on', remaining: entry.$1, activeSlots: 4)};
      m.poke();
      await tester.pump();
      expect(find.text(entry.$2), findsOneWidget);
    }
    await closeOverview(tester, m);
  });

  testWidgets('未运行、暂停或检测关闭时显示未检测', (tester) async {
    final m = await openOverview(tester,
        status: tower(state: 'on', remaining: 3600, activeSlots: 4),
        running: false);
    expect(find.text('未检测'), findsOneWidget);

    m.engine.state.running = true;
    m.engine.state.paused = true;
    m.poke();
    await tester.pump();
    expect(find.text('未检测'), findsOneWidget);

    m.engine.state.paused = false;
    m.stats = {'tower': tower(state: 'on', remaining: 3600,
        activeSlots: 4, detectionEnabled: false)};
    m.poke();
    await tester.pump();
    expect(find.text('未检测'), findsOneWidget);
    await closeOverview(tester, m);
  });

  testWidgets('检测失败不误报关闭，确认关闭才显示塔台未启动', (tester) async {
    final m = await openOverview(tester, status: tower());
    expect(find.text('未检测'), findsOneWidget);

    m.stats = {'tower': tower(state: 'on')};
    m.poke();
    await tester.pump();
    expect(find.text('未检测'), findsOneWidget);

    m.stats = {'tower': tower(state: 'off')};
    m.poke();
    await tester.pump();
    expect(find.text('塔台未启动'), findsOneWidget);
    await closeOverview(tester, m);
  });

  testWidgets('总览塔台卡替换引擎卡，底栏 PID/job 不再显示', (tester) async {
    final m = await openOverview(tester, status: tower(state: 'off'));

    expect(find.text('塔台状态'), findsOneWidget);
    expect(find.text('塔台未启动'), findsOneWidget);
    expect(find.text('引擎'), findsNothing);
    expect(find.text('pid 4321'), findsNothing);
    expect(find.text('job ok'), findsNothing);
    expect(find.text('协议 python'), findsOneWidget);
    expect(find.text('机场 ZRH'), findsOneWidget);
    expect(find.text('Better WOA'), findsOneWidget);
    expect(find.text('WOA AutoBot'), findsNothing);
    await closeOverview(tester, m);
  });

  testWidgets('塔台开启时卡片显示小时级倒计时', (tester) async {
    final m = await openOverview(tester,
        status: tower(state: 'on', remaining: 3723, activeSlots: 4));

    expect(find.text('塔台状态'), findsOneWidget);
    expect(find.text('剩余 1小时2分3秒'), findsOneWidget);
    await closeOverview(tester, m);
  });

  testWidgets('脚本停止后即使有旧塔台读数也显示未检测', (tester) async {
    final m = await openOverview(tester,
        status: tower(state: 'on', remaining: 3600, activeSlots: 4),
        running: false);

    expect(find.text('未检测'), findsOneWidget);
    expect(find.text('剩余 1小时0分0秒'), findsNothing);
    await closeOverview(tester, m);
  });
}
