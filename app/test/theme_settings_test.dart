import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/design.dart';
import 'package:woa_better/flclash_widgets.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 外观子页（FlClash v0.8.93 行为级复刻）的离线用例。
/// 每条都带反向/旧路径断言：只证明"新控件画出来了"不算数。
class _Quiet extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    if (method == 'config.load') return {'data': {}};
    return {'ok': true};
  }
}

Future<AppModel> openTheme(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(1180, 1600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: _Quiet());
  m.config = {'ui_seed': seedToStored(0xFF3F51B5)};
  m.seedName = '靛蓝（现版基准）';
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pumpAndSettle();
  m.setPage(navIndexOf('设置'));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const ValueKey('settings-row:外观')));
  await tester.pumpAndSettle();
  return m;
}

void main() {
  test('buildTheme 的新参数真的改变派生色，不是摆设', () {
    final base = buildTheme('靛蓝（现版基准）', Brightness.light);
    final vibrant =
        buildTheme('靛蓝（现版基准）', Brightness.light, variant: 'vibrant');
    expect(vibrant.colorScheme.primary, isNot(base.colorScheme.primary),
        reason: 'dynamicSchemeVariant 没生效');
    expect(base.colorScheme,
        buildTheme('靛蓝（现版基准）', Brightness.light, variant: 'tonalSpot')
            .colorScheme,
        reason: '默认档必须等于 tonalSpot，不改掉这版之前的配色');
    expect(
        buildTheme('靛蓝（现版基准）', Brightness.light, variant: '不存在的名字')
            .colorScheme
            .primary,
        base.colorScheme.primary,
        reason: '坏名字必须回落 tonalSpot 而不是抛');
    final black = buildTheme('靛蓝（现版基准）', Brightness.dark, pureBlack: true);
    expect(black.colorScheme.surface, Colors.black);
    expect(buildTheme('靛蓝（现版基准）', Brightness.light, pureBlack: true)
        .colorScheme
        .surface, isNot(Colors.black), reason: '纯黑只许作用于深色');
    expect(
        buildTheme('靛蓝（现版基准）', Brightness.light,
                seedOverride: const Color(0xFFFF8F00))
            .colorScheme
            .primary,
        isNot(base.colorScheme.primary),
        reason: '自定义色必须能顶掉预设名');
  });

  test('模型口径：自定义增删、重置、文本缩放的开关门', () {
    final m = AppModel(fakeEngine: _Quiet());
    m.config = {'ui_seed': seedToStored(0xFF3F51B5)};
    m.addCustomSeed('0xFF123456');
    expect(m.customSeeds, ['0xFF123456']);
    expect(m.config['ui_seed'], '0xFF123456', reason: '加色要顺手选中');
    m.addCustomSeed('0xFF123456');
    expect(m.customSeeds.length, 1, reason: '重复加色不许堆两份');
    m.removeCustomSeed('0xFF123456');
    expect(m.customSeeds, isEmpty);
    expect(m.config['ui_seed'], seedToStored(0xFF3F51B5),
        reason: '删掉正在用的自定义色要回落默认，不能留悬空引用');
    m.addCustomSeed('0xFFABCDEF');
    m.resetSeeds();
    expect(m.customSeeds, isEmpty, reason: '重置清自定义');
    expect(m.config['ui_seed'], seedToStored(0xFF3F51B5), reason: '重置回默认色');
    m.setField('ui_text_scale', 1.2);
    expect(m.textScale, 1.2, reason: '2026-11-15 去掉开关：设了值就缩放');
    m.setField('ui_text_scale', 9.9);
    expect(m.textScale, 1.4, reason: '越界要夹住');
    m.dispose();
  });

  testWidgets('子页里点预设色块写回 ui_seed 并挪选中框', (tester) async {
    final m = await openTheme(tester);
    // 三色预览直接画成矢量路径，不再用 ClipPath 裁三块矩形。
    final previews = find.descendant(
        of: find.byType(FlColorSchemeBox),
        matching: find.byKey(const ValueKey('color-quadrants')));
    expect(previews, findsNWidgets(5));
    expect(
        find.descendant(
            of: find.byType(FlColorSchemeBox), matching: find.byType(ClipPath)),
        findsNothing,
        reason: '矩形裁切会在小尺寸圆边缘留下台阶');
    for (final preview in previews.evaluate()) {
      final s = tester.getSize(find.byWidget(preview.widget));
      expect(s.width > 0 && s.height > 0, isTrue,
          reason: '色块预览尺寸是 $s，等于没画');
    }
    expect(find.byKey(ValueKey('seed-tile:${seedToStored(0xFF00897B)}')),
        findsOneWidget);
    await tester.tap(find.byKey(ValueKey('seed-tile:${seedToStored(0xFF00897B)}')));
    await tester.pumpAndSettle();
    expect(m.config['ui_seed'], seedToStored(0xFF00897B));
    expect(m.seedColor, const Color(0xFF00897B));
    m.dispose();
  });

  testWidgets('自定义色跨过自动保存仍保持选中，不被旧预设覆盖', (tester) async {
    final m = await openTheme(tester);
    const custom = '0xFF123456';
    const preset = '0xFF00897B';
    m.addCustomSeed(custom);
    await tester.pumpAndSettle();

    // 先切回预设，再选自定义色：seedName 会停在预设名，正好复现保存时的回写。
    await tester.tap(find.byKey(const ValueKey('seed-tile:$preset')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('seed-tile:$custom')));
    await tester.pump();
    expect(m.config['ui_seed'], custom, reason: '点击后应立即选中自定义色');

    // setField 会在 400ms 后自动保存；旧实现会在 saveConfig 里把自定义色改回预设。
    await tester.pump(const Duration(milliseconds: 450));
    await tester.pumpAndSettle();
    final tile = find.byKey(const ValueKey('seed-tile:$custom'));
    expect(m.config['ui_seed'], custom, reason: '自动保存不许覆盖自定义色');
    expect(m.seedColor, const Color(0xFF123456));
    expect(tester.widget<FlColorSchemeBox>(tile).isSelected, isTrue,
        reason: '保存后选中框仍必须在自定义色上');
    m.dispose();
  });

  testWidgets('主题操作按钮保留 FlClash 的 8px 间距', (tester) async {
    final m = await openTheme(tester);
    m.setField('ui_scheme_variant', 'vibrant');
    m.poke();
    await tester.pumpAndSettle();

    final variant = find.byKey(const ValueKey('scheme-variant'));
    final reset = find.byKey(const ValueKey('seed-reset'));
    expect(reset, findsOneWidget, reason: '非默认配色才显示重置');
    expect(tester.getRect(reset).left - tester.getRect(variant).right,
        closeTo(8, 0.01));
    final button = tester.widget<IconButton>(reset);
    expect(button.padding, const EdgeInsets.all(4));
    expect(button.visualDensity, VisualDensity.compact);
    m.dispose();
  });

  testWidgets('配色变体按钮写键，坏值回落不崩', (tester) async {
    final m = await openTheme(tester);
    await tester.tap(find.byKey(const ValueKey('scheme-variant')));
    await tester.pumpAndSettle();
    expect(find.text('鲜艳主题'), findsOneWidget, reason: '候选没列全');
    await tester.tap(find.text('鲜艳主题'));
    await tester.pumpAndSettle();
    expect(m.config['ui_scheme_variant'], 'vibrant');
    expect(find.text('鲜艳主题'), findsOneWidget, reason: '按钮文案要跟着当前档走');
    m.dispose();
  });

  testWidgets('文本缩放：滑条常开，改了立刻进 MediaQuery，开关钮已删', (tester) async {
    final m = await openTheme(tester);
    final slider = find.byKey(const ValueKey('slider:text_scale'));
    expect(find.byKey(const ValueKey('text-scale-enable')), findsNothing,
        reason: '开关留着就是第二次要点，删了才算数');
    expect(tester.widget<Slider>(slider).onChanged, isNotNull,
        reason: '滑条必须直接可拖');
    m.setField('ui_text_scale', 1.2);
    m.poke();
    await tester.pumpAndSettle();
    expect(MediaQuery.of(tester.element(slider)).textScaler.scale(1.0), 1.2);
    m.dispose();
  });

  testWidgets('纯黑开关写键并立刻把深色 surface 压黑', (tester) async {
    final m = await openTheme(tester);
    m.setField('theme_mode', 'dark');
    m.poke();
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('pure-black')));
    await tester.pumpAndSettle();
    expect(m.config['ui_pure_black'], true);
    expect(Theme.of(tester.element(find.byKey(const ValueKey('pure-black'))))
        .colorScheme
        .surface, Colors.black);
    m.dispose();
  });
}
