import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 走**真实 WoaApp 树**的启动路径测试。
///
/// autostart_test.dart 那三条是直接 `AppModel(fakeEngine:..)..boot()`，没有 widget
/// 树，于是 `onToast` 永远是 null，`_toast` 走 `?.` 静默返回 —— 而真机上 boot() 恰恰
/// 死在这一步：`connect()` 里那句 `_toast('已指向 …')` 用 `ScaffoldMessenger.of(context)`
/// 抛异常（那个 context 在 MaterialApp 之上， messenger 在它下面），autostart 分支再也
/// 到不了。症状是 `--autostart=1` 静默不启动，界面上连一句错误都没有（catchError 里
/// 又调同一个 _toast，二次抛出）。所以这两条测试必须泵 `WoaApp`，否则证明不了任何事。
class _FakeEngine extends EngineClient {
  _FakeEngine({this.devices = const []});
  final List<String> devices;
  final calls = <String>[];

  @override
  Future<void> start() async {
    state.alive = true;
  }

  @override
  Future<void> stop() async {}

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(method);
    switch (method) {
      case 'config.load':
        return {'data': {'auto_delay_enabled': false}};
      case 'device.scan':
        return {'devices': devices};
      case 'device.connect':
        return {'ok': true};
      case 'bot.start':
        return {'running': true};
    }
    return {'ok': true};
  }
}

/// 按真插件的返回形状 mock：is* 回 bool、get* 回矩形、其余回 null。
/// 全回 null 会让 window_manager 自己炸类型错误，把真正的失败原因盖掉。
/// [shadowThrows] 复现 Windows 真机：`setHasShadow` 是 macOS 专属的，必抛。
void installChannel(List<String> seen, {bool shadowThrows = false}) {
  const boolMethods = {
    'isFullScreen',
    'isMaximized',
    'isMinimized',
    'isAlwaysOnTop',
    'isMovable',
    'isClosable',
    'isResizable',
    'isSkipTaskbar',
    'isVisible',
  };
  TestWidgetsFlutterBinding.ensureInitialized()
      .defaultBinaryMessenger
      .setMockMethodCallHandler(const MethodChannel('window_manager'),
          (call) async {
    final m = call.method;
    seen.add(m);
    if (m == 'setHasShadow' && shadowThrows) {
      throw MissingPluginException('no implementation for $m');
    }
    if (boolMethods.contains(m)) return false;
    // 插件里 getScaleFactor 是 `as double`，回矩形会让它 cast 失败、整条
    // waitUntilReadyToShow 直接 reject，回调里的 show/focus 根本走不到。
    if (m == 'getScaleFactor') return 1.0;
    if (m == 'getOpacity') return 1.0;
    if (m.startsWith('get')) {
      return {'x': 0.0, 'y': 0.0, 'width': 1180.0, 'height': 780.0};
    }
    return null;
  });

  // setAlignment(center) 会去问 screen_retriever 要显示器信息；不 mock 它，
  // waitUntilReadyToShow 就永远走不到回调，我要测的那四步根本不执行。
  const display = {
    'id': '1',
    'name': 'mock',
    'size': {'width': 1920.0, 'height': 1080.0},
    'visiblePosition': {'dx': 0.0, 'dy': 0.0},
    'visibleSize': {'width': 1920.0, 'height': 1040.0},
    'scaleFactor': 1.0,
  };
  TestWidgetsFlutterBinding.ensureInitialized()
      .defaultBinaryMessenger
      .setMockMethodCallHandler(
          const MethodChannel('dev.leanflutter.plugins/screen_retriever'),
          (call) async {
    seen.add('screen_retriever.${call.method}');
    switch (call.method) {
      case 'getCursorScreenPoint':
        return {'dx': 0.0, 'dy': 0.0};
      case 'getAllDisplays':
        return {'displays': [display]};
      case 'getPrimaryDisplay':
        return display;
    }
    return null;
  });
}

void main() {
  testWidgets('真树里 --autostart=1：提示要真能落到底栏，且必须走到 bot.start',
      (tester) async {
    final seen = <String>[];
    installChannel(seen);
    final e = _FakeEngine(devices: ['127.0.0.1:16384']);
    final m = AppModel(fakeEngine: e);
    final notes = <String>[];
    m.onStatus = notes.add;
    await tester.pumpWidget(
        WoaApp(model: m, deviceArg: '127.0.0.1:16384', autostartArg: '1'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));

    expect(e.calls, contains('device.connect'));
    // 2026-11-15 起成功/信息类不再弹 SnackBar，落底栏（分流口径见 DESIGN.md）。
    // boot 后面还有 start()，底栏只留最后一条，整条链靠 onStatus 验。
    expect(notes, containsAllInOrder(['已指向 127.0.0.1:16384', '引擎已开始运行']));
    expect(find.text('引擎已开始运行'), findsOneWidget,
        reason: '底栏没出现提示 —— 说明 _status 压根没被调用，或者渲染时抛了');
    expect(find.byType(SnackBar), findsNothing,
        reason: '成功类消息不许再弹黑框');
    expect(e.calls, contains('bot.start'),
        reason: 'boot() 在 autostart 分支之前就被 toast 的异常吃掉了');
    // 卸载交给 widget 自己 dispose（_WoaAppState.dispose 里就是它），测试再 dispose
    // 一次就是 double dispose
    await tester.pumpWidget(const SizedBox());
    await tester.pump();
  });

  testWidgets('setHasShadow 在 Windows 上必抛，但不能带走 show/focus',
      (tester) async {
    final seen = <String>[];
    installChannel(seen, shadowThrows: true);
    final e = _FakeEngine(devices: []);
    final m = AppModel(fakeEngine: e);
    await tester.pumpWidget(WoaApp(model: m));
    for (var i = 0; i < 3; i++) {
      await tester.pump(const Duration(seconds: 1));
    }

    expect(seen, contains('setHasShadow'), reason: '没走到那一步，测不到重点');
    expect(seen, contains('show'), reason: '第一个步骤抛异常就把整串跳过了');
    expect(seen, contains('focus'));
    await tester.pumpWidget(const SizedBox());
    await tester.pump();
  });
}
