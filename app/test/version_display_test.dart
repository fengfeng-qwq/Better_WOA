import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/copy.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';
import 'package:woa_better/version.dart';

import 'support/lib_sources.dart';

/// 版本可见性（B7+B8）：出问题时得能说清「这个 exe 是哪一版、哪一笔提交」。
///
/// 分三层钉，缺一层就会出现"看着有、其实是假的"：
///   · 措辞格式 —— 用**假值**算，改措辞会红，不会静默漂；
///   · 真的渲染出来了 —— 只有关于页这一条，用真值找；
///   · 没注入时是 dev-build —— 不是空串，也不是从哪抄来的 1.0.0。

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

void main() {
  test('措辞格式：假值也要算得出来', () {
    expect(versionLine('1.2.3', 'abc1234'), '版本 1.2.3 · 提交 abc1234');
    // 标题带版本后缀这件事，被人改回光秃秃的应用名时这里会红
    expect(kAppWindowTitle, 'Better WOA · dev-build');
  });

  test('没注入 --dart-define 时是 dev-build，而不是空串', () {
    // flutter test 这条路径本来就不带 dart-define，走的正是兜底分支
    expect(appVersion, 'dev-build');
    expect(appGitSha, 'dev-build');
  });

  testWidgets('关于页真的把版本行渲染出来了，设置页不再有它', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1440, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final m = AppModel(fakeEngine: _Quiet());
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    await tester.pumpAndSettle();

    // 标题行那个位置已经很挤（种子 chip + 三个按钮），版本只在关于页；
    // 屏幕上另有 OS 标题栏那条，它由 C++ 侧从 pubspec 取，不在 Dart 测试范围内。
    m.setPage(navIndexOf('设置'));
    await tester.pumpAndSettle();
    expect(find.text(versionLine(appVersion, appGitSha)), findsNothing,
        reason: '版本行已搬进关于页，设置页头部不该再有它');

    await tester.tap(find.byKey(const ValueKey('settings-row:关于')));
    await tester.pumpAndSettle();
    expect(find.text(versionLine(appVersion, appGitSha)), findsOneWidget,
        reason: '关于页那完整一行不见了 —— 这次改动等于没落地');
    m.dispose();
  });

  test('UI 代码里不许出现硬编码的版本号', () {
    // main.dart 拆 part 后版本相关的渲染散在 pages/ 里，口径跟着走
    final src = uiPages();
    final hits = RegExp(r"'[0-9]+\.[0-9]+\.[0-9]+(([-+][0-9A-Za-z.-]+)?)?'")
        .allMatches(src)
        .map((m) => m.group(0))
        .toList();
    expect(hits, isEmpty, reason: '版本号只能来自 version.dart 的注入，别在 widget 里写死：$hits');
  });
}
