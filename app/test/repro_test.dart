import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';

void main() {
  testWidgets('换配色后侧栏是否还能点', (tester) async {
    final m = AppModel();
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    expect(find.text('本场统计'), findsOneWidget, reason: '起始应为总览页');

    // 复刻右上角 PopupMenuButton.onSelected 的 body（不依赖弹出层，测试画布装不下）
    m.seedName = '青绿';
    m.saveConfig();
    await tester.pump();          // busy=true 那一次重建
    await tester.pumpAndSettle();  // 让 saveConfig 的 await 走完
    debugPrint('换配色后 seedName=${m.seedName} page=${m.page} busy=${m.busy}');

    await tester.tap(find.byIcon(Icons.tune_outlined));
    await tester.pumpAndSettle();
    debugPrint('点侧栏后 page=${m.page}');
    expect(m.page, 1, reason: '★复现：换配色后点侧栏 page 没变');
    expect(find.text('改完自动保存；部分项要重启脚本才生效'), findsOneWidget,
        reason: '★复现：换配色后点侧栏页面没换');
    m.dispose();
  });
}
