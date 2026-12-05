import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/flclash_widgets.dart';

Future<ValueNotifier<Color>> _pumpPalette(
  WidgetTester tester,
  Color initial,
) async {
  final controller = ValueNotifier(initial);
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: Center(child: FlPalette(controller: controller)),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

void main() {
  testWidgets('点色环只改色相，保留饱和度与明度', (tester) async {
    final controller = await _pumpPalette(tester, const Color(0xFF3F51B5));
    final before = HSVColor.fromColor(controller.value);
    final origin = tester.getTopLeft(find.byType(FlPalette));

    // FlClash 的色环中线半径是 115；右侧点对应色相 0°。
    await tester.tapAt(origin + const Offset(240, 125));
    await tester.pump();

    final after = HSVColor.fromColor(controller.value);
    expect(after.hue, closeTo(0, 0.001));
    expect(after.saturation, closeTo(before.saturation, 0.001));
    expect(after.value, closeTo(before.value, 0.001));
  });

  testWidgets('拖中央方块调饱和度与明度，色相不变', (tester) async {
    final controller = await _pumpPalette(tester, const Color(0xFFFF0000));
    final origin = tester.getTopLeft(find.byType(FlPalette));
    final gesture = await tester.startGesture(origin + const Offset(125, 125));
    await gesture.moveTo(origin + const Offset(155, 105));
    await gesture.up();
    await tester.pump();

    // 250 画布、20 色环、8 间距：方块半宽 = (125 - 20 - 8) / sqrt(2)。
    final squareRadius = (125.0 - 20.0 - 8.0) / math.sqrt(2);
    final expectedSaturation = 0.5 + 15 / squareRadius;
    final expectedValue = 0.5 + 10 / squareRadius;
    expect(HSVColor.fromColor(controller.value).hue, closeTo(0, 0.001));
    expect(
      controller.value,
      HSVColor.fromAHSV(1, 0, expectedSaturation, expectedValue).toColor(),
      reason: '按方块半宽手算饱和度/明度，再与 8-bit 量化结果比较',
    );
  });

  testWidgets('移除色相滑条，取色画布保持 250×250', (tester) async {
    await _pumpPalette(tester, const Color(0xFF3F51B5));
    expect(find.byType(Slider), findsNothing, reason: '色相改由外圈连续色环控制，不再保留横向滑条');
    expect(tester.getSize(find.byType(FlPalette)), const Size(250, 250));
  });
}
