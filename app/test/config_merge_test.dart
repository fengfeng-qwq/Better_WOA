import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/design.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// 前端只下发"我改过的键"，不再整份覆盖。
///
/// config.json 是 Tk 前端、这个前端、手改文件三方共用的。原先 saveConfig 把内存里
/// 的整份 map 发过去，等于"用我的快照替全世界保存"：长跑实例揣着过时快照一保存，
/// 别人刚改的子映射开关就被盖回去，症状是引擎整轮空转、界面"点了没反应"。
/// 现在按 _loaded 快照递归 diff，只带脏键，并声明 merge:true（桥那边按一层合并）。
///
/// 子映射的样本键用 `category_selection`：`modules` 已随配置页「模块」分组一起退役
/// （三项模块开关恒开，桥也不再把它推给引擎），拿死键当样本会让这条契约失去意义。
class _FakeEngine extends EngineClient {
  _FakeEngine(this.stored);

  /// 盘上"现在"有什么 —— config.load 的回包
  final Map<String, Object?> stored;
  final calls = <MapEntry<String, Map<String, Object?>?>>[];
  final toasts = <String>[];

  /// 下一次 config.save 的回包，失败用例自己摆
  Map<String, Object?>? saveReply;

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.load') return {'data': stored, 'path': 'fake/config.json'};
    if (method == 'config.save') return saveReply ?? {'path': 'fake/config.json', 'merged': true};
    return {'ok': true};
  }

  Map<String, Object?>? lastSave() {
    for (final c in calls.reversed) {
      if (c.key == 'config.save') return c.value;
    }
    return null;
  }

  int get saveCount => calls.where((c) => c.key == 'config.save').length;
}

/// 和当前 UI 状态完全一致的已加载配置：这样"没有改动"才是真的没有改动
Map<String, Object?> loaded({Map<String, Object?>? extra}) {
  final first = seedPalette.keys.first;
  return {
    'ui_seed': seedToStored(seedPalette[first]!),
    'theme_mode': 'dark',
    'theme': 'dark',
    'stand_max': 5,
    'category_selection': {'cargo': false, 'fleet': true, 'event': false},
    ...?extra,
  };
}

late _FakeEngine fake;
late AppModel m;

void setUp_() {
  fake = _FakeEngine(loaded());
  m = AppModel(fakeEngine: fake)
    ..onToast = ((s) => fake.toasts.add(s))
    ..onStatus = ((s) => fake.toasts.add(s));
}

void main() {
  test('改一个标量：payload 只有那一个键，且带 merge', () async {
    setUp_();
    await m.reloadConfig();
    m.setField('stand_max', 7);
    await m.saveConfig();
    final p = fake.lastSave()!;
    expect(p['merge'], isTrue, reason: '不带 merge 就是整份覆盖写');
    expect(p['data'], {'stand_max': 7},
        reason: '只该带上真正改过的这一个键：${p['data']}');
    m.dispose();
  });

  test('改子映射里的一个开关：只带那个子键，兄弟子键不下发', () async {
    setUp_();
    await m.reloadConfig();
    // 这就是 _mapPicker 的实际做法：从当前 map 复制一份再改一项
    m.setField('category_selection', {
      'cargo': true,
      'fleet': true,
      'event': false,
    });
    await m.saveConfig();
    final data = (fake.lastSave()!['data'] as Map).cast<String, Object?>();
    expect(data.keys, ['category_selection']);
    expect(data['category_selection'], {'cargo': true},
        reason: '递归 diff 后只该有被勾动的那一个：${data['category_selection']}');
    m.dispose();
  });

  test('没有改动时不发 config.save，也不假装写成功', () async {
    setUp_();
    await m.reloadConfig();
    await m.saveConfig();
    expect(fake.saveCount, 0, reason: '一次空保存就把整份快照发出去，正是要修的行为');
    expect(fake.toasts.join('|'), contains('没有改动'));
    m.dispose();
  });

  test('标题栏切深浅色（不走 setField）也要被 diff 抓到', () async {
    setUp_();
    await m.reloadConfig();
    m.dark = false; // 标题栏那个开关直接写模型字段
    await m.saveConfig();
    final data = (fake.lastSave()!['data'] as Map).cast<String, Object?>();
    expect(data['theme_mode'], 'light');
    expect(data['theme'], 'light', reason: '老键要跟实际生效档对齐：$data');
    m.dispose();
  });

  test('保存失败时基线不推进，下次保存还带上这次改动', () async {
    setUp_();
    await m.reloadConfig();
    fake.saveReply = {'error': 'SHRINK_GUARD: 磁盘满了'};
    m.setField('stand_max', 9);
    await m.saveConfig();
    expect(fake.toasts.join('|'), contains('保存失败'));
    fake.saveReply = null;
    await m.saveConfig();
    final data = (fake.lastSave()!['data'] as Map).cast<String, Object?>();
    expect(data['stand_max'], 9,
        reason: '第一次没写进去，第二次必须还带着它：$data');
    m.dispose();
  });

  test('写成功后基线推进：同一改动不会重复下发', () async {
    setUp_();
    await m.reloadConfig();
    m.setField('stand_max', 11);
    await m.saveConfig();
    expect(fake.saveCount, 1);
    await m.saveConfig();
    expect(fake.saveCount, 1, reason: '已经落盘的改动不该再发第二次');
    m.dispose();
  });
}
