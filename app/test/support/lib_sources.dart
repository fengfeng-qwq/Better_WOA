import 'dart:io';

/// 源码闸共用的读取器。
///
/// 为什么要有这一份：`main.dart` 在 2026-11-13 起按 part 拆成了 `pages/` 与 `widgets/`，
/// 只读 `lib/main.dart` 的守卫会跟着搬走的代码一起失效（它读不到就等于"没违规"，
/// 那是假绿）。这里把"UI 代码"这个口径集中成一处，各守卫只挑自己要的范围。
List<String> _dartFiles(String dir) => Directory(dir)
    .listSync(recursive: true)
    .whereType<File>()
    .where((f) => f.path.endsWith('.dart'))
    .map((f) => f.path.replaceAll(r'\', '/'))
    .toList()
  ..sort();

/// 页面与控件（= 原 main.dart 拆出来的那部分 + 留在 main.dart 的装配层）。
/// 不含 design.dart / copy.dart / settings_theme.dart / flclash_widgets.dart。
String uiPages({List<String> exclude = const []}) {
  final files = <String>[
    'lib/main.dart',
    ..._dartFiles('lib/pages'),
    ..._dartFiles('lib/widgets'),
  ];
  return files.where((f) => !exclude.contains(f)).map((f) => File(f).readAsStringSync()).join('\n');
}

/// 整个 lib/ 的 UI 源码（默认剔掉文案表 copy.dart，它本来就该写着中文值）。
String uiLib({List<String> exclude = const ['lib/copy.dart']}) {
  final files = _dartFiles('lib').where((f) => !exclude.contains(f)).toList();
  return files.map((f) => File(f).readAsStringSync()).join('\n');
}

/// 单个文件（守卫的报错文案要点名文件时才用）。
String one(String path) => File(path).readAsStringSync();
