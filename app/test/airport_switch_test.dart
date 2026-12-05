import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// T7：引擎切了机场档，界面要跟上。
///
/// 自动保存只解决"我改的送到引擎"这一个方向。反方向（引擎改了盘）必须靠这一次
/// 事件驱动的重载，而且顺序不能反：**先丢掉在途的防抖保存，再重载**。否则用户
/// 在旧档上刚拨的那一下会在 reload 之后落盘，把新档的覆盖键原样盖回去 —— 盘上
/// 变了、界面上是新的、下一次保存又把它冲掉，这种错查起来最费时间。
class _Fake extends EngineClient {
  _Fake();

  final calls = <MapEntry<String, Map<String, Object?>?>>[];
  final toasts = <String>[];
  Map<String, Object?> configData = {
    'vehicle_buy': false,
    'skip_unassigned': true,
    'ui_seed': 0,
    'theme_mode': 'dark',
  };

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.load') {
      return {'path': 'fake/config.json', 'exists': true, 'data': configData};
    }
    if (method == 'config.save') {
      return {'path': 'fake/config.json', 'keys': configData.length, 'merged': true};
    }
    if (method == 'config.apply') {
      final ch = (params?['changes'] as Map?)?.keys.toList() ?? const [];
      return {'applied': ch, 'needs_restart': {}, 'unknown_key': [], 'errors': {}};
    }
    return {'ok': true};
  }

  int get saveCount => calls.where((c) => c.key == 'config.save').length;
  int get loadCount => calls.where((c) => c.key == 'config.load').length;

  Map<String, Object?>? lastSave() {
    for (final c in calls.reversed) {
      if (c.key == 'config.save') return c.value?['data'] as Map<String, Object?>?;
    }
    return null;
  }

  Map<String, Object?>? last(String method) {
    for (final c in calls.reversed) {
      if (c.key == method) {
        return ((c.value?['data'] ?? c.value?['changes']) as Map?)
            ?.cast<String, Object?>();
      }
    }
    return null;
  }
}

Future<(_Fake, AppModel)> boot(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(1180, 900));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final e = _Fake();
  e.state.running = true;
  final m = AppModel(fakeEngine: e);
  m.onToast = (s) => e.toasts.add(s);
  m.onStatus = (s) => e.toasts.add(s);
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pumpAndSettle();
  await m.reloadConfig();
  await tester.pumpAndSettle();
  return (e, m);
}

void main() {
  testWidgets('状态栏有机场 chip，没认出来时显示占位而不是消失', (tester) async {
    final (_, m) = await boot(tester);
    expect(find.text('机场 —'), findsOneWidget,
        reason: 'chip 一消失，用户就分不清"没认出来"和"这版没做"');
    m.dispose();
  });

  testWidgets('切档事件：丢掉在途保存 → 按新档重载 → 弹一次 toast', (tester) async {
    final (e, m) = await boot(tester);
    expect(m.config['vehicle_buy'], isFalse);

    m.setPage(1);
    await tester.pumpAndSettle();
    final sw = find.byKey(const ValueKey('switch:vehicle_buy'));
    expect(sw, findsWidgets, reason: '配置页上找不到这枚开关，后面的断言就是假的');
    await tester.tap(sw.last);
    await tester.pump();
    expect(m.config['vehicle_buy'], isTrue, reason: '开关本身要立刻变');
    expect(e.saveCount, 0, reason: '还在 400ms 防抖窗口里，这一步的前提才成立');

    // 引擎侧切到 HKG，而 HKG 档里这个键是 false（用户那一下属于旧档，作废）
    e.configData = {...e.configData, 'vehicle_buy': false};
    final loadsBefore = e.loadCount;
    e.state.airport = 'HKG';
    e.state.airportSwitches++;
    e.emitState();
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pumpAndSettle();

    expect(e.saveCount, 0,
        reason: '在途保存必须被取消：写下去就是拿旧档的值盖掉新档的覆盖键');
    expect(e.lastSave(), isNull);
    expect(m.config['vehicle_buy'], isFalse, reason: '重载之后要看到新档的值');
    expect(e.loadCount, loadsBefore + 1, reason: '只该为此多读一次盘');
    expect(e.toasts.where((t) => t.contains('已切到 HKG 档')).length, 1);
    expect(find.text('机场 HKG'), findsOneWidget);

    // 同一次切档的通知会被别的字段重复投递 —— 计数器没变就不许再重载
    e.emitState();
    await tester.pumpAndSettle();
    expect(e.loadCount, loadsBefore + 1, reason: '重复通知又重载了一次，就是刷屏');
    m.dispose();
  });

  testWidgets('切档前拨过的那一下，不许捎进切档后的下一次下发', (tester) async {
    final (e, m) = await boot(tester);
    m.setPage(1);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('switch:vehicle_buy')).last);
    await tester.pump();
    expect(m.config['vehicle_buy'], isTrue);

    e.configData = {...e.configData, 'vehicle_buy': false};
    e.state.airport = 'HKG';
    e.state.airportSwitches++;
    e.emitState();
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pumpAndSettle();
    expect(m.config['vehicle_buy'], isFalse);
    expect(e.calls.where((c) => c.key == 'config.apply').isEmpty, isTrue,
        reason: '切档是引擎自己做的，前端不该为此发一次 apply');

    // 用户在新档上改另一个键。vehicle_buy 必须不在这一批里 —— 它是切档前那个
    // 已经作废的改动，只因为 _dirty 集合没被清而留到现在。
    m.setField('skip_unassigned', false);
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pumpAndSettle();
    final applies = e.calls.where((c) => c.key == 'config.apply').toList();
    expect(applies.length, 1);
    expect(e.last('config.apply')!.keys, ['skip_unassigned'],
        reason: '脏集合里残留的 vehicle_buy 混进来了，等于把旧档的意图发给新档');
    m.dispose();
  });

  testWidgets('切档之后用户再改，仍然按正常路径落盘（同步不是一次性的）', (tester) async {
    final (e, m) = await boot(tester);
    e.configData = {...e.configData, 'skip_unassigned': true};
    e.state.airport = 'ZRH';
    e.state.airportSwitches++;
    e.emitState();
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pumpAndSettle();
    expect(e.saveCount, 0);

    m.setField('skip_unassigned', false);
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pumpAndSettle();
    expect(e.saveCount, 1, reason: '切档同步把保存路径弄坏了');
    expect(e.lastSave()!.keys, contains('skip_unassigned'));
    m.dispose();
  });
}
