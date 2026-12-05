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
}
