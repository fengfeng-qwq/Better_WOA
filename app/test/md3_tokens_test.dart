import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/design.dart';

import 'support/lib_sources.dart';

/// MD3 令牌守卫：把"颜色走角色、圆角走令牌"钉成可执行的规矩。
///
/// 为什么用源码扫描而不是 widget 测试：这类违规的表现是"某个值悄悄写死了一个十六进制"，
/// 跑起来一切正常、只有换主题时才露馅；widget 测试看不见源码里的字面量。
/// 扫描的代价是偶尔误报，所以白名单写在这里并注明理由。
double _ratio(Color a, Color b) {
  final la = a.computeLuminance(), lb = b.computeLuminance();
  final hi = la > lb ? la : lb, lo = la > lb ? lb : la;
  return (hi + 0.05) / (lo + 0.05);
}

void main() {
  final design = File('lib/design.dart').readAsStringSync();
  // main.dart 拆 part 之后日志面板在 pages/logs.dart，只读 main.dart 会读不到就等于没违规。
  final main = uiPages();
  final all = design + main;

  test('颜色字面量只剩白名单里的两处（种子色 / 原生窗口底色）', () {
    final hex = RegExp(r'Color\(0x[0-9A-Fa-f]{8}\)')
        .allMatches(all)
        .map((m) => m.group(0)!)
        .toList();
    // 0xFF3F51B5：没有配置种子时 ColorScheme.fromSeed 的兜底种子，必须是个具体颜色。
    // 0xFF101418：WindowOptions.backgroundColor —— Flutter 画出第一帧之前的窗口底色，
    //   拿不到 Theme（那时还没有 BuildContext），不是 MD3 的面。
    const allowed = {'Color(0xFF3F51B5)', 'Color(0xFF101418)'};
    expect(hex.toSet().difference(allowed), isEmpty,
        reason: '还有写死的颜色没走 ColorScheme：${hex.toSet().difference(allowed)}');
    expect(hex.length, lessThanOrEqualTo(2),
        reason: '白名单里的两个各只该出现一次（实得 $hex）');
  });

  test('日志配色走 ColorScheme，不再用自己那套十六进制', () {
    expect(design.contains('const logColors'), isFalse,
        reason: 'logColors 那套写死的深色调色板已经废弃，改用 logColor(kind, scheme)');
    expect(design.contains('Color logColor(String kind, ColorScheme cs)'), isTrue,
        reason: 'logColor 必须接受 ColorScheme —— 否则换主题时日志不跟着走');
    // 日志面板的底必须是"反相面"，不是某个写死的深灰
    expect(main.contains('cs.inverseSurface'), isTrue,
        reason: '日志容器要用 MD3 的 inverseSurface（与页面相反的面）');
    expect(main.contains('0xFF0D1117'), isFalse);
  });

  test('日志在反相面上只用 onInverseSurface（MD3 的 on 配对）', () {
    for (final seed in seedPalette.keys) {
      for (final b in [Brightness.light, Brightness.dark]) {
        final cs = buildTheme(seed, b).colorScheme;
        final bg = cs.inverseSurface;
        for (final k in ['normal', 'success', 'error', 'highlight', 'method', 'stats', 'update', 'sponsor']) {
          expect(logColor(k, cs), cs.onInverseSurface,
              reason: '$seed/$b 下 $k 必须用 onInverseSurface，不能拿 container 当文字色');
        }
        for (final k in ['time', 'collapsed']) {
          final fg = logColor(k, cs);
          expect(fg, cs.onInverseSurface.withValues(alpha: 0.75));
          expect(_ratio(Color.alphaBlend(fg, bg), bg), greaterThanOrEqualTo(4.5),
              reason: '$seed/$b 下 $k 的合成对比度不足 4.5:1');
        }
        expect(_ratio(cs.onInverseSurface, bg), greaterThanOrEqualTo(4.5),
            reason: '$seed/$b 下 onInverseSurface / inverseSurface 对比度不足 4.5:1');
      }
    }
  });

  test('圆角只用 MD3 令牌档（4 / 8 / 12 / 16 / 28）', () {
    final vals = RegExp(r'circular\(([0-9.]+)\)')
        .allMatches(all)
        .map((m) => double.parse(m.group(1)!))
        .toSet();
    final tokens = <double>{4, 8, 12, 16, 28};
    expect(vals.difference(tokens), isEmpty,
        reason: '出现了非令牌的圆角：${vals.difference(tokens)}');
  });

  test('chip 与按钮的形状各归其位', () {
    // chip = MD3 small（8dp）；带文字的按钮 = 8dp 圆角矩形（house rule，M3 默认胶囊被显式改回）
    expect(RegExp(r'chipTheme: ChipThemeData\(').hasMatch(design), isTrue);
    expect(design.contains('shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8))'),
        isTrue);
    expect(design.contains('filledButtonTheme'), isTrue);
    expect(design.contains('outlinedButtonTheme'), isTrue);
    expect(design.contains('textButtonTheme'), isTrue);
  });

  test('导航栏与抽屉有显式令牌，不靠组件默认值碰运气', () {
    expect(design.contains('navigationRailTheme'), isTrue);
    expect(design.contains('indicatorShape: const StadiumBorder()'), isTrue,
        reason: 'MD3 的导航指示条是全圆');
    expect(design.contains('drawerTheme'), isTrue);
    expect(design.contains('Radius.circular(16)'), isTrue,
        reason: 'MD3 模态抽屉内侧 16dp 圆角');
  });
}
