/// 外观子页那一路：配色变体、纯黑、文本缩放与自定义种子色（全是 UI-only 键，引擎不读）
part of '../main.dart';

extension AppModelTheme on AppModel {
  /// 外观子页新增的 UI-only 键：引擎不读，只影响界面（FlClash v0.8.93 行为级复刻）。
  /// 变体默认 tonalSpot —— 那是本仓库改这版之前 fromSeed 的默认，保持现有配色不变；
  /// FlClash 自己的默认是 content（内容），想换成一键的事。
  String get schemeVariant => '${config['ui_scheme_variant'] ?? 'tonalSpot'}';
  bool get pureBlack => config['ui_pure_black'] == true;
  double get textScale =>
      ((config['ui_text_scale'] as num?)?.toDouble() ?? 1.0).clamp(0.8, 1.4);
  List<String> get customSeeds => [
        for (final e in (config['ui_custom_seeds'] as List? ?? const [])) '$e'
      ];
  Color get seedColor {
    final s = '${config['ui_seed'] ?? ''}'.trim();
    final hex = int.tryParse(s.replaceFirst(RegExp('^0x'), ''), radix: 16);
    if (hex != null) return Color(hex);
    return Color(seedPalette[seedName] ?? 0xFF3F51B5);
  }

  void addCustomSeed(String stored) {
    if (!customSeeds.contains(stored)) {
      setField('ui_custom_seeds', [...customSeeds, stored]);
    }
    setField('ui_seed', stored);
  }

  void removeCustomSeed(String stored) {
    setField('ui_custom_seeds', [for (final s in customSeeds) if (s != stored) s]);
    if ('${config['ui_seed']}' == stored) {
      setField('ui_seed', seedToStored(seedPalette.values.first));
    }
  }

  void resetSeeds() {
    setField('ui_custom_seeds', <String>[]);
    setField('ui_seed', seedToStored(seedPalette.values.first));
  }
}
