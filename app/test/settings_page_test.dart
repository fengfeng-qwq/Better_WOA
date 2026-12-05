import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/design.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 设置页 = 入口行 + 子页。
///
/// 钉四件事：
///   · 主页默认显示五行入口（外观/防检测设置/防卡死/设备与方案/开发者选项），不是分组卡片
///   · 自动领取金币与手机通知只在开发者模式开启后出现
///   · 点行进入子页且控件真的在；返回按钮回主页
///   · 配置页上这些组一个都看不见（搬了一半两边都留是最常见的退法）
///   · 分组 page 标记与入口行清单一致，漏一组就是"谁也看不见"
class _Quiet extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(
    String method, [
    Map<String, Object?>? params,
  ]) async {
    if (method == 'config.load') return {'data': {}};
    if (method == 'runtime.stats') return {'ok': true};
    if (method == 'runtime.status') return {'rotation': null};
    return {'ok': true};
  }
}

Future<AppModel> boot(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(1280, 2400));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: _Quiet());
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  await tester.pumpAndSettle();
  return m;
}

void main() {
  test('分组归属：七个设置组都在 settings，轮转单独一页', () {
    String pageOf(String title) =>
        configGroups.firstWhere((g) => g.title == title).page;
    for (final t in [
      '外观',
      '手机通知',
      '设备与方案',
      '防检测设置',
      '防卡死',
      '自动领取金币',
      '开发者选项',
    ]) {
      expect(pageOf(t), 'settings', reason: '$t 应在设置页');
    }
    expect(pageOf('机场与轮转'), 'rotation');
    for (final g in configGroups) {
      expect(
        ['config', 'rotation', 'settings'].contains(g.page),
        isTrue,
        reason: '${g.title} 的 page 标记不认识：${g.page}',
      );
    }
  });

  testWidgets('主页是入口行；点行进子页、返回回主页；配置页看不见这些组', (tester) async {
    final m = await boot(tester);
    m.setPage(navIndexOf('设置'));
    await tester.pumpAndSettle();
    for (final k in ['外观', '防检测设置', '防卡死', '设备与方案', '开发者选项']) {
      expect(
        find.byKey(ValueKey('settings-row:$k')),
        findsOneWidget,
        reason: '入口行缺失：$k',
      );
    }
    expect(find.byKey(const ValueKey('settings-row:自动领取金币')), findsNothing);
    expect(find.byKey(const ValueKey('settings-row:手机通知')), findsNothing);
    expect(
      find.text('尚未生效：推送仍由桌面原程序发送'),
      findsNothing,
      reason: '普通模式不应显示手机通知入口',
    );

    await tester.tap(find.byKey(const ValueKey('settings-row:防检测设置')));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('settings-field:click_jitter')),
      findsOneWidget,
      reason: '子页里控件必须真的在',
    );
    expect(
      find.text('防检测设置'),
      findsOneWidget,
      reason: '组名只能出现在页头一次，卡片里再顶一行就是同句重复',
    );
    expect(find.byKey(const ValueKey('settings-back')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('settings-back')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('settings-row:防检测设置')), findsOneWidget);

    m.setPage(navIndexOf('配置'));
    await tester.pumpAndSettle();
    for (final t in [
      '防检测设置',
      '防卡死',
      '设备与方案',
      '手机通知',
      '外观',
      '自动领取金币',
      '开发者选项',
    ]) {
      expect(find.text(t), findsNothing, reason: '$t 搬走了却还在配置页');
    }
    m.dispose();
  });
}
