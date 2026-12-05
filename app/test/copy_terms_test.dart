import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/copy.dart';

import 'support/lib_sources.dart';

/// 术语闸：同一个概念在 UI 代码里只许有一种写法 —— 从 `copy.dart` 引用，不许再手打一遍。
///
/// 范围是 lib/ 全树（`copy.dart` 除外，它就是那份表）：main.dart 拆 part 后代码散在
/// pages/ 与 widgets/，只盯 main.dart 会读不到而假绿。
///
/// 为什么只钉术语：一次性整句（拆之前 `main.dart` 里 171 种各出现一次，多数还带运行时变量）
/// 搬进常量表只会把 `Text('至少两段才会真的轮换')` 变成 `Text(kRotationPageText37)`，
/// 今天减可读性、换一个假想的第二语言。术语不同：两处写成两种说法是用户看得见的漂移。
void main() {
  // main.dart 拆成 part 之后，术语会散在 pages/ 与 widgets/ 里，口径要跟着走。
  final src = uiLib();
  final code = src.split('\n')
      .where((l) => !l.trim().startsWith('//'))
      .join('\n');

  const terms = <String>{
    '轮转', '总览', '配置', '设置', '快速设置', '保存', '取消', '加一段', '未填三字码',
    '日志',
  };

  test('术语不许在 UI 代码里被重新手打成字面量', () {
    final found = RegExp("['\"]([^'\"\\n]*)['\"]")
        .allMatches(code)
        .map((m) => m.group(1)!)
        .toSet()
        .intersection(terms);
    expect(found, isEmpty, reason: '这些术语要从 copy.dart 引用，别手打：$found');
  });

  test('「N 分钟」这类独立短语只有一处写法，就是 termMinutes', () {
    // 只钉整条就是「<值> 分钟」的写法。复合句（'$usable 段 · $total 分钟'、
    // '已跑 … 分钟'）不该被拆成函数调用 —— 单位词本来就一致，硬收只会把句子拆碎。
    expect(RegExp(r'''['"]\$\{[^'"\n]*\} 分钟['"]''').hasMatch(code), isFalse,
        reason: '要写 termMinutes(n)，不要把「插值 + 分钟」手拼成一条字面量');
    expect(termMinutes(7), '7 分钟');
  });

  test('术语表的值与闸的清单一致（加术语要两处一起改）', () {
    expect(<String>{
      kTermRotation, kTermOverview, kTermConfig, kTermSettings, kTermQuickSettings,
      kTermSave, kTermCancel, kTermAddSegment, kTermCodeMissing, kTermLogs,
    }, terms);
    expect(src, contains("import 'copy.dart';"));
  });
}
