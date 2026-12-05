import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 「暂停」按钮的两条规矩，都是照抄 Tk 的口径（gui_launcher.py:5495/5573/5581）：
///   1) 引擎没在跑就不许点 —— 原来门的是 alive（桥活着），而桥一直活着，
///      所以停在待命时这枚按钮也亮着，点下去只是把界面状态翻着玩。
///   2) 启动之后一律是"继续"态 —— 引擎的 start() 不清 paused（只有 stop() 清），
///      而通知又按 kind 二选一，于是暂停→停止→再启动，按钮还写着"继续"。
class _FakeEngine extends EngineClient {
  _FakeEngine();
  final calls = <String>[];
  // 关窗收尾要看的是"先后"：bot.stop 必须排在杀桥之前，否则当日统计不落地
  final seq = <String>[];
  @override
  Future<void> start() async => state.alive = true;
  @override
  Future<void> stop() async {
    seq.add('engine.stop');
    state.alive = false;
  }

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(method);
    seq.add('rpc:$method');
    return {'ok': true};
  }
}

Future<AppModel> openOverview(WidgetTester tester, EngineClient e) async {
  await tester.binding.setSurfaceSize(const Size(1180, 900));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: e);
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  return m;
}

void main() {
  test('通知合并：带哪个字段更新哪个，没带的保持原样', () {
    final s = EngineState(running: true, paused: true);
    // 停止/启动通知现在会同时带 running 和 paused —— 这正是修复的关键
    s.applyNotification({'kind': 'running', 'running': true, 'paused': false});
    expect(s.paused, isFalse, reason: 'running 通知里捎带的 paused 必须生效');
    s.applyNotification({'kind': 'paused', 'paused': true});
    expect(s.running, isTrue, reason: '只带 paused 时不该把 running 抹成 false');
    expect(s.paused, isTrue);
    s.applyNotification({'kind': 'running', 'running': false, 'paused': false});
    expect(s.running, isFalse);
    expect(s.paused, isFalse);
  });

  testWidgets('引擎没启动时「暂停」不可点，点了也不发请求', (tester) async {
    final e = _FakeEngine();
    final m = await openOverview(tester, e);
    e.state.alive = true;
    e.state.running = false;
    m.poke();
    await tester.pumpAndSettle();

    final btn = find.widgetWithText(OutlinedButton, '暂停');
    expect(btn, findsOneWidget, reason: '待命时按钮该写"暂停"');
    final ob = tester.widget<OutlinedButton>(btn);
    expect(ob.onPressed, isNull, reason: '没在跑却可点，就是让人点了以为生效');
    await tester.tap(btn, warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(e.calls, isNot(contains('bot.pause')), reason: '禁用态不该发出请求');
    m.dispose();
  });

  testWidgets('运行中可以点，点一次发一条 bot.pause；启动通知把暂停态清掉',
      (tester) async {
    final e = _FakeEngine();
    final m = await openOverview(tester, e);
    e.state.alive = true;
    e.state.running = true;
    m.poke();
    await tester.pumpAndSettle();

    await tester.tap(find.widgetWithText(OutlinedButton, '暂停'));
    await tester.pumpAndSettle();
    expect(e.calls, contains('bot.pause'));

    // 桥回的 paused=true 落到界面上就该是"继续"
    e.state.applyNotification({'kind': 'paused', 'paused': true});
    m.poke();
    await tester.pumpAndSettle();
    expect(find.widgetWithText(OutlinedButton, '继续'), findsOneWidget);

    // 停止 → 启动：通知带 running+paused=false，界面必须回到"暂停"
    e.state.applyNotification({
      'kind': 'running', 'running': true, 'paused': false
    });
    m.poke();
    await tester.pumpAndSettle();
    expect(find.widgetWithText(OutlinedButton, '暂停'), findsOneWidget,
        reason: '启动后还停在"继续"，就是用户报的那个被记忆住的暂停态');
    m.dispose();
  });

  test('关窗收尾：bot.stop 必须排在杀桥之前', () async {
    final e = _FakeEngine();
    final m = AppModel(fakeEngine: e);
    e.state.running = true;
    await m.shutdownForClose();
    expect(e.seq, ['rpc:bot.stop', 'engine.stop'],
        reason: '先杀桥的话 bot.stop 发不出去，当日 woa_stats.csv 就不落盘');
    m.dispose();
  });

  test('没在跑：关窗不该白发 bot.stop', () async {
    final e = _FakeEngine();
    final m = AppModel(fakeEngine: e);
    e.state.running = false;
    await m.shutdownForClose();
    expect(e.seq, ['engine.stop']);
    m.dispose();
  });

  testWidgets('总操作数按基座口径算：进场 + 离场 + 机位处理数', (tester) async {
    final e = _FakeEngine();
    final m = await openOverview(tester, e);
    m.stats = {'approach': 3, 'depart': 2, 'stand_count': 4};
    m.poke();
    await tester.pumpAndSettle();
    expect(find.text('9 次'), findsOneWidget,
        reason: '基座 gui_launcher.py:1711 是 approach+depart+stand_count');
    m.dispose();
  });
}
