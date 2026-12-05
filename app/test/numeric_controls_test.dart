import 'dart:io';

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/design.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

import 'support/lib_sources.dart';

/// 数字控件改造的验收（规格 §6 的 T1/T2/T3/T4/T5）。
/// 字段清单从 configGroups 实算，不手抄 —— 手抄的那份会在有人加字段时悄悄失效。

class _FakeEngine extends EngineClient {
  _FakeEngine();
  final calls = <MapEntry<String, Map<String, Object?>?>>[];

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.save') return {'path': 'fake/config.json'};
    return {'ok': true};
  }

  Map<String, Object?>? lastApplyChanges() {
    for (final c in calls.reversed) {
      if (c.key == 'config.apply') {
        return (c.value?['changes'] as Map?)?.cast<String, Object?>();
      }
    }
    return null;
  }
}

List<CfgField> numericFields() => [
      for (final g in configGroups)
        for (final f in g.fields)
          if (f.kind == Kind.intv || f.kind == Kind.rangepair) f
    ];

List<String> numericKeys() {
  final k = <String>[];
  for (final f in numericFields()) {
    k.add(f.key);
    if (f.kind == Kind.rangepair) k.add(f.maxKey);
  }
  return k;
}

/// 面高按用例挑：Sliver 只构建视口附近的子节点 —— 面开太高会"全都渲染但没的可滚"，
/// 太矮则下面的分组不在树上。2600 覆盖全页，780 用来测滚轮真能滚页面。
Future<AppModel> pumpConfig(WidgetTester tester,
    {String expand = '塔台与延迟',
    bool short = false,
    bool autoDispose = true,
    _FakeEngine? fake}) async {
  await tester.binding.setSurfaceSize(Size(1180, short ? 780 : 2600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: fake);
  m.expandGroup = expand;
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  // 组已按 page 分到三个页上（外观搬去了设置页），照定义查它属于哪页再跳
  final g = configGroups.firstWhere((x) => x.title == expand,
      orElse: () => configGroups.first);
  m.setPage(navIndexOf(g.page == 'settings'
      ? '设置'
      : g.page == 'rotation'
          ? '轮转'
          : '配置'));
  await tester.pumpAndSettle();
  // 体内自己 dispose 的用例（改过值的那些）把 autoDispose 关掉：ChangeNotifier
  // 二次 dispose 会抛 "used after being disposed"。
  if (autoDispose) addTearDown(m.dispose);
  return m;
}

void main() {
  test('字段清单本身：数字字段 11+1，键共 13 个', () {
    final fs = numericFields();
    expect(fs.where((f) => f.kind == Kind.intv).length, 11);
    expect(fs.where((f) => f.kind == Kind.rangepair).length, 1);
    expect(numericKeys().length, 13);
  });

  test('T4 源码层面：2023 滑条几何覆写与 _steppers 都删干净了', () {
    final theme = File('lib/design.dart').readAsStringSync();
    // 只看 sliderTheme 那一行：整文件搜会被解释性注释里的
    // "原来这里写死 trackHeight: 5" 撞上，那是说明不是代码。
    final line = theme
        .split('\n')
        .firstWhere((l) => l.trim().startsWith('sliderTheme:'),
            orElse: () => '<没找到 sliderTheme 行>');
    expect(line, contains('year2023: false'), reason: '没切到 2024 版：$line');
    expect(line, isNot(contains('trackHeight')),
        reason: '2023 的 5dp 轨道必须删掉，让 2024 的 16dp 默认生效：$line');
    expect(line, isNot(contains('overlayShape')),
        reason: '圆形 overlay 罩不住 44dp 竖条把手，必须一起删：$line');
    // 数值控件的原代码拆进了 pages/ 与 widgets/，这里读的是那一整块 UI 代码，
    // 不含 settings_theme.dart（它自己有一枚加配色的 Icons.add，是正当用法）。
    final ui = uiPages();
    expect(ui, isNot(contains('_steppers')), reason: '步进按钮方法还在');
    // `Icons.add` 不能再当"步进按钮还在"的判据：建档钮（config.dart 的
    // airport-create）按定稿换成了加号，它是正当用法。判据改成按意图认 ——
    // 数值行里不许出现 remove / add 这一对图标（步进按钮正是这一对）。
    final numericFiles = [
      'lib/pages/config_widgets.dart',
      'lib/widgets/int_box.dart',
      'lib/widgets/number_dialog.dart',
      'lib/widgets/m3_input.dart',
    ].map(one).join('\n');
    expect(numericFiles, isNot(contains('Icons.remove')),
        reason: '数值控件里还有减号步进按钮');
    expect(numericFiles, isNot(contains('Icons.add')),
        reason: '数值控件里还有加号步进按钮');
    // 反向门：这道闸不能因为换判据变成空转 —— 数值控件里确实该有别的东西
    expect(numericFiles, contains('Slider'),
        reason: '反向门：数值控件源码读到了吗（空转的话这条会红）');
  });

  testWidgets('T1 滑条实际渲染成 M3 2024 的几何', (tester) async {
    await pumpConfig(tester);
    final ctx = tester.element(find.byType(Slider).first);
    final t = SliderTheme.of(ctx);
    expect(t.year2023, isFalse, reason: '没切到 2024 版');
    // 2024 的形状与尺寸是**组件内默认**，theme 对象里读不到（全是 null）。
    // 所以这里断言"我们没覆写掉默认"，再用实际渲染高度反证默认确实是 2024。
    expect(t.trackHeight, isNull, reason: '覆写了就顶掉 2024 的 16dp 默认');
    expect(t.overlayShape, isNull, reason: '圆形 overlay 必须不写');
    expect(t.trackShape, isNull, reason: '交给 2024 的 GappedSliderTrackShape');
    expect(t.thumbShape, isNull, reason: '交给 2024 的 HandleThumbShape');
    // 44dp 高的竖条把手会把 Slider 盒高顶到 >=44；2023 那套（20dp 圆把手 +
    // 28dp overlay）到不了这个数。这是能区分数值的几何证据。
    final h = tester.getRect(find.byType(Slider).first).height;
    expect(h, greaterThanOrEqualTo(44.0),
        reason: 'Slider 实高 $h，装不下 44dp 竖条把手就说明还是 2023 那套');
  });

  testWidgets('T2 数字框是 M3 Outlined，且聚焦前后外尺寸不变', (tester) async {
    await pumpConfig(tester);
    final box = find.byKey(const ValueKey('int:auto_delay_units'));
    expect(box, findsOneWidget);
    final tf = find.descendant(of: box, matching: find.byType(TextField));
    final dec = tester.widget<TextField>(tf).decoration!;
    expect(dec.border, isA<OutlineInputBorder>(), reason: '必须是 Outlined 形态');
    expect(dec.focusedBorder, isA<OutlineInputBorder>());
    final en = dec.border as OutlineInputBorder;
    final fo = dec.focusedBorder as OutlineInputBorder;
    expect(en.borderSide.width, 1.0, reason: '静止 1px');
    expect(fo.borderSide.width, 2.0, reason: '聚焦 2px');
    expect(en.borderRadius, const BorderRadius.all(Radius.circular(4)),
        reason: 'M3 extra-small 圆角 4dp');
    expect(fo.borderRadius, en.borderRadius, reason: '静止与聚焦同一个圆角');
    expect(tester.getRect(box).height, 40.0, reason: '固定盒高 40dp');

    final before = tester.getRect(box);
    await tester.tap(tf);
    await tester.pumpAndSettle();
    final after = tester.getRect(box);
    // 这条专门防"用负 margin 补描边变厚"那类 hack
    expect(after, before,
        reason: '描边 1px 变 2px 时外尺寸必须不动：$before -> $after');
  });

  testWidgets('T3 滚轮只滚页面，一个数值都不许改', (tester) async {
    final m = await pumpConfig(tester, short: true);
    // 配置页搬走两组后变矮：把视口再压矮保证真的能滚，否则这轮是空跑
    await tester.binding.setSurfaceSize(const Size(1180, 480));
    await tester.pumpAndSettle();
    final keys = [
      for (final k in numericKeys())
        if (find.byKey(ValueKey('int:$k')).evaluate().isNotEmpty) k
    ];
    expect(keys, isNotEmpty, reason: '一个框都没渲染出来，这轮是空跑');
    final snapshot = {for (final k in keys) k: m.get(k)};
    final scroller = find.byType(Scrollable).first;
    final beforePixels =
        tester.state<ScrollableState>(scroller).position.pixels;

    for (final k in keys) {
      final at = tester.getCenter(find.byKey(ValueKey('int:$k')));
      await tester.sendEventToBinding(PointerEnterEvent(position: at));
      await tester.sendEventToBinding(
          PointerScrollEvent(position: at, scrollDelta: const Offset(0, 240)));
      await tester.pumpAndSettle();
    }
    for (final k in keys) {
      expect(m.get(k), snapshot[k], reason: '滚轮把 $k 从 ${snapshot[k]} 改掉了');
    }
    final afterPixels = tester.state<ScrollableState>(scroller).position.pixels;
    expect(afterPixels, greaterThan(beforePixels),
        reason: '滚轮应当只被页面吃掉：$beforePixels -> $afterPixels');
  });

  testWidgets('T4 步进按钮与它的 ValueKey 在页面上都不存在', (tester) async {
    await pumpConfig(tester);
    // 不能整棵树扫 Icons.remove：标题栏那颗"最小化"按钮就是它，跟步进无关。
    // 步进按钮当初就是按 ValueKey 认的（否则会撞设备列表那颗 Icons.add），
    // 所以"删干净没有"也按 ValueKey 断言。
    for (final k in numericKeys()) {
      expect(find.byKey(ValueKey('plus:$k')), findsNothing,
          reason: '$k 的 + 还在');
      expect(find.byKey(ValueKey('minus:$k')), findsNothing,
          reason: '$k 的 - 还在');
    }
    // 取**最近**那一行：.last 会一路退到 Shell 的外层 Row（导航栏+整页都在里面），
    // 那句"数字行里不该再有 IconButton"就变成"整页不许有 IconButton"——
    // 顶栏加一枚铅笔（机场档管理）都会被它误杀。
    final row = find
        .ancestor(
            of: find.byKey(const ValueKey('int:auto_delay_units')),
            matching: find.byType(Row))
        .first;
    expect(
        find.descendant(
            of: row, matching: find.byKey(const ValueKey('int:auto_delay_units'))),
        findsOneWidget,
        reason: '正向锚点：这一行确实框住了那个数字框，否则下面的 findsNothing 是空集蒙过的');
    expect(find.descendant(of: row, matching: find.byType(IconButton)),
        findsNothing,
        reason: '数字行里不该再有 IconButton');
  });

  // 纯模型测试：不建 widget 树。之前用 testWidgets 跑这一条会挂到超时 ——
  // 14 次 setField 各自起 800ms 防抖 + 1.1s 等待，配上 teardown 里的
  // engine.dispose()，判定"没有悬挂计时器"就过不去了。这本来也不需要渲染。
  test('T5 14 个数字字段逐个 setField 都能进 config.apply 的 changes', () async {
    final fake = _FakeEngine();
    final m = AppModel(fakeEngine: fake)
      ..config = {for (final k in numericKeys()) k: configDefaults[k] ?? 1};
    fake.state.running = true;
    for (final k in numericKeys()) {
      final cur = m.get(k);
      final lo = k == 'slide_min' || k == 'slide_max' ? 100 : 1;
      final next = (cur is num ? cur : lo) + 1;
      m.setField(k, next);
      await Future<void>.delayed(const Duration(milliseconds: 1100));
      final ch = fake.lastApplyChanges();
      expect(ch, isNotNull, reason: '$k 改完没发出 config.apply');
      expect(ch!.containsKey(k), isTrue, reason: '$k 没出现在 changes 里：$ch');
      expect(ch[k], next, reason: '$k 发过去的值不对');
    }
    m.dispose();
  }, timeout: const Timeout(Duration(minutes: 2)));

  testWidgets('T6 对话框型数值行：清单只有 1 个，保存才写、取消不写、超界夹住',
      (tester) async {
    final m = await pumpConfig(tester, expand: '不起飞模式', autoDispose: false);
    // 独立小退间隔挂在两级开关后面：不开就整行被门灰掉，点不开对话框
    m.config['no_takeoff_mode'] = true;
    m.config['no_takeoff_logout_enabled'] = true;
    m.poke();
    await tester.pumpAndSettle();
    final dlg = [
      for (final g in configGroups)
        for (final f in g.fields)
          if (f.asDialog) f.key
    ];
    expect(dlg, unorderedEquals(['standalone_logout_interval']),
        reason: '侧栏宽度入口废除后，走对话框的就只剩独立小退间隔');

    final btn = find.byKey(const ValueKey('dialog:standalone_logout_interval'));
    expect(btn, findsOneWidget);
    expect(find.byKey(const ValueKey('int:standalone_logout_interval')),
        findsNothing,
        reason: '改成对话框之后，行内不该还留着一个输入框');
    expect(find.text('30 分钟'), findsOneWidget, reason: '按钮上必须显示当前值');

    Future<void> edit(String typed, String button) async {
      await tester.ensureVisible(btn);
      await tester.tap(btn);
      await tester.pumpAndSettle();
      await tester.enterText(
          find.byKey(const ValueKey('dialog-input:独立小退间隔')), typed);
      // 页面底部本来就有一个「保存」，不圈到对话框里会点到它
      await tester.tap(find.descendant(
          of: find.byType(AlertDialog), matching: find.text(button)));
      await tester.pumpAndSettle();
    }

    await edit('45', '保存');
    expect(m.config['standalone_logout_interval'], 45);
    expect(find.text('45 分钟'), findsOneWidget, reason: '按钮没跟着显示新值');

    await edit('999', '保存');
    expect(m.config['standalone_logout_interval'], 120,
        reason: '界面 max 是 120，超了要夹回来而不是把怪值写进配置');

    await edit('123', '取消');
    expect(m.config['standalone_logout_interval'], 120,
        reason: '点了取消还写，就是骗人');
    // 上一次「保存」还挂着 800ms 防抖 Timer。测试结束前不排干，
    // flutter_test 会报 "A Timer is still pending even after the widget tree was disposed"。
    // 改过值，防抖 Timer 和周期 Timer 都要靠 dispose 收掉（见 pumpConfig 的 autoDispose）
    m.dispose();
  });
}
