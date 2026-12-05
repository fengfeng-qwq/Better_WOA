// 拖动代理与加段图标的验收。
//
// 两件事都是"截图看着像对"但需要可判定判据的：
// 1) 代理层不能给底色 —— 有底色时它会把行下面 Padding 的透明留白填上，
//    观感就是"底部圆角下面又多出一小块"。判据是代理 Material 的 color。
// 2) 加段按钮的图标与顶栏建档统一成加号。
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _Quiet extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(String method,
          [Map<String, Object?>? params]) async =>
      {'ok': true};
}

Future<AppModel> _boot(WidgetTester tester) async {
  await tester.binding.setSurfaceSize(const Size(1180, 900));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: _Quiet());
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  m.setField('airport_rotation_enabled', true);
  m.setField('airport_rotation', [
    {'airport': 'SXM', 'minutes': 15},
    {'airport': 'NGO', 'minutes': 25},
  ]);
  m.setPage(navIndexOf('轮转'));
  await tester.pumpAndSettle();
  return m;
}

/// 所有 elevation > 0 的 Material 就是拖动代理（行自己那层是 0）。
List<Material> _proxies(WidgetTester tester) => tester
    .widgetList<Material>(find.byType(Material))
    .where((w) => w.elevation > 0)
    .toList();

void main() {
  testWidgets('轮转页拖动代理不给底色：否则行下留白会被填成直角块',
      (tester) async {
    final m = await _boot(tester);
    final drag = find.byKey(const ValueKey('rot-drag-0'));
    expect(drag, findsOneWidget);
    final g = await tester.startGesture(tester.getCenter(drag));
    await tester.pump(const Duration(milliseconds: 300));
    await g.moveBy(const Offset(0, 30));
    await tester.pump(const Duration(milliseconds: 100));

    final proxies = _proxies(tester);
    expect(proxies, isNotEmpty, reason: '拖动中应该已经出现代理层');
    for (final p in proxies) {
      // 有底色时，代理的 PhysicalShape 会按自己的 shape 铺一层填充，
      // 把行下面 Padding 的 6px 透明留白填上 —— 就是图三那一小块。
      expect(p.color, Colors.transparent,
          reason: '代理必须透明底色，只留阴影（实得 ${p.color}）');
      expect(p.borderRadius, isNotNull,
          reason: '代理要给圆角，否则拖起来变直角（就是图一）');
    }
    await g.up();
    await tester.pumpAndSettle();
    m.dispose();
  });

  testWidgets('加段按钮用加号，与顶栏建档图标一致', (tester) async {
    final m = await _boot(tester);
    final btn = tester.widget<IconButton>(
        find.byKey(const ValueKey('rot-add')));
    expect((btn.icon as Icon).icon, Icons.add,
        reason: '按定稿统一成加号（原来 playlist_add 的三条横线与铅笔线条密度不搭）');
    expect(find.byIcon(Icons.playlist_add), findsNothing,
        reason: '轮转页左栏不该再有 playlist_add');
    m.dispose();
  });
}
