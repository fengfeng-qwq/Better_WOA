import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// `--autostart=1` 是通宵挂机自测的入口：桌面上挂着游戏时不能靠合成点击去戳窗口
/// （那是假故障源），必须有一条和「开始」按钮同一条代码路径的启动方式。
/// 这里钉住它的三种情形：有设备才启动、没设备就放弃并说话、没开这个开关就什么都不做。
class _FakeEngine extends EngineClient {
  _FakeEngine({this.devices = const []});
  final List<String> devices;
  final calls = <String>[];
  final notes = <String>[];

  @override
  Future<void> start() async {
    state.alive = true;
  }

  @override
  Future<void> stop() async {}

  @override
  void note(String text) => notes.add(text);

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

void main() {
  test('有设备：autostart 走 bot.start，且先连的是扫到的那台', () async {
    final e = _FakeEngine(devices: ['127.0.0.1:16384']);
    final m = AppModel(fakeEngine: e)
      ..pendingDevice = '127.0.0.1:16384'
      ..autostart = true;
    await m.boot();
    expect(e.calls, contains('device.connect'));
    expect(e.calls, contains('bot.start'), reason: '开了 autostart 却没启动');
    expect(m.engine.state.running, isFalse,
        reason: 'running 只认桥的通知，这里没通知，界面不该自己点亮');
    m.dispose();
  });

  test('没设备：放弃并说一句，绝不拿猜测的序列号去 start', () async {
    final e = _FakeEngine(devices: []);
    final m = AppModel(fakeEngine: e)
      ..pendingDevice = '127.0.0.1:16384'
      ..autostart = true;
    await m.boot();
    expect(e.calls, isNot(contains('bot.start')), reason: '没设备还启动');
    expect(e.notes.any((n) => n.contains('自启动放弃')), isTrue,
        reason: '静默放弃就是"点了没反应"那一类老毛病：${e.notes}');
    m.dispose();
  });

  test('没开 autostart：boot 不碰 bot.start', () async {
    final e = _FakeEngine(devices: ['127.0.0.1:16384']);
    final m = AppModel(fakeEngine: e)..pendingDevice = '127.0.0.1:16384';
    await m.boot();
    expect(e.calls, contains('device.connect'));
    expect(e.calls, isNot(contains('bot.start')));
    m.dispose();
  });
}
