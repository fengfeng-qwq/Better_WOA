/// 关于页：版本、许可声明、外链，以及仅开发者可见的「检查更新」。
/// 第三方署名的明细在它自己的子页里（见 [ThirdPartyNoticesPage]）。
///
/// 「第三方清单」那条外链跟着署名一起住在子页里：关于页本体只留仓库与问题反馈。
///
/// 许可全文在仓库根的 LICENSE / THIRD_PARTY_NOTICES.md。联网代码为零：
/// 「检查更新」只是把 Releases 页面交给浏览器，版本比对等仓库公开后再做。
part of '../main.dart';

/// 第三方来源与署名的明细页。
///
/// 内容只有三块：来源摘要、复制文件名、指向 THIRD_PARTY_NOTICES.md 的那一句话，
/// 外加仓库里那份完整清单的外链（「第三方清单」属于这一页，不属于关于页本体）。
/// 仓库根那份 md 才是权威来源（安装包里并不带它，见 docs/decisions-third-party-notices-page.md）。
class ThirdPartyNoticesPage extends StatelessWidget {
  const ThirdPartyNoticesPage({super.key, required this.onOpenLink});

  /// 点外链的回调：launchUrl 要在页面这一层做（失败要说给用户听）。
  final void Function(String url) onOpenLink;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
      for (final n in aboutNotices)
        Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Text(n.line, style: tx(context, (t) => t.bodyMedium))),
      const SizedBox(height: 12),
      Text(kAboutCopiedFilesTitle,
          style: tx(context, (t) => t.labelLarge, color: cs.onSurfaceVariant)),
      const SizedBox(height: 4),
      for (final f in aboutCopiedFiles)
        Padding(
            padding: const EdgeInsets.only(bottom: 2),
            child: Text(f, style: tx(context, (t) => t.bodySmall, mono: true))),
      const SizedBox(height: 12),
      Text(kAboutNoticesFull,
          style: tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant)),
      const SizedBox(height: 4),
      ListTile(
          key: ValueKey('about-link:$kNoticesUrl'),
          contentPadding: EdgeInsets.zero,
          dense: true,
          title: Text(kAboutLinkNotices, style: tx(context, (t) => t.bodyMedium)),
          subtitle: Text(kNoticesUrl,
              style: tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant)),
          trailing: const Icon(Icons.open_in_new, size: 18),
          onTap: () => onOpenLink(kNoticesUrl)),
    ]);
  }
}

class AboutPage extends StatelessWidget {
  const AboutPage({super.key, required this.model});
  final AppModel model;

  /// 外链统一从这里走：失败要能说出来（浏览器没起来 / 系统拦下），
  /// 静默失败看起来就是"点了没反应"。
  Future<void> _open(String url) async {
    final ok = await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
    if (!ok) model.onToast?.call('$kAboutOpenFailed：$url');
  }

  Widget _link(BuildContext context, String title, String url) => ListTile(
      key: ValueKey('about-link:$url'),
      contentPadding: EdgeInsets.zero,
      dense: true,
      title: Text(title, style: tx(context, (t) => t.bodyMedium)),
      subtitle: Text(url,
          style: tx(context, (t) => t.bodySmall,
              color: Theme.of(context).colorScheme.onSurfaceVariant)),
      trailing: const Icon(Icons.open_in_new, size: 18),
      onTap: () => _open(url));

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final m = model;
    // 层级动画由设置页那一层统一做（它连 key 一起换），这里只管页头让位：
    // 署名子页展开时由它自己出页头，任何时刻只画一层返回。
    if (m.settingsNested) {
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
            padding: const EdgeInsets.fromLTRB(12, 10, 20, 6),
            child: Row(children: [
              IconButton(
                  key: const ValueKey('about-back'),
                  onPressed: m.popSettings,
                  icon: const Icon(Icons.arrow_back)),
              const SizedBox(width: 4),
              Text(kAboutNoticesTitle,
                  style: Theme.of(context).textTheme.titleMedium),
            ])),
        Expanded(
            child: KeyedSubtree(
                key: const ValueKey('about-notices'),
                child: ThirdPartyNoticesPage(onOpenLink: _open))),
      ]);
    }
    final developerMode = m.config['developer_mode_enabled'] == true;
    final showCheckUpdate = developerMode &&
        m.config['developer_show_check_update'] == true;
    return KeyedSubtree(
        key: const ValueKey('about-body'),
        child: ListView(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
            children: [
              Row(children: [
                Icon(Icons.flight_takeoff, size: 32, color: cs.primary),
                const SizedBox(width: 12),
                Expanded(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                      Text(kAppDisplayName,
                          style: Theme.of(context).textTheme.titleLarge),
                      Text(versionLine(appVersion, appGitSha),
                          style: tx(context, (t) => t.bodySmall,
                              color: cs.onSurfaceVariant)),
                    ])),
                Chip(label: const Text(kAboutLicenseBadge)),
              ]),
              const SizedBox(height: 12),
              Text(kAboutOwnLicense, style: tx(context, (t) => t.bodyMedium)),
              if (showCheckUpdate) ...[
                const SizedBox(height: 12),
                OutlinedButton.icon(
                    key: const ValueKey('about-check-update'),
                    onPressed: () => _open(kReleasesUrl),
                    icon: const Icon(Icons.system_update_alt, size: 18),
                    label: const Text(kAboutCheckUpdate)),
              ],
              const SizedBox(height: 8),
              ListTile(
                  key: const ValueKey('about-row:notices'),
                  contentPadding: EdgeInsets.zero,
                  leading:
                      Icon(Icons.inventory_2_outlined, color: cs.onSurfaceVariant),
                  title: Text(kAboutNoticesTitle,
                      style: tx(context, (t) => t.bodyMedium)),
                  subtitle: Text(kAboutNoticesSub,
                      style: tx(context, (t) => t.bodySmall,
                          color: cs.onSurfaceVariant)),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: m.openSettingsNested),
              const Divider(height: 1),
              const SizedBox(height: 8),
              Text(kAboutLinksTitle,
                  style: tx(context, (t) => t.titleSmall,
                      color: cs.onSurfaceVariant)),
              const SizedBox(height: 8),
              _link(context, kAboutLinkRepo, kRepoUrl),
              _link(context, kAboutLinkIssues, kIssuesUrl),
            ]));
  }
}
