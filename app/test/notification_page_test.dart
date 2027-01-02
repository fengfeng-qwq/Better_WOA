import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _NotifyEngine extends EngineClient {
  final List<String> calls = [];

  @override
  Future<Map<String, Object?>?> request(
    String method, [
    Map<String, Object?>? params,
  ]) async {
    calls.add(MapEntry(method, params).toString());
    if (method == 'config.load') return {'data': {}};
    if (method == 'runtime.stats') return {'ok': true, 'dry_run': false};
    if (method == 'runtime.status') return {'rotation': null};
    if (method == 'notify.test') {
      final channel = '${params?['channel']}';
      return channel == 'mobile'
          ? {'mobile': '已发送', 'windows': '未启用', 'message': '测试消息'}
          : {'mobile': '未启用', 'windows': '已发送', 'message': '测试消息'};
    }
    return {'ok': true};
  }
}

void main() {
  testWidgets('通知页三张渠道卡：开关在头部、展开出字段与独立测试按钮',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 2400));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final engine = _NotifyEngine();
    final m = AppModel(fakeEngine: engine);
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pumpAndSettle();
    m.setPage(navIndexOf('设置'));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('settings-row:通知')), findsOneWidget);
    expect(m.config['windows_notify_enabled'] ?? false, isFalse);
    expect(m.config['mobile_notify_enabled'] ?? false, isFalse);

    await tester.tap(find.byKey(const ValueKey('settings-row:通知')),
        warnIfMissed: false);
    await tester.pumpAndSettle();

    // 三张卡的头部开关都在（收起态就有），字段行只在展开后进树
    expect(find.byKey(const ValueKey('switch:windows_notify_enabled')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('switch:mobile_notify_enabled')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('switch:mobile_stats_report_enabled')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('settings-field:mobile_notify_webhook')),
        findsNothing);

    // 展开手机推送卡：字段行出现，测试按钮带 channel
    await tester.tap(find.text('手机推送'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('settings-field:mobile_notify_webhook')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('settings-field:mobile_notify_keyword')),
        findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('notify-send:mobile')));
    await tester.pumpAndSettle();
    expect(engine.calls, contains('MapEntry(notify.test: {channel: mobile})'));

    // 展开并测试 Windows 卡：只发 windows 渠道
    await tester.tap(find.text('Windows 通知'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('notify-send:windows')));
    await tester.pump();
    expect(engine.calls, contains('MapEntry(notify.test: {channel: windows})'));
    m.dispose();
  });

  testWidgets('开关头部切换写配置并触发保存', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 2400));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final engine = _NotifyEngine();
    final m = AppModel(fakeEngine: engine);
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pumpAndSettle();
    m.setPage(navIndexOf('设置'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('settings-row:通知')),
        warnIfMissed: false);
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('switch:windows_notify_enabled')));
    await tester.pumpAndSettle();
    expect(m.config['windows_notify_enabled'], isTrue);
    m.dispose();
  });
}
