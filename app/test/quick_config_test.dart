import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/design.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// T4：改了就存（400ms 防抖）+ 总览页的「快速设置」抽屉。
///
/// 抽屉不许成为第二份真源：它渲染的就是配置页那套控件、读的是同一个 model.config。
/// 滑条的提交时机也在这里钉住：拖动过程中一个字节都不许落盘。
class _FakeEngine extends EngineClient {
  _FakeEngine();
  final calls = <MapEntry<String, Map<String, Object?>?>>[];
  final toasts = <String>[];
  Map<String, Object?> applyReply = {'applied': ['skip_unassigned']};

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.save') return {'path': 'fake/config.json'};
    if (method == 'config.apply') return applyReply;
    return {'ok': true};
  }

  int get saveCount => calls.where((c) => c.key == 'config.save').length;
  int get applyCount => calls.where((c) => c.key == 'config.apply').length;

  Map<String, Object?>? last(String method) {
    for (final c in calls.reversed) {
      if (c.key == method) return (c.value?['data'] ?? c.value?['changes'])
          as Map<String, Object?>?;
    }
    return null;
  }
}

Future<(_FakeEngine, AppModel)> boot(WidgetTester tester,
    {bool running = true}) async {
  await tester.binding.setSurfaceSize(const Size(1180, 1400));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final e = _FakeEngine();
  e.state.running = running;
  final m = AppModel(fakeEngine: e);
  m.onToast = (s) => e.toasts.add(s);
  m.onStatus = (s) => e.toasts.add(s);
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pumpAndSettle();
  return (e, m);
}

/// 越过 400ms 防抖并等异步回包落地
Future<void> flushed(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 500));
  await tester.pumpAndSettle();
}

void main() {
  test('quick 标记只打在真实存在的键上，且就是约定的那 7 个', () {
    final keys = {for (final g in configGroups) for (final f in g.fields) f.key};
    final quick = [
      for (final g in configGroups)
        for (final f in g.fields)
          if (f.quick) f.key
    ];
    expect(quick.toSet().length, quick.length, reason: '同一个键标了两次');
    expect(quick.every(keys.contains), isTrue, reason: '有 quick 键不在配置表里：$quick');
    expect(quick.toSet(), {
      'speed_mode', 'skip_unassigned', 'random_task_order', 'bonus_staff',
      'vehicle_buy', 'standalone_logout_interval', 'auto_delay_enabled'
    });
  });

  testWidgets('总览页有「快速设置」，点开只出那 7 项、不出保存按钮', (tester) async {
    final (_, m) = await boot(tester);
    await tester.tap(find.byKey(const ValueKey('quick-config')));
    await tester.pumpAndSettle();
    for (final label in ['加成地勤', '购买载具', '速度优化', '随机任务选择',
      '跳过未分配航班', '塔台自动续延']) {
      expect(find.text(label), findsOneWidget, reason: '抽屉里少了「$label」');
    }
    expect(find.text('重新读取'), findsNothing,
        reason: '抽屉不该自带一套保存/重读入口 —— 那会有两份"谁说了算"');
    // 抽屉开在页面这一层的 Scaffold 上，所以底部状态栏不在它的矩形里
    expect(find.text('本场统计'), findsOneWidget);
    final d = tester.getRect(find.byType(Drawer));
    final sb = tester.getRect(find.textContaining('协议'));
    expect(d.bottom, lessThanOrEqualTo(sb.top + 1),
        reason: '抽屉底边 ${d.bottom} 压到了状态栏顶边 ${sb.top} —— 状态栏被盖住了');
    m.dispose();
  });

  testWidgets('抽屉里拨开关：400ms 后落盘并把这一项发给引擎', (tester) async {
    final (e, m) = await boot(tester);
    await tester.tap(find.byKey(const ValueKey('quick-config')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('switch:skip_unassigned')));
    await tester.pump();
    expect(e.saveCount, 0, reason: '防抖还没到就落盘，等于每点一下都写一次文件');
    await flushed(tester);
    expect(e.saveCount, 1);
    // save 走的是"全部脏键"，其中含 saveConfig 自己回写的 ui_seed/theme_mode/theme，
    // 所以这里只要求带上我改的那一项；apply 才是精确的"这一批改动"。
    expect(e.last('config.save')!.keys, contains('skip_unassigned'));
    expect(e.applyCount, 1, reason: '只落盘不打到活引擎，就是"改了没反应"的成因');
    expect(e.last('config.apply')!.keys, ['skip_unassigned']);
    expect(m.config['skip_unassigned'], isFalse);
    expect(e.toasts.any((t) => t.contains('已写入')), isTrue,
        reason: 'saveConfig 的脏键里含它自己回写的 ui_seed/theme，条数不是 1');
    m.dispose();
  });

  testWidgets('滑条：拖动中不落盘，松手才落，且落的是松手那个值', (tester) async {
    final (e, m) = await boot(tester);
    m.setPage(1);
    await tester.pumpAndSettle();
    final s = find.byKey(const ValueKey('slider:route_back_minutes'));
    expect(s, findsOneWidget);
    final before = m.config['route_back_minutes'];
    final g = await tester.startGesture(tester.getCenter(s));
    await g.moveBy(const Offset(120, 0));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 600));
    expect(e.saveCount, 0, reason: '拖到一半就写盘，中间值会进 config 也会被下发');
    expect(m.config['route_back_minutes'], before);
    await g.up();
    await flushed(tester);
    expect(e.saveCount, 1);
    expect(m.config['route_back_minutes'], isNot(before),
        reason: '松手之后才提交，提交的应该是松手时那个值');
    expect(e.last('config.apply')!.keys, ['route_back_minutes']);
    m.dispose();
  });

  testWidgets('抽屉改的值配置页立刻同值（同一份真源）', (tester) async {
    final (e, m) = await boot(tester);
    await tester.tap(find.byKey(const ValueKey('quick-config')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('switch:vehicle_buy')));
    await flushed(tester);
    expect(m.config['vehicle_buy'], isTrue);
    // 点抽屉左边的遮罩关掉它（没有路由可 pop，pageBack 在这里是假的）
    await tester.tapAt(const Offset(240, 420));
    await tester.pumpAndSettle();
    expect(find.byType(Drawer), findsNothing, reason: '遮罩没关掉抽屉，后面的断言就是假的');
    m.setPage(1);
    await tester.pumpAndSettle();
    final sw = find.byKey(const ValueKey('switch:vehicle_buy'));
    expect(tester.widget<SwitchListTile>(sw.last).value, isTrue,
        reason: '抽屉和配置页读到了两份值，说明真源被复制了');
    expect(e.saveCount, 1, reason: '同一项改动被两边各存了一次');
    m.dispose();
  });
}
