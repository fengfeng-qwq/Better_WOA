import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _DeveloperConfigEngine extends EngineClient {
  _DeveloperConfigEngine(this.loaded);

  final Map<String, Object?> loaded;

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    if (method == 'config.load') return {'data': loaded};
    return {'ok': true};
  }
}

void main() {
  test('加载配置后同步开发者日志模式', () async {
    final engine = _DeveloperConfigEngine({'developer_mode_enabled': true});
    final model = AppModel(fakeEngine: engine);
    await model.reloadConfig();
    expect(engine.logVisibility.developerMode, isTrue);
    model.dispose();
  });

  test('切换开发者模式立即改变前端日志可见性', () async {
    final engine = _DeveloperConfigEngine({});
    final model = AppModel(fakeEngine: engine);
    await model.reloadConfig();
    expect(engine.logVisibility.developerMode, isFalse);
    model.setField('developer_mode_enabled', true);
    expect(engine.logVisibility.developerMode, isTrue);
    model.setField('developer_mode_enabled', false);
    expect(engine.logVisibility.developerMode, isFalse);
    model.dispose();
  });
}
