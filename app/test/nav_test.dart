// 钉住两个东西：
//  1) 导航赋值必须触发重建（曾经的 bug：只改 model.page 不 notifyListeners，点侧栏没反应）
//  2) Shell 必须被 AnimatedBuilder 包着 —— 只断言 page 索引的话，去掉那层包壳也测不出来，
//     所以这里断言的是"屏幕上真的换页了"。
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';

void main() {
  testWidgets('点侧栏会真的换页', (tester) async {
    final m = AppModel();
    // 与 _WoaAppState.build 同构
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();

    expect(find.text('本场统计'), findsOneWidget, reason: '起始应为总览页');

    await tester.tap(find.byIcon(Icons.tune_outlined));
    await tester.pumpAndSettle();
    expect(m.page, 1);
    expect(find.text('改完自动保存；部分项要重启脚本才生效'), findsOneWidget,
        reason: '配置页没渲染出来：Shell 没随 model 重建');
    expect(find.text('本场统计'), findsNothing);

    await tester.tap(find.byIcon(Icons.swap_horiz_outlined));
    await tester.pumpAndSettle();
    expect(m.page, navIndexOf('轮转'));
    expect(find.text('轮转计划'), findsOneWidget, reason: '轮转页没渲染出来');

    await tester.tap(find.byIcon(Icons.terminal_outlined));
    await tester.pumpAndSettle();
    expect(m.page, navIndexOf('日志'));
    expect(find.textContaining('行（缓冲上限'), findsOneWidget);

    // 「关于」不再是侧栏页：它是设置页里的一个子页，侧栏只留这五项。
    expect(find.byIcon(Icons.info_outline), findsNothing, reason: '关于页入口不该在侧栏');
    expect(m.page, navIndexOf('日志'));

    await tester.tap(find.byIcon(Icons.dashboard_outlined));
    await tester.pumpAndSettle();
    expect(m.page, 0);
    expect(find.text('本场统计'), findsOneWidget);
    m.dispose();
  });

  testWidgets('深浅色与配色切换会重建', (tester) async {
    final m = AppModel();
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    final before = Theme.of(tester.element(find.text('总览').first)).brightness;
    m.dark = !m.dark;
    m.poke();
    await tester.pumpAndSettle();
    final after = Theme.of(tester.element(find.text('总览').first)).brightness;
    expect(after, isNot(before), reason: '切深浅色后主题亮度没变');
    m.dispose();
  });
}
