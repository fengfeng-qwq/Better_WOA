// 总览「配置文件」卡片：存过档的机场显示「XXX机场配置」，没存过档显示「默认配置」。
//
// 口径是**档存在**而不是「与默认有差异」：空覆盖、覆盖与默认相同的档都要显示机场配置。
// 最后一条 widget 用例同时钉住旧写法（显示 config.json 文件名）已经不在屏幕上。
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _QuietEngine extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(String method,
          [Map<String, Object?>? params]) async =>
      {};
}

void main() {
  late AppModel m;

  setUp(() {
    m = AppModel(fakeEngine: _QuietEngine());
    m.config = {'bonus_staff': false};
    m.airportOverrideKeys = ['bonus_staff'];
    m.airportProfiles = {
      'ZRH': {
        'note': '',
        'overrides': {'bonus_staff': true}
      },
      'INN': {'note': '', 'overrides': <String, Object?>{}},
      'SYD': {'note': '', 'overrides': {'bonus_staff': false}},
    };
  });
  tearDown(() => m.dispose());

  test('存过档的机场显示该机场配置', () {
    expect(m.configSourceLabel('ZRH'), 'ZRH机场配置');
  });

  test('空覆盖 / 与默认相同的档仍算存过档（口径是存在，不是差异）', () {
    expect(m.airportDiffCount('INN'), 0, reason: '前提：空覆盖确实无差异');
    expect(m.airportDiffCount('SYD'), 0, reason: '前提：覆盖值与默认相同');
    expect(m.configSourceLabel('INN'), 'INN机场配置');
    expect(m.configSourceLabel('SYD'), 'SYD机场配置');
  });

  test('没存过档 / 没识别出机场显示默认配置', () {
    expect(m.configSourceLabel('LHR'), '默认配置');
    expect(m.configSourceLabel(null), '默认配置');
  });

  testWidgets('总览卡片按档存在渲染，不再显示文件名', (tester) async {
    m.engine.state.airport = 'ZRH';
    m.engine.state.configPath = r'E:\fake\config.json';
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: ListenableBuilder(
                listenable: m, builder: (_, __) => Overview(model: m)))));
    await tester.pumpAndSettle();
    expect(find.text('ZRH机场配置'), findsOneWidget);
    expect(find.text('config.json'), findsNothing);

    m.engine.state.airport = 'LHR';
    m.poke();
    await tester.pumpAndSettle();
    expect(find.text('默认配置'), findsOneWidget);
    expect(find.text('ZRH机场配置'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
}