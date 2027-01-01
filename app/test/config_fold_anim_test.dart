// 配置页分组折叠的动画：证明"有动画"而不是"看起来像有"。
//
// 判据必须是动画进行中的中间值 —— 截图抓不到 240ms 里的那一帧，pumpAndSettle
// 之后看到的是终态，而终态和"硬切"长得一模一样。所以这里推进 60ms 就量
// SizeTransition 的 sizeFactor：硬切的话它只会是 0 或 1。
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/design.dart';
import 'package:woa_better/main.dart';

Future<AppModel> _openConfigPage(WidgetTester tester, String group) async {
  await tester.binding.setSurfaceSize(const Size(1180, 2600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel();
  m.expandGroup = group;
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  final g = configGroups.firstWhere((x) => x.title == group);
  m.setPage(navIndexOf(g.page == 'settings'
      ? '设置'
      : g.page == 'rotation'
          ? '轮转'
          : '配置'));
  await tester.pumpAndSettle();
  return m;
}

Finder _tileOf(String group) => find.widgetWithText(ListTile, group);

/// 这一组自己的那张卡片（收起的组内容不在树里，所以不能靠 .first 猜）
Finder _cardOf(String group) =>
    find.ancestor(of: _tileOf(group), matching: find.byType(Card)).first;

Finder _foldOf(String group) =>
    find.descendant(of: _cardOf(group), matching: find.byType(SizeTransition));

void main() {
  testWidgets('收起态：内容真的移出树，不是留在树里被裁成 0 高', (tester) async {
    final m = await _openConfigPage(tester, '任务与航线');
    // 只展开了一组。收起的组要是把控件留在树里，按类型认控件的用例会全乱
    // （geom_probe_test.dart 正是靠"只展开了一组"认第一个 Switch）
    expect(find.byType(Switch).evaluate().length, greaterThan(0));
    for (final g in configGroups.where((x) => x.page == 'config')) {
      if (g.title == '任务与航线') continue;
      expect(_foldOf(g.title), findsNothing,
          reason: '收起的「${g.title}」不该有 SizeTransition 挂着内容');
    }
    m.dispose();
  });

  testWidgets('展开过程中有中间帧：sizeFactor 落在 0 与 1 之间', (tester) async {
    final m = await _openConfigPage(tester, '任务与航线');
    await tester.tap(_tileOf('塔台与延迟'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 60));
    final mid = tester.widget<SizeTransition>(_foldOf('塔台与延迟')).sizeFactor.value;
    expect(mid, greaterThan(0), reason: '60ms 时应该已经长出来一些');
    expect(mid, lessThan(1), reason: '硬切会直接给 1 —— 拿到 $mid 说明没有动画');
    await tester.pumpAndSettle();
    expect(tester.widget<SizeTransition>(_foldOf('塔台与延迟')).sizeFactor.value, 1,
        reason: '终态必须完全展开');
    m.dispose();
  });

  testWidgets('收起过程中内容仍在树里被裁，而不是瞬间消失', (tester) async {
    final m = await _openConfigPage(tester, '塔台与延迟');
    final before = find.byType(Switch).evaluate().length;
    expect(before, greaterThan(0), reason: '这组里本来就有开关');
    await tester.tap(_tileOf('塔台与延迟'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 60));
    expect(find.byType(Switch).evaluate().length, before,
        reason: '收起途中开关还得在树里（只是被裁），否则观感是内容瞬间消失');
    final mid = tester.widget<SizeTransition>(_foldOf('塔台与延迟')).sizeFactor.value;
    expect(mid, greaterThan(0), reason: '还在缩，不该已经是 0');
    expect(mid, lessThan(1), reason: '不该一帧就缩完');
    await tester.pumpAndSettle();
    expect(find.byType(Switch).evaluate().length, 0,
        reason: '完全收起后必须真的移出树');
    m.dispose();
  });

  testWidgets('箭头是旋转而不是换图标', (tester) async {
    final m = await _openConfigPage(tester, '任务与航线');
    // 自始至终只有 expand_more：换成 expand_less/expand_more 就是硬切
    expect(find.byIcon(Icons.expand_more), findsWidgets);
    expect(find.byIcon(Icons.expand_less), findsNothing);

    double cosOf(String group) {
      final t = tester.widget<Transform>(find
          .descendant(of: _tileOf(group), matching: find.byType(Transform))
          .first);
      return t.transform.getRotation().entry(0, 0);
    }

    // 起始：「任务与航线」展开着（转满半圈），「塔台与延迟」收着（没转）
    expect(cosOf('任务与航线'), closeTo(-1, 1e-6),
        reason: '展开态应转满 180°（cos = -1）');
    expect(cosOf('塔台与延迟'), closeTo(1, 1e-6),
        reason: '收起态应为 0°（cos = 1）');

    await tester.tap(_tileOf('塔台与延迟'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 60));
    final mid = cosOf('塔台与延迟');
    expect(mid, isNot(closeTo(1, 1e-6)), reason: '不该已经转到位（那等于换图标）');
    expect(mid, isNot(closeTo(-1, 1e-6)), reason: '也不该原地不动');

    await tester.pumpAndSettle();
    expect(cosOf('塔台与延迟'), closeTo(-1, 1e-6),
        reason: '展开完成后应转满 180°');
    expect(cosOf('任务与航线'), closeTo(-1, 1e-6),
        reason: '另一组的箭头不受影响');
    m.dispose();
  });

  testWidgets('开关行 hover 区域铺满卡片左右，文字仍留 16px 内边距', (tester) async {
    final m = await _openConfigPage(tester, '任务与航线');
    final cardRect = tester.getRect(_cardOf('任务与航线'));
    final tileFinder =
        find.widgetWithText(SwitchListTile, '加成地勤');
    final tileRect = tester.getRect(tileFinder);
    expect(tester.widget<SwitchListTile>(tileFinder).contentPadding,
        const EdgeInsets.symmetric(horizontal: 16));
    expect(tileRect.left, closeTo(cardRect.left, 1.5),
        reason: '开关行左缘应贴到卡片左缘，hover 底色才能铺满');
    expect(tileRect.right, closeTo(cardRect.right, 1.5),
        reason: '开关行右缘应贴到卡片右缘');
    final labelRect =
        tester.getRect(find.descendant(of: tileFinder, matching: find.text('加成地勤')));
    expect(labelRect.left, closeTo(tileRect.left + 16, 0.5),
        reason: '文字缩进保持 16px，不因去掉外层 Padding 而左移');
    m.dispose();
  });
}
