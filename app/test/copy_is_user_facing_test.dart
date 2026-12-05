import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/design.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// T3：设置页上渲染出来的每个字，都必须是"对用户说话"。
///
/// 为什么要自动化：这些串是几百行常量，人改一遍就会顺手把"引擎回显「…」"、
/// `adb_controller.py:214` 这类实现依据又写回界面 —— 那正是这次要清掉的东西。
/// 实现依据没丢，只是挪到字段上方的 Dart 注释里。
///
/// 游戏内的词（地勤/机位/塔台/续延/小退/进场/离场）是用户自己看的见的名字，保留；
/// 实现词（阈值/ROI/桥接层/槽位/串扰/兜底/归一化/闸）不许出现在界面上。
final _banned = <String, RegExp>{
  '源码位置': RegExp(r'\w+\.py:\d+'),
  '引擎回显': RegExp('引擎回显'),
  '函数名': RegExp(r'set_[a-z_]+\('),
  '桥接层': RegExp('桥接层'),
  'Tk 版': RegExp(r'Tk ?版'),
  'ROI': RegExp('ROI'),
  '阈值': RegExp('阈值'),
  '槽位': RegExp('槽位'),
  '串扰': RegExp('串扰'),
  '兜底': RegExp('兜底'),
  '归一化': RegExp('归一化'),
};

/// 一条串有没有"说人话"的问题。返回问题列表，空 = 干净。
List<String> problems(String where, String s) {
  final out = <String>[];
  for (final e in _banned.entries) {
    if (e.value.hasMatch(s)) out.add('$where 命中禁用词「${e.key}」：$s');
  }
  if (s.runes.length > 60) out.add('$where 超过 60 字（${s.runes.length}）：$s');
  return out;
}

/// 只写了个勾、没说清"勾与不勾有什么差别"的开关。
/// 分组 note 非空时算说过 —— 整组同一个情况不该在每组字段上再抄一遍。
Iterable<String> silentSwitches(Iterable<CfgGroup> groups) => [
      for (final g in groups)
        for (final f in g.fields)
          if (f.kind == Kind.bool && f.desc.isEmpty && g.note.isEmpty) f.key
    ];

void main() {
  test('校验器本身不是摆设：坏样本必须被抓出来', () {
    final bad = problems('样本', '引擎回显「跳过二次校验」（set_speed_mode，'
        '见 adb_controller.py:214）；这个阈值是 ROI 归一化后的兜底值，'
        '桥接层与 Tk 版各有一份槽位串扰表，长度还故意超过六十字用来触发字数上限的规则说明');
    expect(bad.length, greaterThanOrEqualTo(9),
        reason: '禁用词与字数规则没全部生效：$bad');
    expect(problems('样本', '分配完不再回读确认，快一些，漏判时也不会提示。'), isEmpty);
  });

  test('每个配置项的 label / desc / hint / unit 都是给用户看的', () {
    final bad = <String>[];
    var n = 0;
    for (final g in configGroups) {
      bad.addAll(problems('分组「${g.title}」note', g.note));
      for (final f in g.fields) {
        n++;
        bad.addAll(problems('${f.key}.label', f.label));
        bad.addAll(problems('${f.key}.desc', f.desc));
        bad.addAll(problems('${f.key}.hint', f.hint));
        bad.addAll(problems('${f.key}.unit', f.unit));
        for (final o in f.options.entries) {
          bad.addAll(problems('${f.key}.options[${o.key}]', o.value));
        }
      }
    }
    expect(n, greaterThanOrEqualTo(40),
        reason: '只扫到 $n 个字段，说明遍历没走全，这个用例就是空的');
    expect(bad, isEmpty, reason: '界面上会出现实现腔：\n  ${bad.join("\n  ")}');
  });

  test('hiddenConfigKeys 的说明文字同样不许带实现腔', () {
    final bad = <String>[];
    hiddenConfigKeys.forEach((k, v) => bad.addAll(problems('隐藏键 $k', v)));
    expect(hiddenConfigKeys.length, greaterThanOrEqualTo(8));
    expect(bad, isEmpty, reason: bad.join("\n"));
  });

  test('开关类项目都有说明：要么自己有 desc，要么组 note 已经说过这组的情况', () {
    // 原来一律要求 desc.isEmpty 就报错，结果把「这一组在这版不生效」这类
    // 整组同一句话逼成了三行重复小字。现在允许沉默，但前提是分组 note 非空 ——
    // note 为空时该报还是报，所以这条闸对"新加开关不写说明"照样有牙。
    final silent = silentSwitches(configGroups).toList();
    expect(silent, isEmpty, reason: '这些开关既没自己的 desc，分组也没 note：$silent');
  });

  test('闸本身有牙：note 为空的分组里，不带 desc 的开关必须被抓出来', () {
    // 反向样本 —— 上面那条只扫真表，真表全绿时看不出规则是不是空转。
    expect(
        silentSwitches(const [
          CfgGroup('无说明的分组', [CfgField('a', '甲', Kind.bool)]),
          CfgGroup('有说明的分组', [CfgField('b', '乙', Kind.bool)], note: '这组在这版还没生效。'),
        ]).toList(),
        ['a'],
        reason: '分组没 note 时，光勾开关不写差别就该报错');
  });

  test('依赖别的开关的项目，被依赖的那个键必须真的存在', () {
    final keys = {for (final g in configGroups) for (final f in g.fields) f.key};
    final broken = [
      for (final g in configGroups)
        for (final f in g.fields)
          if (f.dependsOn.isNotEmpty && !keys.contains(f.dependsOn))
            '${f.key} -> ${f.dependsOn}'
    ];
    expect(broken, isEmpty,
        reason: '依赖指向不存在的键，那条项目会永远灰着（"点了没反应"就是这么来的）');
  });

  // 上面几条扫的是 design.dart 里的常量；但页头、按钮这类串是写在 main.dart 里的，
  // 只扫常量就会漏 —— 实测就漏过一条「读写与 Tk 版同一份 config.json」。
  // 这条直接把屏幕上的 Text 全捞一遍，才是"用户会看到什么"。
  testWidgets('屏幕上真的渲染出来的每一句都不许带实现腔', (tester) async {
    for (final page in [0, 1, navIndexOf('轮转'), navIndexOf('设置')]) {
      final m = AppModel(fakeEngine: _QuietEngine());
      m.expandGroup = '任务与航线';
      await tester.binding.setSurfaceSize(const Size(1180, 2600));
      await tester.pumpWidget(WoaRoot(model: m));
      await tester.pumpAndSettle();
      m.setPage(page);
      await tester.pumpAndSettle();
      final seen = <String>[];
      final bad = <String>[];
      for (final e in find.byType(Text).evaluate()) {
        final s = (e.widget as Text).data;
        if (s == null || s.trim().isEmpty) continue;
        seen.add(s);
        bad.addAll(problems('页 $page', s));
      }
      expect(seen.length, greaterThan(12),
          reason: '页 $page 只捞到 ${seen.length} 句，说明这一页没真渲染出来');
      expect(bad, isEmpty, reason: bad.join('\n'));
      m.dispose();
      await tester.binding.setSurfaceSize(null);
    }
  });
}

class _QuietEngine extends EngineClient {
  _QuietEngine();
  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async =>
      {'ok': true};
}
