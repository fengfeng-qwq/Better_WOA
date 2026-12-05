// 设置界面三条诉求的**行为**测试 —— 比截图硬：截图只能证明"看着像"，
// 这里证明"拖/打出来的值就是那个值"。
// 1) 滑条必须吸附到整数格，且必须能落到任意精确值（数字框）
// 2) 该选的必须是选择器，不是让人拼写的文本框
// 3) 开关没打开时，它管的从属项不能看起来可改
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/design.dart';
import 'package:woa_better/main.dart';

Future<AppModel> _openGroup(WidgetTester tester, String group) async {
  // 视口必须够高：ListView 的 Sliver 只把视口附近的分组挂进元素树，
  // 默认 800x600 下第 9 组「外观」根本不存在，find 会得到 0 —— 那是测试的假阴性
  await tester.binding.setSurfaceSize(const Size(1180, 2600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel();
  m.expandGroup = group;
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  // 组已经按 page 分到三个页上了：从定义里查出它属于哪页，别写死 setPage(1)
  final g = configGroups.firstWhere((x) => x.title == group);
  m.setPage(navIndexOf(g.page == 'settings'
      ? '设置'
      : g.page == 'rotation'
          ? '轮转'
          : '配置'));
  await tester.pumpAndSettle();
  if (g.page == 'settings') {
    // 设置主页是入口行：点进子页才看得见控件
    await tester.tap(find.byKey(ValueKey('settings-row:${g.title}')));
    await tester.pumpAndSettle();
  }
  return m;
}

void main() {
  testWidgets('配置页滑条吸附到整数格（不再是连续滑条）', (tester) async {
    final m = await _openGroup(tester, '任务与航线');
    final s = tester.widget<Slider>(
        find.byKey(const ValueKey('slider:route_back_minutes')));
    // 原来没设 divisions：连续滑条停在哪儿都不确定，读数却显示取整后的值，
    // 两者永远对不上 —— 这就是"拖不到一个适合的数"的成因
    expect(s.divisions, isNotNull, reason: '滑条没设 divisions');
    expect(s.divisions, (s.max - s.min).round());
    expect(s.min, 1);
    expect(s.max, 30);

    // 拖到中点：落点必须是格点上的整数，不能是 15.4 之类
    final box = tester.getRect(find.byKey(const ValueKey('slider:route_back_minutes')));
    await tester.tapAt(Offset(box.center.dx, box.center.dy));
    await tester.pump();
    final v = m.config['route_back_minutes'];
    expect(v, isA<int>(), reason: '存进去的必须是整数');
    expect((v as int) % 1, 0);
    m.dispose();
  });

  testWidgets('数字框能落到任意精确值，越界才收敛', (tester) async {
    final m = await _openGroup(tester, '任务与航线');
    // 17 不在默认值上，必须能精确填入
    await tester.enterText(
        find.byKey(const ValueKey('int:route_back_minutes')), '17');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pump();
    expect(m.config['route_back_minutes'], 17);

    // 越界：夹回界面边界，而不是把怪值写进配置
    await tester.enterText(
        find.byKey(const ValueKey('int:route_back_minutes')), '99999');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pump();
    expect(m.config['route_back_minutes'], 30,
        reason: '界面这一档最大 30 分钟，越界必须收敛到边界');

    // 打了一半又失焦：回到模型值，不能把配置写成空/0
    await tester.enterText(
        find.byKey(const ValueKey('int:route_back_minutes')), '-');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pump();
    expect(m.config['route_back_minutes'], 30);
    m.dispose();
  });

  testWidgets('区间弹窗拒绝下限大于上限，不写坏配置', (tester) async {
    final m = await _openGroup(tester, '防检测设置');
    m.config['slide_min'] = 100;
    m.config['slide_max'] = 500;
    m.poke();
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('settings-field:slide_min')));
    await tester.pumpAndSettle();
    final inputs = find.byType(TextField);
    await tester.enterText(inputs.at(0), '500');
    await tester.enterText(inputs.at(1), '200');
    await tester.tap(find.text('确定'));
    await tester.pumpAndSettle();
    expect(find.text('下限不能大于上限'), findsOneWidget);
    expect(m.config['slide_min'], 100);
    expect(m.config['slide_max'], 500);
    m.dispose();
  });

  testWidgets('主题模式是三块选择，不是让人拼写的下拉框', (tester) async {
    final m = await _openGroup(tester, '外观');
    expect(find.byKey(const ValueKey('theme-mode:dark')), findsOneWidget);
    expect(find.byKey(const ValueKey('theme-mode:system')), findsOneWidget);
    expect(find.byKey(const ValueKey('enum:theme_mode')), findsNothing,
        reason: '外观子页已换成模式块，不该再有旧的下拉控件');
    await tester.tap(find.byKey(const ValueKey('theme-mode:dark')));
    await tester.pumpAndSettle();
    expect(m.config['theme_mode'], 'dark');
    // 配置页改了主题必须立刻反映到界面，而不是等重启
    expect(m.themeMode, 'dark');
    expect(m.dark, isTrue);
    m.dispose();
  });

  testWidgets('开关关着时，它管的从属项不可交互', (tester) async {
    final m = await _openGroup(tester, '塔台与延迟');
    m.config['auto_delay_enabled'] = false;
    m.poke();
    await tester.pumpAndSettle();
    expect(_gated(tester), isTrue,
        reason: '续延档位应在"塔台自动续延"关着时灰掉');

    m.config['auto_delay_enabled'] = true;
    m.poke();
    await tester.pumpAndSettle();
    expect(_gated(tester), isFalse, reason: '开关打开后必须恢复可点');
    m.dispose();
  });

// 4) 依赖开关的从属项：灰掉可以，但"为什么灰"必须说得出 —— 这条是被实测逼出来的：
//    原来是 Opacity > IgnorePointer > Tooltip，IgnorePointer 在 Tooltip 外面会把
//    鼠标事件整棵子树丢掉，于是那句「需先开启「…」」永远弹不出来。
//    正/负对照在 tmp 探针里跑过（裸 Tooltip=1 个气泡、IgnorePointer>Tooltip=0、
//    Tooltip>IgnorePointer=1），这里钉住成品界面。
testWidgets('灰掉的行 hover 要能弹出「需先开启」，没灰的行不许弹', (tester) async {
  final m = await _openGroup(tester, '塔台与延迟');
  final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
  await mouse.addPointer(location: Offset.zero);
  addTearDown(mouse.removePointer);

  Future<int> hoverTip(String label) async {
    final target = find.text(label);
    expect(target, findsOneWidget, reason: '找不到「$label」这一行');
    await mouse.moveTo(tester.getCenter(target));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(seconds: 2)); // Tooltip 默认延时 500ms
    return find.textContaining('需先开启').evaluate().length;
  }

  // 正对照：被门控的「续延档位」必须给得出解释
  expect(await hoverTip('续延档位'), 1,
      reason: '灰掉了却不说要开哪个开关，用户只能一个个试 —— 就是"点了没反应"');
  // 负对照：没被门控的开关本身不该冒出这句话
  await mouse.moveTo(Offset.zero);
  await tester.pump(const Duration(milliseconds: 600));
  expect(await hoverTip('塔台自动续延'), 0, reason: '没灰的行不该有这句提示');
  m.dispose();
});

  testWidgets('滑条下面的说明和开关的副标题左边缘对齐', (tester) async {
    final m = await _openGroup(tester, '任务与航线');
    // 锚点取 T3 之后的用户向文案：这条要验的是"两类注释左边缘对齐"，不是那句话本身
    final sw = find.textContaining('分配地勤时自动勾选加成项', findRichText: true);
    final sl = find.textContaining('待超过设定分钟数就自动退回主界面');
    expect(sw, findsWidgets, reason: '找不到开关副标题这一组');
    expect(sl, findsOneWidget, reason: '找不到滑条那一行的说明');
    final a = tester.getRect(sw.last).left;
    final b = tester.getRect(sl).left;
    expect((a - b).abs(), lessThan(0.5),
        reason: '开关副标题在 x=$a，滑条说明在 x=$b —— 同一页里两套注释不该差一列宽');
    m.dispose();
  });

  testWidgets('随机思考时间存回 int，不是字符串（Tk 拿它做 0<=cur<=3）', (tester) async {
    final m = await _openGroup(tester, '防检测设置');
    final dd = find.byKey(const ValueKey('settings-field:thinking_mode'));
    await tester.ensureVisible(dd);
    await tester.pumpAndSettle();
    await tester.tap(dd);
    await tester.pumpAndSettle();
    await tester.tap(find.text('中 0.3–1.0s').last);
    await tester.tap(find.text('确定'));
    await tester.pumpAndSettle();
    final v = m.config['thinking_mode'];
    expect(v, isA<int>(), reason: '存成了 ${v.runtimeType}=$v，Tk 设置页会 TypeError');
    expect(v, 2);
    m.dispose();
  });

  testWidgets('侧栏宽度入口已废除：配置键不再影响宽度', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1180, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final m = AppModel();
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pumpAndSettle();
    final rail = find.byType(NavigationRail);
    expect(rail, findsOneWidget);
    expect(tester.getSize(rail).width, closeTo(84, 1), reason: '默认该是 84');

    m.setField('ui_nav_rail', 160);
    m.poke();
    await tester.pumpAndSettle();
    expect(tester.getSize(rail).width, closeTo(84, 1),
        reason: '入口废除后宽度固定；旧代码会跟着键变到 160');
    m.dispose();
  });
}

/// 该控件是否被"依赖开关"灰掉。Slider 内部自带 IgnorePointer(ignoring:false)，
/// 所以必须按 ignoring==true 找，不能只看类型。
bool _gated(WidgetTester tester) => find
    .ancestor(
        of: find.byKey(const ValueKey('slider:auto_delay_units')),
        matching: find.byWidgetPredicate(
            (w) => w is IgnorePointer && w.ignoring))
    .evaluate()
    .isNotEmpty;
