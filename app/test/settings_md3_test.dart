import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/copy.dart';
import 'package:woa_better/flclash_widgets.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _Quiet extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    if (method == 'config.load') return {'data': {}};
    if (method == 'runtime.stats') return {'ok': true};
    if (method == 'runtime.status') return {'rotation': null};
    return {'ok': true};
  }
}

Future<AppModel> _openGroup(WidgetTester tester, String group,
    {Size surface = const Size(1180, 1400), double textScale = 1.0}) async {
  await tester.binding.setSurfaceSize(surface);
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: _Quiet());
  m.config = {
    'adb_path': r'E:\Tools\adb.exe',
    'mumu_path': r'E:\MuMuPlayer-12.0',
    'public_adb_targets': '127.0.0.1:16384',
    'screenshot_method': 'nemu_ipc',
    'control_method': 'uiautomator2',
    'slide_min': 100,
    'slide_max': 500,
    'click_jitter': 6,
    'anti_stuck_enabled': false,
    'ui_text_scale': textScale,
  };
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  m.setPage(navIndexOf('设置'));
  await tester.pumpAndSettle();
  final entry = find.byKey(ValueKey('settings-row:$group'));
  await tester.ensureVisible(entry);
  await tester.pumpAndSettle();
  await tester.tap(entry);
  await tester.pumpAndSettle();
  return m;
}

Future<void> _openRow(WidgetTester tester, String key) async {
  final row = find.byKey(ValueKey(key));
  await tester.ensureVisible(row);
  await tester.pumpAndSettle();
  await tester.tap(row);
  await tester.pumpAndSettle();
}

Finder _dialogSurface(Finder dialog) =>
    find.descendant(of: dialog, matching: find.byType(Material)).first;

Future<void> _close(WidgetTester tester, AppModel m) async {
  m.dispose();
  await tester.pumpWidget(const SizedBox());
}

void main() {
  testWidgets('设备与方案改为列表行，不再常驻输入框和下拉框', (tester) async {
    final m = await _openGroup(tester, kGroupDevicePlan);

    expect(find.byKey(const ValueKey('settings-field:adb_path')), findsOneWidget);
    expect(find.byKey(const ValueKey('settings-field:mumu_path')), findsOneWidget);
    expect(find.byKey(const ValueKey('settings-field:public_adb_targets')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('settings-field:screenshot_method')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('settings-field:control_method')),
        findsOneWidget);
    expect(find.text(r'E:\Tools\adb.exe'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);
    expect(find.byType(DropdownButtonFormField<String>), findsNothing);

    await _close(tester, m);
  });

  testWidgets('设置子页隐藏组说明，分隔线贯穿圆角容器', (tester) async {
    final m = await _openGroup(tester, kGroupDevicePlan,
        surface: const Size(880, 560));

    final cardFinder =
        find.byKey(const ValueKey('settings-group-card'));
    expect(cardFinder, findsOneWidget);
    final card = tester.widget<Card>(cardFinder);
    expect(card.clipBehavior, Clip.antiAlias);
    expect(card.shape, isA<RoundedRectangleBorder>());
    final shape = card.shape! as RoundedRectangleBorder;
    expect(shape.borderRadius, BorderRadius.circular(12));
    expect(
        find.descendant(
            of: cardFinder, matching: find.text(kGroupDevicePlanNote)),
        findsNothing);

    final dividers = find.descendant(
        of: cardFinder, matching: find.byType(Divider));
    expect(dividers, findsNWidgets(4));
    for (var i = 0; i < 4; i++) {
      final divider = tester.widget<Divider>(dividers.at(i));
      expect(divider.indent, 0);
      expect(divider.endIndent, 0);
    }
    expect(tester.takeException(), isNull);

    await _close(tester, m);
  });

  testWidgets('设置列表的悬停高亮被 12dp 圆角裁剪', (tester) async {
    final m = await _openGroup(tester, kGroupDevicePlan,
        surface: const Size(880, 560));

    final bottomRow =
        find.byKey(const ValueKey('settings-field:control_method'));
    final clips = find.ancestor(of: bottomRow, matching: find.byType(ClipRRect));
    expect(clips, findsOneWidget);
    final clip = tester.widget<ClipRRect>(clips);
    expect(clip.borderRadius, BorderRadius.circular(12));
    expect(clip.clipBehavior, Clip.antiAlias);

    await _close(tester, m);
  });

  testWidgets('路径行点击后打开 56dp 编辑弹窗，保存后回写列表', (tester) async {
    final m = await _openGroup(tester, kGroupDevicePlan);

    await tester.tap(find.byKey(const ValueKey('settings-field:adb_path')));
    await tester.pumpAndSettle();
    expect(
        find.descendant(
            of: find.byType(AlertDialog), matching: find.text('ADB 路径')),
        findsOneWidget);
    final input = find.byType(TextField);
    expect(input, findsOneWidget);
    expect(tester.getSize(input).height, greaterThanOrEqualTo(55.5));
    final dialog = find.byType(AlertDialog);
    expect(tester.getSize(_dialogSurface(dialog)).width,
        greaterThanOrEqualTo(320));
    expect(tester.getSize(_dialogSurface(dialog)).width,
        lessThanOrEqualTo(560));
    expect(tester.getSize(input).width, greaterThanOrEqualTo(320));

    await tester.enterText(input, r'E:\Tools\adb-new.exe');
    await tester.tap(find.text('保存'));
    await tester.pumpAndSettle();
    expect(find.text(r'E:\Tools\adb-new.exe'), findsOneWidget);
    expect(m.config['adb_path'], r'E:\Tools\adb-new.exe');

    await _close(tester, m);
  });

  testWidgets('枚举行点击后打开 MD3 单选弹窗，选择后回写列表', (tester) async {
    final m = await _openGroup(tester, kGroupDevicePlan);

    await tester.tap(find.byKey(const ValueKey('settings-field:screenshot_method')));
    await tester.pumpAndSettle();
    expect(
        find.descendant(
            of: find.byType(AlertDialog), matching: find.text('截图方案')),
        findsOneWidget);
    expect(
        find.descendant(
            of: find.byType(AlertDialog),
            matching: find.text('nemu_ipc（MuMu 专用，最快）')),
        findsOneWidget);

    await tester.tap(find.text('adb').last);
    await tester.tap(find.text('确定'));
    await tester.pumpAndSettle();
    expect(m.config['screenshot_method'], 'adb');
    expect(find.text('adb'), findsOneWidget);

    await _close(tester, m);
  });

  testWidgets('开关行继续使用 SwitchListTile 并写回配置', (tester) async {
    final m = await _openGroup(tester, kGroupAntiStuck);

    final row = find.byKey(const ValueKey('switch:anti_stuck_enabled'));
    expect(row, findsOneWidget);
    await tester.tap(row);
    await tester.pumpAndSettle();
    expect(m.config['anti_stuck_enabled'], isTrue);

    await _close(tester, m);
  });

  testWidgets('数值行点击后打开数字弹窗，保存后写回配置', (tester) async {
    final m = await _openGroup(tester, kGroupFeel);

    await tester.tap(find.byKey(const ValueKey('settings-field:click_jitter')));
    await tester.pumpAndSettle();
    final input = find.byType(TextField);
    expect(input, findsOneWidget);
    await tester.enterText(input, '12');
    await tester.tap(find.text('保存'));
    await tester.pumpAndSettle();
    expect(m.config['click_jitter'], 12);

    await _close(tester, m);
  });

  testWidgets('区间行点击后打开双值弹窗，保存后写回配置', (tester) async {
    final m = await _openGroup(tester, kGroupFeel);

    await tester.tap(find.byKey(const ValueKey('settings-field:slide_min')));
    await tester.pumpAndSettle();
    final inputs = find.byType(TextField);
    expect(inputs, findsNWidgets(2));
    await tester.enterText(inputs.at(0), '200');
    await tester.enterText(inputs.at(1), '600');
    await tester.tap(find.text('确定'));
    await tester.pumpAndSettle();
    expect(m.config['slide_min'], 200);
    expect(m.config['slide_max'], 600);

    await _close(tester, m);
  });

  testWidgets('最小窗口下文本编辑弹窗保持足够横向宽度', (tester) async {
    final m = await _openGroup(tester, kGroupDevicePlan,
        surface: const Size(880, 560), textScale: 1.3);
    await _openRow(tester, 'settings-field:adb_path');

    final dialog = find.byType(AlertDialog);
    final input = find.byType(TextField);
    expect(tester.getSize(_dialogSurface(dialog)).width, greaterThanOrEqualTo(320));
    expect(tester.getSize(_dialogSurface(dialog)).width, lessThanOrEqualTo(560));
    expect(tester.getSize(input).width, greaterThanOrEqualTo(320));
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('取消'));
    await tester.pumpAndSettle();
    await _close(tester, m);
  });

  testWidgets('枚举选择弹窗的选项行保持最小横向宽度', (tester) async {
    final m = await _openGroup(tester, kGroupDevicePlan,
        surface: const Size(880, 560), textScale: 1.3);
    await _openRow(tester, 'settings-field:screenshot_method');

    final dialog = find.byType(AlertDialog);
    final option = find.byType(RadioListTile<String>).first;
    expect(tester.getSize(_dialogSurface(dialog)).width, greaterThanOrEqualTo(320));
    expect(tester.getSize(option).width, greaterThanOrEqualTo(320));
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('取消'));
    await tester.pumpAndSettle();
    await _close(tester, m);
  });

  testWidgets('数字弹窗不再使用 260dp 窄输入框', (tester) async {
    final m = await _openGroup(tester, kGroupFeel,
        surface: const Size(880, 560));
    await _openRow(tester, 'settings-field:click_jitter');

    final dialog = find.byType(AlertDialog);
    final input = find.byType(TextField);
    expect(tester.getSize(_dialogSurface(dialog)).width, greaterThanOrEqualTo(320));
    expect(tester.getSize(input).width, greaterThanOrEqualTo(280));
    expect(tester.getSize(input).height, greaterThanOrEqualTo(55.5));
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('取消'));
    await tester.pumpAndSettle();
    await _close(tester, m);
  });

  testWidgets('区间弹窗使用响应式宽度且两个输入框足够宽', (tester) async {
    final m = await _openGroup(tester, kGroupFeel,
        surface: const Size(880, 560), textScale: 1.3);
    await _openRow(tester, 'settings-field:slide_min');

    final dialog = find.byType(AlertDialog);
    final inputs = find.byType(TextField);
    expect(tester.getSize(_dialogSurface(dialog)).width, greaterThanOrEqualTo(360));
    expect(tester.getSize(_dialogSurface(dialog)).width, lessThanOrEqualTo(560));
    expect(tester.getSize(inputs.at(0)).width, greaterThanOrEqualTo(320));
    expect(tester.getSize(inputs.at(1)).width, greaterThanOrEqualTo(320));
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('取消'));
    await tester.pumpAndSettle();
    await _close(tester, m);
  });

  testWidgets('外观取色弹窗达到最小可用宽度', (tester) async {
    final m = await _openGroup(tester, '外观', surface: const Size(880, 560));
    final add = find.byKey(const ValueKey('seed-add'));
    await tester.ensureVisible(add);
    await tester.pumpAndSettle();
    await tester.tap(add);
    await tester.pumpAndSettle();

    final paletteDialog = find.byType(AlertDialog);
    expect(tester.getSize(_dialogSurface(paletteDialog)).width,
        greaterThanOrEqualTo(320));
    expect(find.byType(FlPalette), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('取消'));
    await tester.pumpAndSettle();
    await _close(tester, m);
  });

  testWidgets('外观方案选择弹窗保持最小横向宽度', (tester) async {
    final m = await _openGroup(tester, '外观', surface: const Size(880, 560));
    final variant = find.byKey(const ValueKey('scheme-variant'));
    await tester.ensureVisible(variant);
    await tester.pumpAndSettle();
    await tester.tap(variant);
    await tester.pumpAndSettle();

    final dialog = find.byType(SimpleDialog);
    expect(tester.getSize(_dialogSurface(dialog)).width, greaterThanOrEqualTo(320));
    expect(tester.getSize(_dialogSurface(dialog)).width, lessThanOrEqualTo(560));
    expect(tester.takeException(), isNull);

    Navigator.of(tester.element(dialog)).pop();
    await tester.pumpAndSettle();
    await _close(tester, m);
  });

  testWidgets('外观子页保持原风格，不进入列表化设置行', (tester) async {
    final m = await _openGroup(tester, '外观');

    expect(find.byKey(const ValueKey('theme-mode:dark')), findsOneWidget);
    expect(find.byKey(const ValueKey('settings-field:theme_mode')), findsNothing);
    expect(find.byKey(const ValueKey('settings-field:ui_seed')), findsNothing);

    await _close(tester, m);
  });
  testWidgets('设置子页行紧凑约56dp、上下留白对称且首行不悬空', (tester) async {
    final m = await _openGroup(tester, kGroupFeel);
    final card = find.byKey(const ValueKey('settings-group-card'));
    final cardRect = tester.getRect(card);

    final slide = find.byKey(const ValueKey('settings-field:slide_min'));
    final click = find.byKey(const ValueKey('settings-field:click_jitter'));
    final think = find.byKey(const ValueKey('settings-field:thinking_mode'));
    final confirm = find.byKey(const ValueKey('settings-field:confirm_guard_ms'));
    final slideRect = tester.getRect(slide);
    final clickRect = tester.getRect(click);
    final thinkRect = tester.getRect(think);

    expect(slideRect.height, inInclusiveRange(50, 62),
        reason: '滑动耗时区间行高度应压到约 56dp');
    expect(clickRect.height, inInclusiveRange(50, 62),
        reason: '数值行高度应压到约 56dp');
    expect(thinkRect.height, inInclusiveRange(50, 62),
        reason: '枚举行高度应压到约 56dp');

    // 首行标题离卡片上边框 <= 17dp（原先 ListTile 渲染约 21dp，偏悬空）
    final firstTitle = find.descendant(
        of: slide, matching: find.text('滑动耗时'));
    final firstTitleRect = tester.getRect(firstTitle);
    expect(firstTitleRect.top - cardRect.top, lessThanOrEqualTo(17));

    // 首行上边距与下边距对称：标题顶到行顶 ≈ 副标题底到行底
    final sub = find.descendant(
        of: slide, matching: find.textContaining('毫秒'));
    if (sub.evaluate().isNotEmpty) {
      final subRect = tester.getRect(sub.first);
      final topPad = firstTitleRect.top - slideRect.top;
      final botPad = slideRect.bottom - subRect.bottom;
      expect((topPad - botPad).abs(), lessThanOrEqualTo(4),
          reason: '上边距 $topPad 与下边距 $botPad 应基本对称');
    }

    // 行间距一致（滑到统一紧凑行后不应再有忽高忽低）
    final swipeRect = tester.getRect(
        find.byKey(const ValueKey('settings-field:swipe_jitter')));
    final gap1 = clickRect.top - slideRect.bottom;
    final gap2 = swipeRect.top - clickRect.bottom;
    expect((gap1 - gap2).abs(), lessThanOrEqualTo(2));

    // 确认行存在则点击能打开弹窗（既有交互不回归）
    if (confirm.evaluate().isNotEmpty) {
      await tester.tap(confirm);
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsOneWidget);
      await tester.tap(find.text('取消').first);
      await tester.pumpAndSettle();
    }
    await _close(tester, m);
  });
}
