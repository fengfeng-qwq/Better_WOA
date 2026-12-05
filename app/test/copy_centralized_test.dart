import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/design.dart';

/// 源码闸：配置字段的文案只能来自 `lib/copy.dart`，不许在 `design.dart` 里现写中文字面量。
///
/// 只管这一层，有意不管：`CfgGroup` 标题与 `options` 显示名（pass 2 再收）、
/// `main.dart` 的界面文案、以及运行时日志句（那不是文案）。
void main() {
  final src = File('lib/design.dart').readAsStringSync();

  test('新增字段不许把 desc/hint/unit 写成中文字面量', () {
    final bad = RegExp("(?:desc|hint|unit)\\s*:\\s*[\"'][^\"']*[一-鿿]")
        .allMatches(src)
        .map((m) => src.substring(0, m.start).split('\n').length)
        .toList();
    expect(bad, isEmpty, reason: 'design.dart 这些行把文案写死在字段里了，去 lib/copy.dart 加常量：$bad');
  });

  test('新增字段不许把 label 写成中文字面量', () {
    final bad = RegExp("CfgField\\(\\s*'[^']+'\\s*,\\s*[\"'][^\"']*[一-鿿]")
        .allMatches(src)
        .map((m) => src.substring(0, m.start).split('\n').length)
        .toList();
    expect(bad, isEmpty, reason: 'CfgField 的第二个位置参数要用 copy.dart 的常量：$bad');
  });

  test('copy.dart 里的常量都被引用（不留死文案）', () {
    final copy = File('lib/copy.dart').readAsStringSync();
    final names = RegExp(r"^const String (k\w+) =", multiLine: true)
        .allMatches(copy)
        .map((m) => m.group(1)!)
        .toList();
    expect(names, isNotEmpty);
    // 引用范围 = lib/ 下**全部**文件，判据是出现次数：定义行本身算 1 次，
    // 所以「只出现 1 次」= 除了它自己的定义谁也不提它 = 死文案。
    // 为什么不用"排除 copy.dart"：常量之间互相引用是合法用法
    // （kAppWindowTitle = '$kAppDisplayName · $appVersion'），排除整份文件会把这种用法判成死码；
    // 而"摘掉 copy.dart 的定义行"也不行 —— 那行正则会把引用另一个常量的定义行一起摘掉。
    final allRefs = <String>[
      copy,
      ...Directory('lib')
          .listSync(recursive: true)
          .whereType<File>()
          .where((f) => !f.path.endsWith('copy.dart'))
          .map((f) => f.readAsStringSync()),
    ].join('\n');
    final dead = names
        .where((n) => RegExp(r'\b' + n + r'\b').allMatches(allRefs).length < 2)
        .toList();
    expect(dead, isEmpty, reason: '这些常量只被自己的定义提到，没人真用：$dead');
  });

  test('design.dart 里剩下的中文字面量只能是那五个种子名', () {
    // 种子名是线上数据：config 的 ui_seed 与命令行 `--seed=琥珀` 都按中文原样匹配，
    // 当文案搬进 copy.dart 等于给数据换身份，所以它们留在这里。
    final code = src.split('\n').where((l) => !l.trim().startsWith('//')).join('\n');
    final found = RegExp("['\"]([^'\"\\n]*[一-鿿][^'\"\\n]*)['\"]")
        .allMatches(code)
        .map((m) => m.group(1)!)
        .toSet();
    expect(found.difference(seedPalette.keys.toSet()), isEmpty,
        reason: '这些是界面文案，去 lib/copy.dart 登记，别写在 design.dart 里');
  });
}
