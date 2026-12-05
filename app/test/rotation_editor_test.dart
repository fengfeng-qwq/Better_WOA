import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/design.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// T9 轮转表：增删改一段会不会按"整张表"落进那一个键、顺序对不对、越界夹不夹。
///
/// 规格要的三条逐条对上：增删一行 → payload 里 airport_rotation 长度变化 /
/// 分钟越界被夹住 / 上移下移顺序正确。
/// 再加两条规格没写但同样会咬人的：
///   · 打字中途不许落盘 —— 一行里三个框，逐字符提交会把还没打完的 'H' 当成一段发出去
///   · 「机场轮转」关着时整张表点不动（沿用从属项的既有做法），开着才编辑得动
///   · 合计分钟只数形状对的行 —— 报一个比真能转的更大的数，比不报更难查
class _FakeEngine extends EngineClient {
  _FakeEngine({this.seed});
  final calls = <MapEntry<String, Map<String, Object?>?>>[];
  final toasts = <String>[];
  Map<String, Object?>? seed;

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.load') return {'data': seed ?? {}};
    if (method == 'config.save') return {'path': 'fake/config.json'};
    if (method == 'config.apply') {
      // 回包形状照桥那份：applied/unknown_key 是列表，needs_restart/errors 是字典
      // （bridge/bridge.py:365）。写成列表的话，AppModel._flushConfig 会在这里
      // 抛类型错，而真桥永远不会 —— 那是测试替身在骗人。
      final ch = (params?['changes'] as Map?)?.cast<String, Object?>() ?? {};
      return {
        'applied': ch.keys.toList(),
        'needs_restart': {},
        'unknown_key': [],
        'errors': {}
      };
    }
    return {'ok': true};
  }

  /// 最后一次 config.save 的 data —— 脏键合并那一趟
  Map<String, Object?>? lastSave() {
    for (final c in calls.reversed) {
      if (c.key == 'config.save') {
        return (c.value?['data'] as Map?)?.cast<String, Object?>();
      }
    }
    return null;
  }
}

Future<(_FakeEngine, AppModel)> boot(WidgetTester tester,
    {Map<String, Object?>? seed}) async {
  // 视口要够高：ListView 只把视口附近的分组挂进元素树，默认 800x600 下这一组根本
  // 不存在，find 拿到 0 个会被读成"控件没做出来"（那是假阴性，不是失败）
  await tester.binding.setSurfaceSize(const Size(1180, 2600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final e = _FakeEngine(seed: seed);
  e.state.running = true;
  final m = AppModel(fakeEngine: e);
  m.onToast = (s) => e.toasts.add(s);
  m.onStatus = (s) => e.toasts.add(s);
  m.expandGroup = '机场与轮转';
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  // WoaRoot 不替谁 boot：配置要自己取一次，否则 seed 根本进不到 model 里，
  // 表就永远是空的（那会被读成"控件没做出来"）
  await m.reloadConfig();
  m.setPage(navIndexOf('轮转'));
  await tester.pumpAndSettle();
  await tester.pump(const Duration(milliseconds: 500));
  return (e, m);
}

/// 越过 400ms 防抖并等异步回包落地
Future<void> flushed(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 500));
  await tester.pumpAndSettle();
}

Future<void> enableRotation(WidgetTester tester) async {
  await tester.tap(find.byKey(const ValueKey('switch:airport_rotation_enabled')));
  await flushed(tester);
}

/// 分钟那一格：外层是个 SizedBox（键在它上面），要往下找到框才能输入
Finder minBox(int i) => find.descendant(
    of: find.byKey(ValueKey('rot-min-$i')), matching: find.byType(TextField));

/// 回车 = 提交。这条路径就是"失焦才写"的测试替身。
Future<void> typeAndSubmit(WidgetTester tester, Finder field, String text) async {
  await tester.enterText(field, text);
  await tester.pump();
  await tester.testTextInput.receiveAction(TextInputAction.done);
  await flushed(tester);
}

List<Map<String, Object?>> read(AppModel m) =>
    ((m.config['airport_rotation'] ?? []) as List).cast<Map<String, Object?>>();

void main() {
  testWidgets('开关关着时整张表点不动，但看得见去哪儿填', (tester) async {
    final (_, m) = await boot(tester);
    expect(find.byKey(const ValueKey('rot-add')), findsOneWidget,
        reason: '关着也要看得见这张表，否则用户不知道去哪儿填轮转');
    expect(find.text('还没有段。至少填两行，轮换才会真的动。'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('rot-add')), warnIfMissed: false);
    await flushed(tester);
    expect(find.byKey(const ValueKey('rot-code-0')), findsNothing,
        reason: '「机场轮转」没开时整行是灰的（IgnorePointer），点加一段不该长出一段');
    expect(m.config['airport_rotation'], isNot(contains(isNotNull)),
        reason: '灰掉的那一项一个字都不许写进配置');
    expect(find.textContaining('先打开上面的'), findsOneWidget,
        reason: '关着时右栏不能摆一个点不动的"加一段"');
    await enableRotation(tester);
    expect(find.byKey(const ValueKey('rot-add-empty')), findsOneWidget,
        reason: '开了之后空表要给出可点的入口');
    expect(find.textContaining('先打开上面的'), findsNothing);
    m.dispose(); // 日志那枚 120ms 周期定时器：不 dispose 就报 pending timer
  });

  testWidgets('加两行填上三字码：payload 从空表变成两段，打字中途不落盘',
      (tester) async {
    final (e, m) = await boot(tester);
    await enableRotation(tester);
    await tester.tap(find.byKey(const ValueKey('rot-add')));
    await flushed(tester);
    expect(find.byKey(const ValueKey('rot-code-0')), findsOneWidget);
    expect(read(m), isEmpty,
        reason: '没填码的行还不算一段，不许交 [{airport: \'\'}] 给引擎');

    await tester.enterText(find.byKey(const ValueKey('rot-code-0')), 'ZRH');
    await flushed(tester);
    expect(read(m), isEmpty,
        reason: '还没回车/失焦就提交会把中间态发出去（打一半的 H 也算一段）');

    await tester.testTextInput.receiveAction(TextInputAction.done);
    await flushed(tester);
    await tester.tap(find.byKey(const ValueKey('rot-add')));
    await flushed(tester);
    await typeAndSubmit(tester, find.byKey(const ValueKey('rot-code-1')), 'hkg');

    expect([for (final s in read(m)) s['airport']], ['ZRH', 'HKG'],
        reason: '小写要落成三字码的大写形状（实得 ${read(m)}）');
    final saved = e.lastSave()!;
    expect(saved.containsKey('airport_rotation'), isTrue,
        reason: 'config.save 走的还是那条脏键合并路径（实得 $saved）');
    expect((saved['airport_rotation'] as List).length, 2);
    expect(find.text('2 段 · 60 分钟'), findsOneWidget,
        reason: '新加的一段默认 30 分钟，两段合计要写在界面上');
    expect(find.byKey(const ValueKey('rot-timeline')), findsOneWidget,
        reason: '两段都能用才画一轮时间轴');
    expect(find.byKey(const ValueKey('rot-tl-0')), findsOneWidget);
    expect(find.byKey(const ValueKey('rot-tl-1')), findsOneWidget);
    m.dispose();
  });

  testWidgets('分钟越界被夹住：99999 只按 1440，1 只按 5', (tester) async {
    final (_, m) = await boot(tester, seed: {
      'airport_rotation_enabled': true,
      'airport_rotation': [
        {'airport': 'ZRH', 'minutes': 45}
      ]
    });
    await flushed(tester);
    expect(minBox(0), findsOneWidget, reason: '已有一段的表要读得出来');
    expect(tester.widget<TextField>(minBox(0)).controller!.text, '45',
        reason: 'seed 的 45 分钟要落在框里，不是显示成默认值');

    await typeAndSubmit(tester, minBox(0), '99999');
    expect(read(m)[0]['minutes'], 1440, reason: '超上限要夹到 1440（实得 ${read(m)[0]}）');

    await typeAndSubmit(tester, minBox(0), '1');
    expect(read(m)[0]['minutes'], 5,
        reason: '低于 5 分钟的一段会被引擎整条丢掉，界面上就该夹住而不是写下去');

    await typeAndSubmit(tester, minBox(0), 'abc');
    expect(read(m)[0]['minutes'], 5,
        reason: '打了一半又失焦：回到一个合法值，不许把 config 写成 null/字符串');
    m.dispose();
  });

  testWidgets('上移下移改的是顺序本身，payload 跟着换', (tester) async {
    final (_, m) = await boot(tester, seed: {
      'airport_rotation_enabled': true,
      'airport_rotation': [
        {'airport': 'ZRH', 'minutes': 45},
        {'airport': 'HKG', 'minutes': 30},
        {'airport': 'INN', 'minutes': 20}
      ]
    });
    await flushed(tester);
    List<String> order() => [for (final s in read(m)) '${s['airport']}'];
    expect(order(), ['ZRH', 'HKG', 'INN']);
    expect(tester.widget<IconButton>(find.byKey(const ValueKey('rot-up-0'))).onPressed,
        isNull, reason: '首行没有上面，上移必须灰掉');
    // 详情只画选中那段：要判末行，得先把它选中
    await tester.tap(find.byKey(const ValueKey('rot-row-2')));
    await tester.pump();
    expect(tester.widget<IconButton>(find.byKey(const ValueKey('rot-down-2'))).onPressed,
        isNull, reason: '末行没有下面，下移必须灰掉');

    await tester.tap(find.byKey(const ValueKey('rot-row-0')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('rot-down-0')));
    await flushed(tester);
    expect(order(), ['HKG', 'ZRH', 'INN'], reason: '第一行下移一位（实得 ${order()}）');

    await tester.tap(find.byKey(const ValueKey('rot-row-2')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('rot-up-2')));
    await flushed(tester);
    expect(order(), ['HKG', 'INN', 'ZRH'], reason: '末行上移一位');
    expect([for (final s in read(m)) s['minutes']], [30, 20, 45],
        reason: '分钟要跟着行一起走，换了序不许把值留在原位');
    m.dispose();
  });

  testWidgets('删一段只少那一段，合计跟着变', (tester) async {
    final (e, m) = await boot(tester, seed: {
      'airport_rotation_enabled': true,
      'airport_rotation': [
        {'airport': 'ZRH', 'minutes': 45},
        {'airport': 'HKG', 'minutes': 30},
        {'airport': 'INN', 'minutes': 20}
      ]
    });
    await flushed(tester);
    // 行选中才出详情，删除按钮在详情里
    await tester.tap(find.byKey(const ValueKey('rot-row-1')));
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('rot-del-1')));
    await flushed(tester);
    expect([for (final s in read(m)) s['airport']], ['ZRH', 'INN'],
        reason: '删中间那一段，前后都要留着');
    expect(find.byKey(const ValueKey('rot-code-1')), findsOneWidget,
        reason: '只剩两行时第二行还在，不能多删一行');
    expect((e.lastSave()!['airport_rotation'] as List).length, 2);
    expect(find.text('2 段 · 65 分钟'), findsOneWidget);
    m.dispose();
  });

  testWidgets('三字码形状不对就当场说，且不进合计', (tester) async {
    final (_, m) = await boot(tester, seed: {
      'airport_rotation_enabled': true,
      'airport_rotation': [
        {'airport': 'ZRH', 'minutes': 45},
        {'airport': 'HKG', 'minutes': 30}
      ]
    });
    await flushed(tester);
    await tester.enterText(find.byKey(const ValueKey('rot-code-0')), 'ZH');
    await tester.pump();
    expect(find.text('要 3 个字母'), findsOneWidget, reason: '回车之前就该看得见"这行不成一段"');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await flushed(tester);
    expect([for (final s in read(m)) s['airport']], ['ZH', 'HKG'],
        reason: '界面不替用户偷偷删掉写坏的那一行 —— 原样交回去，引擎自己按形状丢');
    expect(find.text('1 段 · 30 分钟'), findsOneWidget,
        reason: '合计只数形状对的行，否则报的分钟数比真能转起来的还多');
    expect(find.byKey(const ValueKey('rot-timeline')), findsNothing,
        reason: '只有一段能用，时间轴没有意义');
    m.dispose();
  });

  testWidgets('拖左边手柄能换顺序，payload 跟着换', (tester) async {
    final (_, m) = await boot(tester, seed: {
      'airport_rotation_enabled': true,
      'airport_rotation': [
        {'airport': 'ZRH', 'minutes': 45},
        {'airport': 'HKG', 'minutes': 30},
        {'airport': 'INN', 'minutes': 20}
      ]
    });
    await flushed(tester);
    List<String> order() => [for (final s in read(m)) '${s['airport']}'];
    expect(find.byKey(const ValueKey('rot-drag-0')), findsOneWidget,
        reason: '每行都要有拖动手柄');

    // 往下拖过一整行多一点（行高约 50~60），落到第二行后面。
    final g = await tester.startGesture(
        tester.getCenter(find.byKey(const ValueKey('rot-drag-0'))));
    await tester.pump(kPressTimeout);
    await g.moveBy(const Offset(0, 110));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await g.up();
    await tester.pumpAndSettle();
    expect(order(), ['HKG', 'ZRH', 'INN'],
        reason: '拖第一行往下一格（实得 ${order()}）');
    expect([for (final s in read(m)) s['minutes']], [30, 45, 20],
        reason: '分钟要跟着行一起走');
    m.dispose();
  });

  test('轮转表这两项的文案过得了"给用户看"那道检查', () {
    // 自动化那半边由 copy_is_user_facing_test 全场扫，这里只钉一件事：
    // 依赖别的开关的项目，被依赖的键必须真的存在（写错一个字母就是永远灰着）
    final fields = {
      for (final g in configGroups) for (final f in g.fields) f.key: f
    };
    final rot = fields['airport_rotation']!;
    expect(rot.dependsOn, 'airport_rotation_enabled');
    expect(fields.containsKey(rot.dependsOn), isTrue);
    expect(rot.min, 5, reason: '引擎 MIN_MINUTES=5，界面上的钳制必须同一条');
    expect(rot.max, 1440);
  });
}
