import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 「自动领取金币」子页的离线用例：入口行、开关落盘、两档时间状态、刷新与读不出的说法。
/// 每条都带反向断言 —— 只证明控件画出来了不算数。
class _GoldFake extends EngineClient {
  _GoldFake();

  final calls = <MapEntry<String, Map<String, Object?>?>>[];
  final toasts = <String>[];
  Map<String, Object?> stateReply = {
    'packs': {
      '10': {'last_purchase': null, 'next_due': null, 'source': null},
      '1': {'last_purchase': null, 'next_due': null, 'source': null},
    },
    'path': r'E:\fake\gold_shop.json',
    'error': null,
    'enabled': false,
  };

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.load') {
      // 值类型要写宽：真桥那边是 JSON 解码出来的 Map<String, dynamic>，
      // 字面量若被推断成 Map<String, bool>，saveConfig 往里写 theme_mode 就会炸
      return {'data': <String, Object?>{'gold_shop_enabled': false}};
    }
    if (method == 'gold_shop.state') return stateReply;
    if (method == 'config.save') return {'path': 'fake/config.json'};
    if (method == 'config.apply') {
      appliedChanges = (params?['changes'] as Map?)?.cast<String, Object?>();
      return {'applied': ['gold_shop_enabled']};
    }
    return {'ok': true};
  }

  /// 引擎收到的那批脏键，由 apply 自己记 —— 别从后往前翻，reloadConfig 的 params
  /// 里也有个 'changes'，形状一样，翻错了就等于什么都没测。
  Map<String, Object?>? appliedChanges;

  int get stateCount => calls.where((c) => c.key == 'gold_shop.state').length;
  List<String> get methods => calls.map((c) => c.key).toList();
}

Future<({AppModel m, _GoldFake fake})> openGold(WidgetTester tester) async {
  // 入口清单是 ListView 懒构建，视口不够高就滚不到最后一行
  await tester.binding.setSurfaceSize(const Size(1200, 6000));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final fake = _GoldFake();
  final m = AppModel(fakeEngine: fake);
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pumpAndSettle();
  await m.reloadConfig();
  m.setPage(navIndexOf('设置'));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const ValueKey('settings-row:开发者选项')));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const ValueKey('developer-tab-gold')));
  await tester.pumpAndSettle();
  return (m: m, fake: fake);
}

void main() {
  testWidgets('入口行进得去，开关与两档状态都在', (tester) async {
    final (m: m, fake: _) = await openGold(tester);
    expect(find.text('启用自动领取金币'), findsOneWidget);
    expect(find.text('下次可买'), findsNWidgets(2));
    expect(find.text('上次购买'), findsNWidgets(2));
    expect(find.text('从未购买'), findsNWidgets(4),
        reason: '两档 × 两个字段都没记录过，四处都该说「从未购买」而不是 0 或 N/A');
    expect(find.text('10 金币档'), findsOneWidget);
    expect(find.text('1 金币档'), findsOneWidget);
    m.dispose();
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('脚本没在跑：开关只落盘，绝不假装已生效（不发 config.apply）', (tester) async {
    final (m: m, fake: fake) = await openGold(tester);
    final sw = find.byType(Switch);
    expect(sw, findsOneWidget);
    expect(m.config['gold_shop_enabled'], isNot(true), reason: '默认必须关');
    expect((sw.evaluate().single.widget as Switch).value, isFalse);

    await tester.tap(sw);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1500));
    await tester.pumpAndSettle();

    expect(m.config['gold_shop_enabled'], isTrue, reason: '模型里的真源要跟着变');
    expect(fake.methods, contains('config.save'));
    expect(fake.methods, isNot(contains('config.apply')),
        reason: '引擎没在跑就不要发 apply —— 那是既有语义，别在这里破例');
    m.dispose();
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('脚本在跑：开关要当场打到活的引擎对象上', (tester) async {
    final (m: m, fake: fake) = await openGold(tester);
    fake.state.running = true;

    await tester.tap(find.byType(Switch));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1500));
    await tester.pumpAndSettle();

    expect(fake.methods, contains('config.apply'),
        reason: '运行中改开关必须走 config.apply，不然要等下次启动才生效');
    final changes = fake.appliedChanges;
    expect(changes?.keys, contains('gold_shop_enabled'),
        reason: '发出去的必须是这批脏键，实得 $changes');
    expect(m.config['gold_shop_enabled'], isTrue);
    m.dispose();
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('有记录就显示时间，不再写「从未购买」', (tester) async {
    // 期望串从 epoch 反推（不写死字面时间，换机器换时区也不该假红）：
    // 界面格式约定 = 本地时区 yyyy-MM-dd HH:mm。
    String fmt(double sec) {
      final d = DateTime.fromMillisecondsSinceEpoch((sec * 1000).round());
      String two(int v) => v.toString().padLeft(2, '0');
      return '${d.year}-${two(d.month)}-${two(d.day)} ${two(d.hour)}:${two(d.minute)}';
    }

    const t10 = 1766280600.0; // 10 档上次购买；下次 = +7 天
    const t1 = 1766034300.0;  // 1 档下次可买（上次购买没有，来源是游戏内校准）

    final fake = _GoldFake();
    fake.stateReply = {
      'packs': {
        '10': {'last_purchase': t10, 'next_due': t10 + 7 * 86400, 'source': 'local'},
        '1': {'last_purchase': null, 'next_due': t1, 'source': 'game'},
      },
      'path': r'E:\fake\gold_shop.json',
      'error': null,
      'enabled': true,
    };
    await tester.binding.setSurfaceSize(const Size(1200, 6000));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final m = AppModel(fakeEngine: fake);
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pumpAndSettle();
    await m.reloadConfig();
    m.setPage(navIndexOf('设置'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('settings-row:开发者选项')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('developer-tab-gold')));
    await tester.pumpAndSettle();

    expect(find.text(fmt(t10 + 7 * 86400)), findsOneWidget, reason: '10 档下次可买');
    expect(find.text(fmt(t10)), findsOneWidget, reason: '10 档上次购买');
    expect(find.text(fmt(t1)), findsOneWidget, reason: '1 档下次可买');
    expect(find.text('从未购买'), findsOneWidget,
        reason: '只有 1 档的「上次购买」没记录，其余三处该是时间');
    expect(find.text(fmt(t10 + 86400)), findsNothing,
        reason: '10 档不许按 24 小时周期算（那是 1 档的周期）');
    m.dispose();
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('刷新按钮再问一次桥，状态文件读不出要明说', (tester) async {
    final (m: m, fake: fake) = await openGold(tester);
    final before = fake.stateCount;
    expect(before, greaterThan(0), reason: '进页面就该自己取一次状态');

    await tester.tap(find.byTooltip('刷新'));
    await tester.pumpAndSettle();
    expect(fake.stateCount, greaterThan(before), reason: '点刷新必须真的再问一次');

    // 坏文件：单例退空 schema 并带 error，界面不许假装「从未购买」
    fake.stateReply = {
      'packs': {
        '10': {'last_purchase': null, 'next_due': null, 'source': null},
        '1': {'last_purchase': null, 'next_due': null, 'source': null},
      },
      'path': r'E:\fake\gold_shop.json',
      'error': "JSONDecodeError('Expecting value')",
      'enabled': false,
    };
    await m.refreshGoldState();
    await tester.pumpAndSettle();
    expect(find.textContaining('状态文件读不出'), findsOneWidget);
    expect(m.goldState, isNotNull);
    m.dispose();
    await tester.pumpWidget(const SizedBox());
  });
}
