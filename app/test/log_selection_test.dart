import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 日志面板的"能选、能复制"。两条路都要验，因为它们解决的是不同问题：
///   拖选 + Ctrl+C —— 抓一小段贴给别人；只有 SelectionArea 才跨得行。
///   复制全部 —— 整份 5000 行；拖选够不到没渲染出来的行，所以必须有这个按钮。
class _FakeEngine extends EngineClient {
  _FakeEngine();
  final notes = <String>[];
  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async =>
      {'ok': true};
  @override
  void note(String text) {
    notes.add(text);
    super.note(text);
  }
}

Future<AppModel> openLogs(WidgetTester tester, EngineClient e) async {
  await tester.binding.setSurfaceSize(const Size(1180, 900));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: e);
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  m.setPage(navIndexOf('日志'));
  await tester.pumpAndSettle();
  // 不在这儿 dispose：日志一到达就起 120ms 合并 Timer，用例结尾必须自己收，
  // 否则 flutter_test 报 pending Timer。
  return m;
}

/// 剪贴板是平台通道，测试里必须自己接住，否则 setData 静默丢失。
void mockClipboard(WidgetTester tester) {
  _copied = '';
  tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform, (call) async {
    if (call.method == 'Clipboard.setData') {
      _copied = (call.arguments as Map)['text'] as String;
    }
    return null;
  });
  addTearDown(() => tester.binding.defaultBinaryMessenger
      .setMockMethodCallHandler(SystemChannels.platform, null));
}

String _copied = '';

void main() {
  testWidgets('日志行落在 SelectionArea 里，拖完再复制能真的进剪贴板', (tester) async {
    final e = _FakeEngine();
    final m = await openLogs(tester, e);
    mockClipboard(tester);
    // 走 note() 而不是直接塞 ring：面板只在下一次合并通知时重建，手塞 ring
    // 会得到「这两行没渲染出来」的假阴性。
    m.engine.note('✅ 画面正常，脚本启动');
    m.engine.note('>>> [模式] 触控: uiautomator2');
    m.poke(); // 面板靠合并通知重建；没 boot 起来时那条链不存在，这里手动点一下
    await tester.pumpAndSettle();

    expect(find.byType(SelectionArea), findsOneWidget,
        reason: '没有 SelectionArea 就选不了；逐行 SelectableText 跨不过行界');
    // 行是 Text.rich（两个 span），find.text 只认 Text.data，必须走 findRichText
    final line = find.textContaining('画面正常，脚本启动', findRichText: true);
    expect(line, findsOneWidget);

    final rect = tester.getRect(line);
    final p = await tester.createGesture(kind: PointerDeviceKind.mouse);
    // 从时间戳后面一点起拖，一直拖到行尾前：只拖 96px 会整段停在时间戳里，
    // 复制出来是「0:01:47.」这种半截戳，看着像选择失败其实选到了东西
    final from = Offset(rect.left + 24, rect.center.dy);
    final to = Offset(rect.right - 12, rect.center.dy);
    await p.addPointer(location: from);
    addTearDown(p.removePointer);
    await tester.pump();
    await p.down(from);
    await tester.pump();
    for (var i = 1; i <= 10; i++) {
      await p.moveTo(Offset.lerp(from, to, i / 10)!);
      await tester.pump(const Duration(milliseconds: 16));
    }
    await p.up();
    await tester.pumpAndSettle();

    // 复制走 SelectableRegion 注册的那个 Action —— 和按 Ctrl+C 是同一条路
    Actions.invoke(tester.element(line), CopySelectionTextIntent.copy);
    await tester.pumpAndSettle();
    expect(_copied, contains('画面正常'),
        reason: '拖选之后复制出来是空的或别处内容：[$_copied]');
    expect(_copied, isNot(contains('触控: uiautomator2')),
        reason: '只拖了第一行，第二行不该跟着被复制');
    m.dispose();
  });

  testWidgets('复制全部：整份进剪贴板，并且说一句复制了几行', (tester) async {
    final e = _FakeEngine();
    final m = await openLogs(tester, e);
    mockClipboard(tester);
    for (var i = 0; i < 3; i++) {
      m.engine.note('流水行 $i');
    }
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('log-copy-all')));
    await tester.pumpAndSettle();

    expect(_copied, isNotEmpty, reason: '点了复制全部，剪贴板却是空的');
    final c = _copied;
    expect(c.split('\n').where((l) => l.isNotEmpty).length, 3,
        reason: '三行日志没抄全：$c');
    expect(c, contains('流水行 2'));
    // 粘出去的东西要和面板上看到的一致：行首是 [时:分:秒.厘秒] 时间戳
    expect(c.split('\n').first,
        matches(RegExp(r'^\[\d{2}:\d{2}:\d{2}\.\d{2}\] ')),
        reason: '时间戳格式和显示不一致：$c');
    expect(e.notes.last, contains('已复制 3 行'), reason: '没说复制了几行');
    m.dispose();
  });
}
