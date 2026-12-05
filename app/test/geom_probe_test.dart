// 打印总览页三个控件的窗口内分数坐标，供真点击脚本使用。
// 分数坐标必须是这台机器上真实渲染出来的，不能靠人肉估算：
// 之前一次 e2e 里 safe_click 只证明了"点在我们窗口上"，没证明"点中了那个按钮"。
// 用法：flutter test test/geom_probe_test.dart 2>&1 | grep GEOM
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';

void main() {
  testWidgets('导出控件分数坐标', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1180, 780));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final m = AppModel();
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();

    void emit(String label, Finder f) {
      final r = tester.getRect(f);
      final cx = r.center.dx / 1180.0;
      final cy = r.center.dy / 780.0;
      // ignore: avoid_print
      print('GEOM $label ${cx.toStringAsFixed(4)} ${cy.toStringAsFixed(4)} '
          'rect=${r.left.toStringAsFixed(1)},${r.top.toStringAsFixed(1)},'
          '${r.width.toStringAsFixed(1)}x${r.height.toStringAsFixed(1)}');
    }

    expect(find.text('本场统计'), findsOneWidget, reason: '起始应为总览页');
    emit('start', find.byIcon(Icons.play_arrow));
    emit('stop', find.byIcon(Icons.stop));
    emit('scan', find.byIcon(Icons.refresh));
    emit('close', find.byIcon(Icons.close));
    emit('logs', find.byIcon(Icons.terminal_outlined));
    emit('config', find.byIcon(Icons.tune_outlined));
    // 起始页就是总览，选中态用的是实心图标
    emit('overview', find.byIcon(Icons.dashboard));
  });

  testWidgets('导出配置页控件分数坐标', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1180, 780));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final m = AppModel();
    m.expandGroup = '塔台与延迟';
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    m.setPage(1);
    await tester.pumpAndSettle();

    // 只展开了「塔台与延迟」，所以第一个 Switch 就是"塔台自动续延"、
    // 第一个 Slider 就是"续延档位"、第一个 TextField 就是档位的数字框。
    // −/+ 步进按钮已经按规格 D3 彻底移除，这里不再导出它们的坐标。
    expect(find.text('塔台与延迟'), findsOneWidget);
    final sw = find.byType(Switch);
    final sl = find.byType(Slider);
    final tf = find.byType(TextField);
    expect(sw, findsOneWidget);
    expect(sl, findsOneWidget);
    expect(tf, findsOneWidget);
    // 这里不扫 Icons.add：整棵树上还有一个，来自设备列表的"添加"按钮
    // （各页在 IndexedStack 里都活着）。步进按钮是否删干净由
    // numeric_controls_test.dart 按 ValueKey 判，那才是无歧义的认法。
    void e2(String label, Finder f) {
      final r = tester.getRect(f);
      print('GEOM $label ${(r.center.dx / 1180).toStringAsFixed(4)} '
          '${(r.center.dy / 780).toStringAsFixed(4)} '
          '${r.width.toStringAsFixed(0)}x${r.height.toStringAsFixed(0)}');
    }
    e2('tower_switch', sw);
    e2('units_slider', sl);
    e2('units_box', tf);
    // 数字框要和滑条在同一行：两者行内中心对齐，比顶边会得到假失败
    //（框 40 高、滑条 44 高）。
    expect(tester.getCenter(sl).dy, tester.getCenter(tf).dy);
    m.dispose();
  });
}

// 配置页也要导出坐标：真机验收要"真的点那个开关"，不能靠估像素。
// 上一轮的教训就是 safe_click 只证明了"点在我们窗口上"，没证明"点中了那个按钮"。
