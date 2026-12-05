// 外观子页：整页版式与控件复制自 FlClash v0.8.93（GPL-3.0）`lib/views/theme.dart`
// 的 ThemeView / _ThemeModeItem / _PrimaryColorItem / _PrueBlackItem /
// _TextScaleFactorItem，控件层复制见 flclash_widgets.dart 的逐块注释。
// 用户 2026-11-08 授权直接复制该仓库代码；状态与存储换成我们自己的 AppModel 与 config 键。
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/material.dart';

import 'copy.dart';
import 'design.dart';
import 'flclash_widgets.dart';
import 'main.dart';

/// 复制自 FlClash `lib/common/constant.dart`：文本缩放滑条的上下限。
const double _minTextScale = 0.8;
const double _maxTextScale = 1.4;

/// 变体中文名。FlClash 直接显示 `Intl.message('${name}Scheme')`，
/// 这里保留同样的"名字+主题"构词，只把英文名词换成中文。
const _variantZh = <String, String>{
  'content': kVariantContent,
  'fidelity': kVariantFidelity,
  'fruitSalad': kVariantFruitSalad,
  'monochrome': kVariantMonochrome,
  'neutral': kVariantNeutral,
  'rainbow': kVariantRainbow,
  'tonalSpot': kVariantTonalSpot,
  'vibrant': kVariantVibrant,
};

class ThemeSettingsPage extends StatefulWidget {
  const ThemeSettingsPage({super.key, required this.model});
  final AppModel model;
  @override
  State<ThemeSettingsPage> createState() => _ThemeSettingsPageState();
}

class _ThemeSettingsPageState extends State<ThemeSettingsPage> {
  /// 复制自 FlClash `_PrimaryColorItemState._removablePrimaryColor`：
  /// 长按某格进入"可删"态，页头那颗按钮同时换成"取消"。
  String? _removable;

  AppModel get m => widget.model;

  /// 复制自 FlClash `_PrimaryColorItemState._calcColumns`。
  int _calcColumns(double maxWidth) => math.max((maxWidth / 96).ceil(), 3);

  bool get _isDefaultState =>
      '${m.config['ui_seed']}' == seedToStored(seedPalette.values.first) &&
      m.customSeeds.isEmpty &&
      m.schemeVariant == 'tonalSpot';

  ColorScheme _derived(int seed) => ColorScheme.fromSeed(
      seedColor: Color(seed),
      // 预览固定按浅色派生：深色档下三格会被压成近黑，五个预设分不开
      brightness: Brightness.light,
      dynamicSchemeVariant: DynamicSchemeVariant.values.byName(m.schemeVariant));

  Future<bool> _confirm(String text) async {
    final r = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
            content: Text(text),
            actions: [
              TextButton(
                  onPressed: () => Navigator.pop(ctx, false),
                  child: const Text(kTermCancel)),
              TextButton(
                  onPressed: () => Navigator.pop(ctx, true),
                  child: const Text(kTermConfirm)),
            ]));
    return r == true;
  }

  /// 复制自 FlClash `_handleReset`（重置前确认，重置把三样一起打回默认）。
  Future<void> _handleReset() async {
    if (!await _confirm(kThemeResetConfirm)) return;
    m.resetSeeds();
    m.setField('ui_scheme_variant', 'tonalSpot');
  }

  /// 复制自 FlClash `_handleDel`（删掉正在用的那格时，选中回落默认）。
  Future<void> _handleDel(String stored) async {
    if (!await _confirm(kThemeDeleteSeedConfirm)) return;
    m.removeCustomSeed(stored);
    setState(() => _removable = null);
  }

  /// 复制自 FlClash `_handleAdd`（已存在就不重复加，并给一句提示）。
  Future<void> _handleAdd() async {
    final c = await showDialog<ui.Color>(
        context: context,
        builder: (ctx) => const _PaletteDialog());
    if (c == null) return;
    final stored = seedToStored(c.toARGB32());
    if (m.customSeeds.contains(stored)) {
      m.engine.note(kThemeSeedExists);
      return;
    }
    m.addCustomSeed(stored);
  }

  /// 复制自 FlClash `_handleChangeSchemeVariant`（弹层列出全部变体，按钮文案跟着当前档走）。
  Future<void> _handleChangeSchemeVariant() async {
    final pick = await showDialog<String>(
        context: context,
        builder: (ctx) => SimpleDialog(
            constraints: settingsDialogConstraints(ctx,
                preferred: 420, minWidth: 320),
            title: const Text(kThemeVariantDialogTitle),
            children: [
              for (final v in DynamicSchemeVariant.values)
                RadioListTile<String>(
                    value: v.name,
                    groupValue: m.schemeVariant,
                    title: Text('${_variantZh[v.name] ?? v.name}主题'),
                    onChanged: (s) => Navigator.pop(ctx, s)),
            ]));
    if (pick != null) m.setField('ui_scheme_variant', pick);
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final raw = ((m.config['ui_text_scale'] as num?)?.toDouble() ?? 1.0)
        .clamp(_minTextScale, _maxTextScale);
    final tiles = <String>[
      for (final e in seedPalette.entries) seedToStored(e.value),
      ...m.customSeeds,
    ];
    return ListView(
        padding: const EdgeInsets.symmetric(vertical: 8),
        children: [
          // ── 主题模式：复制自 _ThemeModeItem ──
          const FlInfoHeader(
              info: FlInfo(label: kThemeModeLabel, iconData: Icons.brightness_high)),
          const SizedBox(height: 8),
          SizedBox(
              height: 56,
              child: ListView(
                  scrollDirection: Axis.horizontal,
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  children: [
                    for (final e in const [
                      ('system', kThemeModeOptSystem, Icons.auto_mode),
                      ('light', kThemeModeOptLight, Icons.light_mode),
                      ('dark', kThemeModeOptDark, Icons.dark_mode),
                    ]) ...[
                      if (e.$1 != 'system') const SizedBox(width: 16),
                      KeyedSubtree(
                          key: ValueKey('theme-mode:${e.$1}'),
                          child: FlCard(
                              isSelected: m.themeMode == e.$1,
                              onPressed: () => m.setField('theme_mode', e.$1),
                              child: Padding(
                                  padding:
                                      const EdgeInsets.symmetric(horizontal: 16),
                                  child: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      mainAxisAlignment: MainAxisAlignment.start,
                                      children: [
                                        Icon(e.$3),
                                        const SizedBox(width: 8),
                                        Text(e.$2),
                                      ])))),
                    ],
                  ])),
          const SizedBox(height: 16),
          // ── 主题色彩：复制自 _PrimaryColorItem ──
          FlInfoHeader(
              info: const FlInfo(label: kThemeVariantDialogTitle, iconData: Icons.palette),
              actions: [
                if (_removable == null)
                  FilledButton(
                      key: const ValueKey('scheme-variant'),
                      style: FilledButton.styleFrom(
                          visualDensity: VisualDensity.compact),
                      onPressed: _handleChangeSchemeVariant,
                      child: Text(
                          '${_variantZh[m.schemeVariant] ?? m.schemeVariant}主题')),
                // FlClash `genActions(..., space: 8)`：动作之间保留明确间距。
                if (_removable == null && !_isDefaultState)
                  const SizedBox(width: 8),
                if (_removable != null)
                  FilledButton(
                      style: FilledButton.styleFrom(
                          visualDensity: VisualDensity.compact),
                      onPressed: () => setState(() => _removable = null),
                      child: const Text(kTermCancel)),
                if (_removable == null && !_isDefaultState)
                  IconButton.filledTonal(
                      key: const ValueKey('seed-reset'),
                      iconSize: 20,
                      padding: const EdgeInsets.all(4),
                      visualDensity: VisualDensity.compact,
                      onPressed: _handleReset,
                      icon: const Icon(Icons.replay)),
              ]),
          const SizedBox(height: 8),
          Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16),
              child: LayoutBuilder(builder: (_, box) {
                final columns = _calcColumns(box.maxWidth);
                final itemWidth = (box.maxWidth - (columns - 1) * 16) / columns;
                return Wrap(
                    spacing: 16,
                    runSpacing: 16,
                    children: [
                      for (final t in tiles)
                        SizedBox(
                            width: itemWidth,
                            height: itemWidth,
                            child: Stack(
                                alignment: Alignment.center,
                                clipBehavior: Clip.none,
                                children: [
                                  FlColorSchemeBox(
                                      key: ValueKey('seed-tile:$t'),
                                      scheme: _derived(int.parse(
                                          t.replaceFirst('0x', ''),
                                          radix: 16)),
                                      isSelected:
                                          seedToStored(m.seedColor.toARGB32()) ==
                                              t,
                                      onPressed: () {
                                        setState(() => _removable = null);
                                        m.setField('ui_seed', t);
                                      },
                                      onLongPress: m.customSeeds.contains(t)
                                          ? () => setState(
                                              () => _removable =
                                                  _removable == t ? null : t)
                                          : null),
                                  if (_removable != null && _removable == t)
                                    Padding(
                                        padding: const EdgeInsets.all(8),
                                        child: IconButton.filledTonal(
                                            key: const ValueKey('seed-remove'),
                                            onPressed: () => _handleDel(t),
                                            padding: const EdgeInsets.all(12),
                                            iconSize: 30,
                                            icon: Icon(Icons.delete,
                                                color: cs.primary))),
                                ])),
                      if (_removable == null)
                        SizedBox(
                            width: itemWidth,
                            height: itemWidth,
                            child: Padding(
                                padding: const EdgeInsets.all(4),
                                child: IconButton.filledTonal(
                                    key: const ValueKey('seed-add'),
                                    onPressed: _handleAdd,
                                    iconSize: 32,
                                    icon: Icon(Icons.add, color: cs.primary)))),
                    ]);
              })),
          const SizedBox(height: 16),
          // ── 纯黑模式：复制自 _PrueBlackItem 的 ListItem.switchItem 版式 ──
          _FlSwitchRow(
              key: const ValueKey('pure-black'),
              icon: Icons.contrast,
              label: kThemePureBlackLabel,
              value: m.pureBlack,
              onChanged: (v) => m.setField('ui_pure_black', v)),
          const SizedBox(height: 16),
          // ── 文本缩放：复制自 _TextScaleFactorItem；2026-11-15 去掉开关，滑条直接可拖 ──
          Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16),
              child: Row(
                  spacing: 12,
                  children: [
                    Icon(Icons.text_fields, color: cs.onSurfaceVariant),
                    Text(kThemeTextScaleLabel,
                        style: Theme.of(context)
                            .textTheme
                            .titleSmall
                            ?.copyWith(color: cs.onSurfaceVariant)),
                    Expanded(
                        child: Slider(
                            key: const ValueKey('slider:text_scale'),
                            padding: EdgeInsets.zero,
                            min: _minTextScale,
                            max: _maxTextScale,
                            divisions: 12,
                            value: raw,
                            onChanged: (v) => m.setField('ui_text_scale',
                                double.parse(v.toStringAsFixed(2))))),
                    Text('${(raw * 100).round()}%',
                        style: Theme.of(context).textTheme.titleMedium),
                  ])),
        ]);
  }
}

/// 复制自 FlClash `ListItem.switchItem` 的单行版式（图标 + 12 间隙 + 标题 + 右侧开关）。
class _FlSwitchRow extends StatelessWidget {
  const _FlSwitchRow(
      {super.key,
      required this.icon,
      required this.label,
      required this.value,
      required this.onChanged});

  final IconData icon;
  final String label;
  final bool value;
  final ValueChanged<bool> onChanged;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    // 整行可点（FlClash 的 ListItem.switchItem 也是整行触发 delegate），
    // 只让开关可点的话，行中间那大片空白点了没反应，看着就像控件坏了。
    return InkWell(
        onTap: () => onChanged(!value),
        child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
            child: Row(children: [
              Icon(icon, color: cs.onSurfaceVariant),
              const SizedBox(width: 12),
              Expanded(
                  child: Text(label,
                      style: Theme.of(context)
                          .textTheme
                          .titleSmall
                          ?.copyWith(color: cs.onSurfaceVariant))),
              Switch(value: value, onChanged: onChanged),
            ])),
    );
  }
}

/// 复制自 FlClash `_PaletteDialog`（250×250 色相环 + 饱和度/明度方块 + 底部 hex 预览 +
/// 取消/确定），取色画布见 flclash_palette.dart 的 FlPalette。
class _PaletteDialog extends StatefulWidget {
  const _PaletteDialog();

  @override
  State<_PaletteDialog> createState() => _PaletteDialogState();
}

class _PaletteDialogState extends State<_PaletteDialog> {
  final _controller = ValueNotifier<ui.Color>(const Color(0xFF3F51B5));

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
        constraints: settingsDialogConstraints(context,
            preferred: 360, minWidth: 320, maxWidth: 420),
        title: const Text(kThemePaletteDialogTitle),
        content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              FlPalette(controller: _controller),
              const SizedBox(height: 24),
              ValueListenableBuilder(
                  valueListenable: _controller,
                  builder: (_, color, _) => FilledButton(
                      onPressed: () {},
                      child: Text(
                          '#${color.toARGB32().toRadixString(16).substring(2).toUpperCase()}'))),
            ])),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text(kTermCancel)),
          TextButton(
              onPressed: () => Navigator.pop(context, _controller.value),
              child: const Text(kTermConfirm)),
        ]);
  }
}
