import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _Quiet extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(
    String method, [
    Map<String, Object?>? params,
  ]) async {
    if (method == 'config.load') return {'data': {}};
    if (method == 'runtime.stats') return {'ok': true, 'dry_run': false};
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
  testWidgets('默认隐藏金币与通知入口，开发者页用标签集中展示三组配置', (tester) async {
    final m = await boot(tester);
    m.setPage(navIndexOf('设置'));
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('settings-row:开发者选项')), findsOneWidget);
    expect(find.byKey(const ValueKey('settings-row:自动领取金币')), findsNothing);
    expect(find.byKey(const ValueKey('settings-row:手机通知')), findsNothing);

    await tester.tap(
      find.byKey(const ValueKey('settings-row:开发者选项')),
      warnIfMissed: false,
    );
    await tester.pumpAndSettle();

    expect(find.text('开发者选项'), findsNWidgets(2));
    expect(find.byKey(const ValueKey('developer-tab-main')), findsOneWidget);
    expect(find.byKey(const ValueKey('developer-tab-gold')), findsOneWidget);
    expect(find.byKey(const ValueKey('developer-tab-notify')), findsOneWidget);
    expect(
      find.byKey(const ValueKey('switch:developer_mode_enabled')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey('switch:developer_rpc_diagnostics_enabled')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey('switch:developer_dry_run_enabled')),
      findsOneWidget,
    );
    expect(find.textContaining('后端日志'), findsOneWidget);
    expect(find.textContaining('全量'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('developer-tab-gold')));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('switch:gold_shop_enabled')),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey('gold-shop-refresh')), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('developer-tab-notify')));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('switch:mobile_notify_enabled')),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const ValueKey('developer-tab-main')));
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const ValueKey('switch:developer_mode_enabled')),
    );
    await tester.pump();
    expect(m.config['developer_mode_enabled'], isTrue);
    expect(m.engine.logVisibility.developerMode, isTrue);

    await tester.tap(find.byKey(const ValueKey('settings-back')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('settings-row:开发者选项')), findsOneWidget);
    expect(find.byKey(const ValueKey('settings-row:自动领取金币')), findsOneWidget);
    expect(find.byKey(const ValueKey('settings-row:手机通知')), findsOneWidget);
    m.dispose();
  });
}
