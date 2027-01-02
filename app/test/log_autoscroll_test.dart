import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// T1：日志自动滚动不许抢用户的位置。
///
/// 病灶是「只要开了自动滚动，每次 build 都 jumpTo(底部)」，而日志每 ~120ms 就来一行
/// —— 用户往上翻一眼就被下一行拽回去。现在跟不跟由「视图是否真的贴着底」决定，
/// 不跟时右下角浮一枚「↓ N 行新日志」，右上那枚按钮语义变成「回到底部并恢复跟随」。
class _FakeEngine extends EngineClient {
  _FakeEngine();
  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async =>
      {'ok': true};
}

Future<AppModel> openLog(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(1180, 900));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: _FakeEngine());
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  m.setPage(navIndexOf('日志'));
  await tester.pumpAndSettle();
  return m;
}

/// 灌 n 行并让面板重建（面板靠合并通知重建，没 boot 起来时那条链不存在，要手动 poke）。
Future<void> feed(WidgetTester tester, AppModel m, int n, int from) async {
  for (var i = 0; i < n; i++) {
    m.engine.note('流水行 ${from + i}');
  }
  m.poke();
  await tester.pumpAndSettle();
}

/// ListView 自己往下建 Scrollable，所以从 ListView 的 element 往上找祖先会落空
/// （`Scrollable.of` 直接断言失败）。要拿位移就得取它**后代**那个 Scrollable 的 state。
ScrollPosition _pos(WidgetTester t) => t
    .state<ScrollableState>(find
        .descendant(of: find.byType(ListView), matching: find.byType(Scrollable))
        .first)
    .position;

double _offset(WidgetTester t) => _pos(t).pixels;

double _max(WidgetTester t) => _pos(t).maxScrollExtent;

void main() {
  testWidgets('灌满之后跟着走：视图停在底部', (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    expect(_max(tester), greaterThan(0), reason: '没有可滚的距离，这个用例就没有区分度');
    expect(_offset(tester), closeTo(_max(tester), 24),
        reason: '默认跟随时应停在底部');
    expect(find.byKey(const ValueKey('log-jump-latest')), findsNothing,
        reason: '在底部就不该出现「N 行新日志」');
    m.dispose();
  });

  testWidgets('拖到中间后再来 50 行：位置一动不动，chip 报出落下多少行',
      (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    await tester.drag(find.byType(ListView), const Offset(0, 600));
    await tester.pumpAndSettle();
    final parked = _offset(tester);
    expect(parked, lessThan(_max(tester) - 24),
        reason: '拖拽没生效的话，后面「不许动」这条断言就是假的');

    await feed(tester, m, 50, 201);
    expect(_offset(tester), parked,
        reason: '新日志把用户看的位置拽走了 —— 这正是 T1 要修的病');
    final chip = find.byKey(const ValueKey('log-jump-latest'));
    expect(chip, findsOneWidget);
    expect(find.text('↓ 50 行新日志'), findsOneWidget,
        reason: 'chip 要报出落下的行数，否则用户不知道该不该回去');
    m.dispose();
  });

  testWidgets('点 chip 一步回底并恢复跟随（之后再来日志继续跟）',
      (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    await tester.drag(find.byType(ListView), const Offset(0, 600));
    await tester.pumpAndSettle();
    await feed(tester, m, 50, 201);

    await tester.tap(find.byKey(const ValueKey('log-jump-latest')));
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24), reason: '点 chip 没回到底部');
    expect(find.byKey(const ValueKey('log-jump-latest')), findsNothing);

    await feed(tester, m, 30, 251);
    expect(_offset(tester), closeTo(_max(tester), 24),
        reason: '恢复跟随之后再来日志必须继续贴着底');
    m.dispose();
  });

  testWidgets('右上按钮=回到底部并恢复跟随，不是开关', (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    await tester.drag(find.byType(ListView), const Offset(0, 600));
    await tester.pumpAndSettle();
    final btn = find.byKey(const ValueKey('log-follow'));
    expect(btn, findsOneWidget);
    expect(tester.widget<IconButton>(btn).isSelected, isFalse,
        reason: '已经离开底部了，按钮不该还显示"正在跟随"');
    await tester.tap(btn);
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24), reason: '点按钮没回到底部');
    expect(tester.widget<IconButton>(btn).isSelected, isTrue);
    // 再点一次：已经在底部且跟随中，语义上仍是"保持跟随"，不许把视图弹走
    await tester.tap(btn);
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24));
    m.dispose();
  });

  testWidgets('拖选不改跟随状态：选中文字不该把视图弹走或关掉跟随',
      (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    final line = find.textContaining('流水行 199', findRichText: true);
    expect(line, findsOneWidget);
    final box = tester.getRect(line);
    await tester.dragFrom(box.center, const Offset(60, 0));
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24),
        reason: '横向拖选被当成滚动，把用户从底部拽走了');
    m.dispose();
  });

  testWidgets('轻蹭几行不脱钩：松手后仍回到跟随', (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    await tester.drag(find.byType(ListView), const Offset(0, 58));
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24),
        reason: '停在 4 行死区内，松手后应回到跟随贴底（旧 24px 阈值下这里会脱钩）');
    expect(find.byKey(const ValueKey('log-jump-latest')), findsNothing);
    m.dispose();
  });

  testWidgets('向上滚超过 4 行脱钩，之后位置不动、chip 报行数', (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    await tester.drag(find.byType(ListView), const Offset(0, 120));
    await tester.pumpAndSettle();
    final parked = _offset(tester);
    expect(parked, lessThan(_max(tester) - 72),
        reason: '拖拽没滚出 4 行死区，后续断言没有区分度');

    await feed(tester, m, 30, 201);
    expect(_offset(tester), parked, reason: '脱钩后新日志不许把位置拽走');
    expect(find.text('↓ 30 行新日志'), findsOneWidget);
    m.dispose();
  });

  testWidgets('自己把页面滚回最下面一行：不点按钮也恢复跟随', (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    await tester.drag(find.byType(ListView), const Offset(0, 600));
    await tester.pumpAndSettle();
    await feed(tester, m, 30, 201);
    expect(_offset(tester), lessThan(_max(tester) - 72));

    await tester.drag(find.byType(ListView), const Offset(0, -600));
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24),
        reason: '滚到底部后应自动恢复贴底');
    expect(find.byKey(const ValueKey('log-jump-latest')), findsNothing);

    await feed(tester, m, 20, 231);
    expect(_offset(tester), closeTo(_max(tester), 24),
        reason: '自动恢复跟随之后，再来日志必须继续贴着底');
    m.dispose();
  });

  testWidgets('用户正在滚动时日志到达不抢位置（防慢滚被拽回）', (tester) async {
    final m = await openLog(tester);
    await feed(tester, m, 200, 1);
    await tester.drag(find.byType(ListView), const Offset(0, 58));
    // 不 pumpAndSettle：150ms 空闲计时器还没到，此刻仍算「用户正在滚」
    final parked = _offset(tester);
    expect(parked, lessThan(_max(tester) - 24));
    m.engine.note('滚动中到达的行');
    m.poke();
    await tester.pump(const Duration(milliseconds: 16));
    expect(_offset(tester), closeTo(parked, 1),
        reason: '滚动期间新日志把用户拽回底部，慢滚永远逃不出死区');

    // 松手停 150ms 后，因为还在 4 行死区内，恢复跟随回到底部
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24));
    m.dispose();
  });

  testWidgets('主界面紧凑日志同样应用死区与滚回恢复', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1180, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final m = AppModel(fakeEngine: _FakeEngine());
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: AnimatedBuilder(
                animation: m,
                builder: (_, _) => LogView(model: m, compact: true)))));
    await tester.pump();
    await feed(tester, m, 200, 1);
    expect(_offset(tester), closeTo(_max(tester), 24), reason: '紧凑日志默认应贴底');

    // 紧凑行高 16px：死区 64px。滚 80px 应脱钩
    await tester.drag(find.byType(ListView), const Offset(0, 100));
    await tester.pumpAndSettle();
    final parked = _offset(tester);
    expect(parked, lessThan(_max(tester) - 64),
        reason: '紧凑视图滚出 4 行死区后应脱钩');
    await feed(tester, m, 20, 201);
    expect(_offset(tester), parked, reason: '紧凑视图脱钩后新日志不许拽走位置');

    // 滚回底部自动恢复跟随
    await tester.drag(find.byType(ListView), const Offset(0, -600));
    await tester.pumpAndSettle();
    expect(_offset(tester), closeTo(_max(tester), 24));
    await feed(tester, m, 10, 221);
    expect(_offset(tester), closeTo(_max(tester), 24));
    m.dispose();
  });
}
