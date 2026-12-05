/// 关于页的许可与署名数据表。
///
/// **这不是文案表**：copy.dart 收的是"界面上说的话"，这里收的是"哪份代码来自哪、
/// 什么许可、拿来干什么"的事实。两者别混 —— 摘要与文件名渲染在第三方署名子页里，
/// 权威来源是仓库根的 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)，
/// 改这里任何一条都要同步那份文件。
///
/// 为什么不让页面直接读 md：安装包里并不带它（`packaging/installer.iss` 的 `[Files]`
/// 段只拷 exe / data / runtime / bridge / engine / models / tools / 使用说明.txt），
/// 登记成 Flutter 资产就得多一份副本并改打包流程。
library;

/// 一条第三方来源的摘要行。
class AboutNotice {
  const AboutNotice(this.name, this.license, this.usage);
  final String name;
  final String license;

  /// 拿来干什么（不是上游原话，是给用户看的一句话）。
  final String usage;

  /// 渲染成「名称 · 许可 · 用途」一行。
  String get line => '$name · $license · $usage';
}

/// 仓库地址与外链的唯一出处：链接不许散在 widget 里。
const String kRepoUrl = 'https://github.com/fengfeng-qwq/Better_WOA';
const String kIssuesUrl = '$kRepoUrl/issues';
const String kReleasesUrl = '$kRepoUrl/releases';
const String kNoticesUrl = '$kRepoUrl/blob/main/THIRD_PARTY_NOTICES.md';

/// 第三方来源摘要，与 THIRD_PARTY_NOTICES.md 的五节一一对应。
const List<AboutNotice> aboutNotices = [
  AboutNotice('FlClash', 'GPL-3.0', '复制了设置页与配色控件的代码'),
  AboutNotice('WOA AutoBot 上游链', 'GPL-3.0', '引擎层代码的来源，本仓库继续开发'),
  AboutNotice('PP-OCRv4 ONNX 模型', 'Apache-2.0', '识别游戏内数字与文字'),
  AboutNotice('BetterGenshinImpact', 'GPL-3.0', '只参照了画面稳定判定，未复制代码'),
  AboutNotice('Inno Setup 简体中文语言包', 'MIT', '安装程序的界面语言'),
];

/// 从 FlClash 复制或改写过来的文件（关于页要单独点名，GPL 要求看得到署名）。
const List<String> aboutCopiedFiles = [
  'app/lib/flclash_widgets.dart',
  'app/lib/flclash_palette.dart',
  'app/lib/settings_theme.dart',
];
