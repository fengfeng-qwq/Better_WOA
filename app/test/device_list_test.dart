// 钉住设备列表的数据形状。桥侧 AdbController.scan_devices() 返回的是序列号
// 字符串数组，UI 曾经按 {'serial': ...} 对象数组解析 —— 结果下拉框永远是空的，
// 而界面又确实"看起来正常"，只有真点一次启动才暴露。所以这条契约要有测试。
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';

void main() {
  testWidgets('设备下拉框按字符串序列号渲染', (tester) async {
    final m = AppModel();
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();

    m.devices = const ['127.0.0.1:7555', 'emulator-5554'];
    m.poke();
    await tester.pump();

    expect(find.text('选择设备'), findsOneWidget);

    await tester.tap(find.byType(DropdownButton<String>));
    await tester.pumpAndSettle();
    expect(find.text('127.0.0.1:7555'), findsWidgets);
    expect(find.text('emulator-5554'), findsWidgets);

    // 选中后下拉框要显示同一个值（value 与 items 的匹配方式）
    await tester.tap(find.text('127.0.0.1:7555').last);
    await tester.pumpAndSettle();
    expect(m.selectedDevice, '127.0.0.1:7555');
    expect(find.text('选择设备'), findsNothing);
    m.dispose();
  });
}
