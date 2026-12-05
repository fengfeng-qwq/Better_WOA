// 配置规格自校验。键名一旦打错，保存下去就是静默失效；步长/枚举一旦和引擎
// 白名单脱节，界面上就会让人选出一个引擎根本不认的值。所以这些都得钉住。
import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/design.dart';

void main() {
  Iterable<CfgField> fields() sync* {
    for (final g in configGroups) {
      yield* g.fields;
    }
  }

  test('键不重复、都是合法标识符', () {
    final seen = <String>{};
    for (final f in fields()) {
      expect(seen.add(f.key), isTrue, reason: '重复的键 ${f.key}');
      expect(RegExp(r'^[a-z0-9_]+$').hasMatch(f.key), isTrue,
          reason: '键名异常 ${f.key}');
    }
  });

  test('rangepair 的右端键存在、不与左端同名、也不被别人占走', () {
    final keys = {for (final f in fields()) f.key};
    final maxKeys = <String>{};
    for (final f in fields()) {
      if (f.kind != Kind.rangepair) continue;
      expect(f.maxKey, isNotEmpty, reason: '${f.key} 没写 maxKey');
      expect(f.maxKey, isNot(f.key), reason: '${f.key} 两端同名');
      expect(keys.contains(f.maxKey), isFalse,
          reason: '${f.maxKey} 已经是一个独立控件，会被两处同时写');
      expect(maxKeys.add(f.maxKey), isTrue, reason: '${f.maxKey} 被两根滑条占用');
    }
  });

  test('dependsOn 指向一个存在的开关（bool）', () {
    final byKey = {for (final f in fields()) f.key: f};
    for (final f in fields()) {
      if (f.dependsOn.isEmpty) continue;
      final d = byKey[f.dependsOn];
      expect(d, isNotNull, reason: '${f.key} 依赖了不存在的 ${f.dependsOn}');
      expect(d!.kind, Kind.bool,
          reason: '${f.key} 依赖的 ${f.dependsOn} 不是开关');
    }
  });

  test('枚举的默认值与候选都在 options 里；候选不能为空', () {
    for (final f in fields()) {
      if (f.kind != Kind.enumv) continue;
      expect(f.options, isNotEmpty, reason: '${f.key} 没有候选');
      if (f.def != null) {
        expect(f.options.containsKey('${f.def}'), isTrue,
            reason: '${f.key} 默认值 ${f.def} 不在候选里');
      }
    }
  });

  test('数值项 min<max、step>=1', () {
    for (final f in fields()) {
      if (f.kind != Kind.intv && f.kind != Kind.rangepair) continue;
      expect(f.step, greaterThanOrEqualTo(1), reason: '${f.key} step 非法');
      expect(f.max, greaterThan(f.min), reason: '${f.key} 范围反了');
      if (f.def != null) {
        final d = (f.def as num).toInt();
        expect(d, inInclusiveRange(f.min.toInt(), f.max.toInt()),
            reason: '${f.key} 默认值 $d 落在范围外');
      }
    }
  });

  test('隐藏键不出现在设置页里', () {
    final keys = {for (final f in fields()) f.key};
    for (final k in hiddenConfigKeys.keys) {
      expect(keys.contains(k), isFalse, reason: '$k 既在设置页又在隐藏清单');
    }
  });

  test('默认值表里的键都有归属：设置页控件、rangepair 右端、或隐藏清单', () {
    final owned = {
      for (final f in fields()) ...{f.key, if (f.maxKey.isNotEmpty) f.maxKey}
    };
    for (final k in configDefaults.keys) {
      expect(owned.contains(k) || hiddenConfigKeys.containsKey(k), isTrue,
          reason: '默认值键 $k 谁都不管');
    }
  });

  test('配色存的是 0xAARRGGBB 字符串，名字与值可往返', () {
    for (final e in seedPalette.entries) {
      expect(seedNameFor(seedToStored(e.value)), e.key,
          reason: '${e.key} 往返不一致');
    }
    expect(seedNameFor('0xff00897b'), '青绿', reason: '大小写混写也要认');
    expect(seedNameFor(''), isNull);
    expect(seedNameFor('0xDEADBEEF'), isNull, reason: '未知色值不能瞎猜一个');
  });
}
